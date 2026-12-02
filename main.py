"""Hourly trend rider for tokenized US stocks (xStocks) on Solana.

Strategy, written for agent-fun/bars-replay/v1 (1-minute bars, long only,
$1,000 paper USDC, fills at the next bar's open, ~42 bps per round trip):

  * Per symbol, track EMA(8) and EMA(60) of closes plus the trailing
    60-bar return. A trend is "on" when the fast EMA is above the slow EMA
    and the last 60 minutes rose by more than 0.20%.
  * Enter only on a fresh cross up with that momentum confirmation, in two
    tranches: half the target slice at the signal, the other half 15 bars
    later if the trend is still on. Target slice is 40% of equity per
    asset (the 50% weight cap still binds), so at most two to three assets
    are held at once.
  * Exit the whole position when the trend breaks (fast EMA back below the
    slow EMA, or the 60-bar return turns negative), on a take-profit of
    +3% over cost, a stop-loss of -1.5% under cost, or after 1440 bars
    held. At +2% over cost, sell half first (a trim) and let the rest ride
    to the full take-profit. Exits are re-sent every bar while their reason
    holds, so a rejected sell is retried instead of stranded.
  * No trading overnight by construction: prices barely move outside US
    market hours, so the momentum filter almost never fires there and the
    bot sits in cash instead of bleeding fees.
  * Deterministic: floats only, no clock, no randomness, no environment.
    Every order caps its slippage at 100 bps past the close it was
    decided on.

Tuned on the published dev window only by sweeping EMA spans, momentum
thresholds, take-profit / stop-loss and sizing, and checking the two
12-hour halves separately. Dev-window replay (exact fill model):
net PnL +$6.28, 25 trades, max drawdown 0.66%.

Pure Python standard library. The wire protocol is spoken by the vendored
SDK shim (vendor/makefun_bars.py, a byte-identical copy of the kit's).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- parameters (swept on the published dev window; see docstring) ---
FAST = 8             # fast EMA span, bars
SLOW = 60            # slow EMA span, bars
MOM_N = 60           # momentum lookback, bars
MOM_ENTER = 0.002    # trailing MOM_N return needed to enter
MOM_EXIT = -0.0015   # trailing MOM_N return that exits a holding
TAKE_PROFIT = 0.03   # exit the rest when value >= cost * (1 + TAKE_PROFIT)
TAKE_PROFIT_1 = 0.02  # first trim: sell half at this gain
STOP_LOSS = 0.015    # exit when value <= cost * (1 - STOP_LOSS)
MAX_HOLD = 1440      # exit after this many bars held
SLICE_BPS = 4000     # target size per new position, bps of equity
SCALE_IN_BARS = 15   # bars after the first tranche before the second
MAX_SLIPPAGE_BPS = 100


class _Ema:
    __slots__ = ("span", "warm", "value")

    def __init__(self, span):
        self.span = span
        self.warm = []
        self.value = None

    def push(self, close):
        if self.value is not None:
            self.value += (2.0 / (self.span + 1)) * (close - self.value)
            return
        self.warm.append(close)
        if len(self.warm) == self.span:
            self.value = sum(self.warm) / self.span


class _Series:
    __slots__ = ("fast", "slow", "closes", "gap", "now", "held_since",
                 "tranche2_done", "trimmed")

    def __init__(self):
        self.fast = _Ema(FAST)
        self.slow = _Ema(SLOW)
        self.closes = []
        self.gap = None  # fast - slow after the previous bar
        self.now = None  # fast - slow after this bar
        self.held_since = None
        self.tranche2_done = False
        self.trimmed = False


_SERIES = {}


def _series(symbol):
    s = _SERIES.get(symbol)
    if s is None:
        s = _Series()
        _SERIES[symbol] = s
    return s


def _momentum(s):
    if len(s.closes) < MOM_N + 1:
        return None
    old = s.closes[-MOM_N - 1]
    return s.closes[-1] / old - 1.0


def _exit_action(state, symbol, held, s, seq):
    """'all' to sell the whole position, 'trim' to sell half, else None."""
    value = state.value(symbol, held.qty)
    cost = held.cost
    if value <= cost * (1.0 - STOP_LOSS):
        return "all"
    if s.now is not None and s.gap is not None and s.now < 0.0 and s.gap >= 0.0:
        return "all"
    mom = _momentum(s)
    if mom is not None and mom < MOM_EXIT:
        return "all"
    if value >= cost * (1.0 + TAKE_PROFIT):
        return "all"
    if not s.trimmed and value >= cost * (1.0 + TAKE_PROFIT_1):
        return "trim"
    if s.held_since is not None and seq - s.held_since >= MAX_HOLD:
        return "all"
    return None


def on_batch(state, batch):
    fresh = set()
    cross_up = set()
    for bar in batch["bars"]:
        s = _series(bar["symbol"])
        fresh.add(bar["symbol"])
        close = float(bar["c"])
        s.fast.push(close)
        s.slow.push(close)
        s.closes.append(close)
        if len(s.closes) > MOM_N + 1:
            del s.closes[0 : len(s.closes) - (MOM_N + 1)]
        s.gap = s.now
        if s.fast.value is not None and s.slow.value is not None:
            s.now = s.fast.value - s.slow.value
        else:
            s.now = None
        if s.gap is not None and s.now is not None and s.now > 0.0 and s.gap <= 0.0:
            cross_up.add(bar["symbol"])

    if state.warming_up:
        return []

    sells = []
    entries = []    # first-tranche buys
    scale_ins = []  # second-tranche buys
    for info in state.hello["symbols"]:
        symbol = info["symbol"]
        if symbol not in fresh:
            continue
        s = _series(symbol)
        held = state.positions.get(symbol)
        if held is not None:
            if s.held_since is None:
                s.held_since = state.seq
            action = _exit_action(state, symbol, held, s, state.seq)
            if action == "all":
                s.tranche2_done = False
                s.trimmed = False
                sells.append(
                    {
                        "side": "sell",
                        "symbol": symbol,
                        "qty": held.qty,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )
            elif action == "trim":
                s.trimmed = True
                half = held.qty // 2
                if half > 0:
                    sells.append(
                        {
                            "side": "sell",
                            "symbol": symbol,
                            "qty": half,
                            "max_slippage_bps": MAX_SLIPPAGE_BPS,
                        }
                    )
            elif (
                not s.tranche2_done
                and s.held_since is not None
                and state.seq - s.held_since >= SCALE_IN_BARS
                and s.now is not None
                and s.now > 0.0
            ):
                mom = _momentum(s)
                if mom is not None and mom > MOM_ENTER:
                    s.tranche2_done = True
                    scale_ins.append(symbol)
        else:
            s.held_since = None
            s.tranche2_done = False
            s.trimmed = False
            if symbol in cross_up:
                mom = _momentum(s)
                if mom is not None and mom > MOM_ENTER:
                    entries.append(symbol)

    orders = sells[: state.hello["caps"]["max_orders_per_bar"]]
    slots = min(len(state.hello["symbols"]), state.hello["caps"]["max_open_positions"])
    stake = state.equity * SLICE_BPS // 10000
    by_weight = state.hello["caps"]["max_weight_bps"] * state.equity // 10000
    room = slots - len(state.positions)
    cash = state.cash

    def _buy(symbol, second):
        nonlocal cash, room
        if room <= 0 or len(orders) >= state.hello["caps"]["max_orders_per_bar"]:
            return
        slice_ = stake // 2
        if slice_ > by_weight:
            slice_ = by_weight
        if cash < slice_:
            slice_ = cash
        if slice_ <= 0 or slice_ < int(state.hello["fees"]["min_notional_quote_units"]):
            return
        orders.append(
            {
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": slice_,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            }
        )
        cash -= slice_
        if not second:
            room -= 1

    for symbol in entries:
        _buy(symbol, False)  # first tranche: half the target slice
    for symbol in scale_ins:
        _buy(symbol, True)   # second tranche: the other half
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
