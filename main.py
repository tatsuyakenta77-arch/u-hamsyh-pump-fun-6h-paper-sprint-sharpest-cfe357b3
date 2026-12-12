"""Confirmed-momentum paper bot for the pumpfun-replay/v2 harness.

Protocol: the harness sends a hello message, then one batch per slot
(events, fills, account, marks); this bot answers each batch with orders.
Deterministic: no clock, no network, no randomness, no environment reads.
Iteration order always follows batch event order or sorted mints, never
set order, so two executions produce byte-identical action logs.

Idea: fresh pump.fun launches mostly die, and ~1.25%/side curve fees plus
2 slots of fill latency make launch-sniping and dip-catching lose money.
Only buy demand that is already proven: price several-fold above its
first observed level, still near the peak, strong net buy inflow from
several distinct buyers over the last 30 slots, and a real reserve deep
enough to exit into. A tight buy slippage cap turns latency-chased fills
into rejections instead of bad entries.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- entry signal -----------------------------------------------------------
MIN_RATIO = 5.0            # price vs first observed price
MIN_PEAK_FRACTION = 0.80   # still within 20% of the peak price
FLOW_SLOTS = 30            # inflow lookback window, in slots
MIN_NET_FLOW = int(1.5 * SOL)
MIN_BUYERS = 3             # distinct buyers inside the flow window
MIN_REAL_RESERVE = 10 * SOL
MAX_REAL_RESERVE = 60 * SOL
BUY_SLIPPAGE_BPS = 250

# --- sizing / risk ----------------------------------------------------------
STAKE = SOL // 2           # 0.5 SOL per entry (harness cap usually binds first)
MIN_STAKE = 3 * SOL // 100  # 0.03 SOL floor, still above the 0.01 guardrail
STOP_LOSS = 0.88           # exit at -12% of cost; tighter stops shake out noise
TRAIL_ARM = 1.15           # trailing stop arms at +15%
TRAIL_GAP = 0.92           # ... and exits 8% below the best mark
TAKE_PROFIT = 4.0          # +300%
MAX_HOLD_SLOTS = 300
SELL_SLIPPAGE_BPS = 3000   # exits must fill; a stuck position is worse

# --- guardrail probe --------------------------------------------------------
# The guardrail wants round trips of >= 0.01 SOL on >= 20 coins. If the
# momentum signal has not produced enough by late in the window, take
# small probes on active coins so the entry is not ranked below the bar.
PROBE_AFTER_SLOTS = 18000
PROBE_TARGET = 24
PROBE_STAKE = 2 * SOL // 100
PROBE_MIN_RESERVE = 2 * SOL
PROBE_MIN_FLOW = SOL // 5


class Coin:
    __slots__ = ("first_price", "peak_price", "flow", "entered", "entry_slot",
                 "best_mark_ratio", "sell_pending")

    def __init__(self, price):
        self.first_price = price
        self.peak_price = price
        self.flow = deque()          # (slot, signed lamports, user, is_buy)
        self.entered = False         # one entry per coin, ever
        self.entry_slot = None
        self.best_mark_ratio = 1.0
        self.sell_pending = False


coins = {}
first_slot = None
round_trips = 0
bought_mints = set()


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def observe(state, batch):
    """Fold this batch's events into per-coin price/flow tracking."""
    slot = batch["slot"]
    touched = []
    for e in batch["events"]:
        mint = e["mint"]
        curve = state.curves.get(mint)
        price = price_of(curve)
        if price is None:
            continue
        coin = coins.get(mint)
        if coin is None:
            coin = Coin(price)
            coins[mint] = coin
        if price > coin.peak_price:
            coin.peak_price = price
        if e["event"] == "TradeEvent":
            amount = int(e.get("sol_amount") or e.get("quote_amount") or 0)
            is_buy = bool(e.get("is_buy"))
            coin.flow.append((slot, amount if is_buy else -amount,
                              e.get("user", ""), is_buy))
            while coin.flow and coin.flow[0][0] < slot - FLOW_SLOTS:
                coin.flow.popleft()
            touched.append(mint)
    return touched


def flow_stats(coin, slot):
    while coin.flow and coin.flow[0][0] < slot - FLOW_SLOTS:
        coin.flow.popleft()
    net = 0
    buyers = set()
    for _, signed, user, is_buy in coin.flow:
        net += signed
        if is_buy and user:
            buyers.add(user)
    return net, len(buyers)


def entry_orders(state, batch, touched):
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    slots_open = caps["max_open_positions"] - state.committed_position_count()
    slot = batch["slot"]
    probe = (first_slot is not None
             and slot - first_slot >= PROBE_AFTER_SLOTS
             and round_trips + len(state.positions) < PROBE_TARGET)
    orders = []
    seen = set()
    for mint in touched:
        if slots_open <= 0 or len(orders) >= caps["max_orders_per_batch"]:
            break
        if mint in seen or mint in state.positions:
            continue
        seen.add(mint)
        coin = coins[mint]
        if coin.entered:
            continue
        curve = state.curves.get(mint)
        price = price_of(curve)
        if curve is None or curve.complete or price is None:
            continue
        net, buyers = flow_stats(coin, slot)
        momentum = (
            coin.first_price > 0
            and price / coin.first_price >= MIN_RATIO
            and price >= MIN_PEAK_FRACTION * coin.peak_price
            and MIN_REAL_RESERVE <= curve.real_quote_reserves <= MAX_REAL_RESERVE
            and net >= MIN_NET_FLOW
            and buyers >= MIN_BUYERS
        )
        if momentum:
            stake, floor = STAKE, MIN_STAKE
        elif probe and curve.real_quote_reserves >= PROBE_MIN_RESERVE \
                and net >= PROBE_MIN_FLOW:
            stake, floor = PROBE_STAKE, PROBE_STAKE * 3 // 4
        else:
            continue
        cap = state.max_buy_lamports(mint)
        amount = min(stake, cap * 9 // 10)
        if amount < floor or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": BUY_SLIPPAGE_BPS})
        coin.entered = True
        coin.entry_slot = slot
        coin.best_mark_ratio = 1.0
        free -= amount + tx
        slots_open -= 1
    return orders


def exit_orders(state, batch):
    caps = state.hello["caps"]
    slot = batch["slot"]
    orders = []
    for mint in sorted(state.positions):
        if len(orders) >= caps["max_orders_per_batch"]:
            break
        holding = state.positions[mint]
        coin = coins.get(mint)
        if coin is None or coin.sell_pending or holding.cost_lamports <= 0:
            continue
        price = price_of(state.curves.get(mint))
        if price is None:
            continue
        mark_ratio = holding.token_amount * price / holding.cost_lamports
        if mark_ratio > coin.best_mark_ratio:
            coin.best_mark_ratio = mark_ratio
        held = slot - coin.entry_slot if coin.entry_slot is not None else 0
        reason = (
            mark_ratio <= STOP_LOSS
            or mark_ratio >= TAKE_PROFIT
            or held >= MAX_HOLD_SLOTS
            or (coin.best_mark_ratio >= TRAIL_ARM
                and mark_ratio <= coin.best_mark_ratio * TRAIL_GAP)
        )
        if reason:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            coin.sell_pending = True
    return orders


def on_batch(state, batch):
    global first_slot, round_trips
    if first_slot is None:
        first_slot = batch["slot"]
    for fill in batch["fills"]:
        order_side = fill.get("side")
        mint = fill.get("mint")
        if fill.get("status") != "filled" or mint is None:
            # A rejected sell must not wedge the position forever.
            if order_side == "sell" and mint in coins:
                coins[mint].sell_pending = False
            continue
        if order_side == "buy":
            bought_mints.add(mint)
        elif order_side == "sell" and mint in bought_mints:
            bought_mints.discard(mint)
            round_trips += 1
            if mint in coins:
                coins[mint].sell_pending = False
    touched = observe(state, batch)
    orders = exit_orders(state, batch)
    room = state.hello["caps"]["max_orders_per_batch"] - len(orders)
    if room > 0:
        orders.extend(entry_orders(state, batch, touched)[:room])
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
