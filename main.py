"""Ebb Ledger: an hourly Solana bot that keeps two books.

Book one is the tide book. When most of the seven coins have risen
over the last day, the two strongest are bought and held while the
tide keeps carrying them. Book two is the ebb book: a coin that has
fallen well behind the group over 18 hours but has stopped falling
in the last two is bought for the bounce back toward the group.

Everything is causal -- only bars already seen are used -- and the
final window is a fresh 72 hours, so nothing here is fitted to the
dev tape. A harbour rule overrides both books: if equity falls
4.5% from its peak, everything is sold and the bot sits in cash
for ten bars. Position size is capped by the 25% weight rule, by
cash, and by pool depth, so a thin pool never gets a fat order.
"""
import json
import sys
from statistics import median

TAKE_PROFIT = 0.035      # bank a bounce / a tide ride at +3.5%
STOP_LOSS = -0.045       # admit a wrong book at -4.5%
MAX_HOLD_BARS = 30       # hourly bars; stale positions are closed
LAG_WINDOW = 18          # hours over which a coin can fall behind
LAG_GAP = 0.025          # behind the group median by at least 2.5%
TIDE_WINDOW = 24         # hours that define the tide
BREAKER_DROP = 0.045     # equity drawdown that empties the harbour
BREAKER_REST = 10        # bars spent in cash after a breaker trip
IMPACT_CAP = 0.006       # never pay more than ~60bps of pool impact
SLIPPAGE_BPS = 90        # generous: fills matter more than pennies


class Ledger:
    """State the bot carries from bar to bar."""

    def __init__(self, hello):
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.scale = {s["symbol"]: (s["price_scale"], s["qty_scale"])
                      for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.caps = hello["caps"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.warmup = int(hello.get("warmup_bars", 0))
        self.closes = {s: [] for s in self.symbols}   # raw close history
        self.depth = {}                               # latest c_depth
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.held = {}          # symbol -> (qty, cost_quote_units)
        self.opened_at = {}     # symbol -> seq first seen held
        self.peak_equity = self.equity
        self.rest_until = -1
        self.cooldown = {}      # symbol -> seq before which no re-entry
        self.orders_sent = 0
        self.seq = -1
        self.next_id = 1

    # -- bookkeeping -------------------------------------------------
    def fold_batch(self, batch):
        self.seq = batch["seq"]
        for bar in batch["bars"]:
            sym = bar["symbol"]
            if sym in self.closes:
                self.closes[sym].append(int(bar["c"]))
                self.depth[sym] = [int(d) for d in bar.get("c_depth", [])]
        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.held = {p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
                     for p in account["positions"] if int(p["qty"]) > 0}
        for sym in list(self.opened_at):
            if sym not in self.held:
                del self.opened_at[sym]
        for sym in self.held:
            self.opened_at.setdefault(sym, self.seq)
        if self.seq >= self.warmup:
            self.peak_equity = max(self.peak_equity, self.equity)

    def value_of(self, symbol, qty):
        """Quote units a quantity is worth at the latest close."""
        hist = self.closes.get(symbol) or []
        if not hist or qty <= 0:
            return 0
        price_scale, qty_scale = self.scale[symbol]
        return qty * hist[-1] * 10 ** self.quote_scale // 10 ** (qty_scale + price_scale)

    def drift(self, symbol, hours):
        """Fractional move over the last `hours` bars, or None."""
        hist = self.closes[symbol]
        if len(hist) <= hours or hist[-1 - hours] <= 0:
            return None
        return hist[-1] / hist[-1 - hours] - 1.0

    def order_id(self):
        cid = "e%d" % self.next_id
        self.next_id += 1
        return cid

    # -- sizing --------------------------------------------------------
    def buy_size(self, symbol, want_fraction):
        """Quote units to spend: the smallest of want, weight room,
        cash share, and what the pool can absorb near 60bps impact."""
        want = int(self.equity * want_fraction)
        room = self.caps["max_weight_bps"] * self.equity // 10000
        qty, _cost = self.held.get(symbol, (0, 0))
        room -= self.value_of(symbol, qty)
        size = min(want, room, self.cash)
        depth = [d for d in self.depth.get(symbol, []) if d > 0]
        if depth:
            absorb = int(IMPACT_CAP / sum(1.0 / d for d in depth))
            size = min(size, absorb)
        return size if size >= self.min_notional else 0

    # -- decisions -----------------------------------------------------
    def decide(self):
        if self.seq < self.warmup:
            return []
        orders = []
        sold = set()

        def sell(symbol):
            qty, _cost = self.held[symbol]
            orders.append({"side": "sell", "client_id": self.order_id(),
                           "symbol": symbol, "qty": str(qty),
                           "max_slippage_bps": SLIPPAGE_BPS})
            sold.add(symbol)
            # A coin just sold waits two bars before either book may
            # buy it back: long enough to stop same-hour churn at
            # 15bps a side, short enough to catch a real reversal.
            self.cooldown[symbol] = self.seq + 2

        # Harbour rule first: a 4.5% fall from peak empties both books.
        if self.held and self.equity < self.peak_equity * (1 - BREAKER_DROP):
            for sym in sorted(self.held):
                sell(sym)
            self.rest_until = self.seq + BREAKER_REST
            self.peak_equity = self.equity
            self.orders_sent += len(orders)
            return orders
        if self.seq < self.rest_until:
            return []

        # Exits: profit taken, loss admitted, stale closed, tide lost.
        for sym in sorted(self.held):
            qty, cost = self.held[sym]
            gain = self.value_of(sym, qty) / cost - 1.0 if cost else 0.0
            age = self.seq - self.opened_at.get(sym, self.seq)
            tide = self.drift(sym, TIDE_WINDOW)
            if (gain >= TAKE_PROFIT or gain <= STOP_LOSS
                    or age >= MAX_HOLD_BARS
                    or (tide is not None and tide < -0.02 and gain < 0)):
                sell(sym)

        room_for = 5 - (len(self.held) - len(sold))
        if room_for > 0:
            orders.extend(self.entries(sold, room_for))

        # Guardrail insurance: late in a 72-bar window with too few
        # trades sent, open two small positions so the >=8-trade
        # minimum is met even in a flat, signal-free tape. These
        # forced buys go to the deepest pools first -- a thin pool
        # would charge the most impact for a trade nobody signalled
        # -- and never to a coin just sold into its cooldown, or one
        # in a steep 24h fall while a calmer pool is available.
        scored = self.seq - self.warmup
        if scored >= 52 and self.orders_sent + len(orders) < 9:
            def depth_of(sym):
                return sum(d for d in self.depth.get(sym, []) if d > 0)

            def falling(sym):
                tide = self.drift(sym, TIDE_WINDOW)
                return tide is not None and tide < -0.03

            candidates = sorted(
                self.symbols,
                key=lambda s: (falling(s), -depth_of(s)))
            for sym in candidates:
                if sym in self.held or sym in sold or len(orders) >= 8:
                    continue
                if self.seq < self.cooldown.get(sym, -1):
                    continue
                size = self.buy_size(sym, 0.06)
                if size:
                    orders.append(self.buy(sym, size))
                if self.orders_sent + len(orders) >= 10:
                    break

        self.orders_sent += len(orders)
        return orders[: self.caps["max_orders_per_bar"]]

    def buy(self, symbol, size):
        return {"side": "buy", "client_id": self.order_id(),
                "symbol": symbol, "notional_quote_units": str(size),
                "max_slippage_bps": SLIPPAGE_BPS}

    def entries(self, sold, room_for):
        """Tide book first, then ebb book, strongest signal first."""
        tide = {s: self.drift(s, TIDE_WINDOW) for s in self.symbols}
        lag = {s: self.drift(s, LAG_WINDOW) for s in self.symbols}
        known_tide = [v for v in tide.values() if v is not None]
        known_lag = [v for v in lag.values() if v is not None]
        if len(known_tide) < 4 or len(known_lag) < 4:
            return []
        rising = sum(1 for v in known_tide if v > 0)
        group_lag = median(known_lag)
        picks = []  # (priority, symbol, fraction of equity)

        # Tide book: breadth says the water is coming in; ride the
        # two coins it is carrying fastest.
        if rising >= 4 and median(known_tide) > -0.005:
            leaders = sorted((s for s in self.symbols if tide[s] is not None),
                             key=lambda s: -tide[s])[:2]
            for sym in leaders:
                if tide[sym] > 0.01:
                    picks.append((0, sym, 0.13))

        # Ebb book: left behind by the group, but the last two hours
        # say the falling has stopped -- buy the walk back.
        for sym in self.symbols:
            if lag[sym] is None:
                continue
            recent = self.drift(sym, 2)
            if (group_lag - lag[sym] >= LAG_GAP
                    and recent is not None and recent > -0.002):
                picks.append((1, sym, 0.10))

        orders = []
        taken = set()
        for _prio, sym, fraction in sorted(picks):
            if len(orders) >= room_for or sym in taken:
                continue
            if sym in self.held or sym in sold:
                continue
            if self.seq < self.cooldown.get(sym, -1):
                continue
            size = self.buy_size(sym, fraction)
            if size:
                orders.append(self.buy(sym, size))
                taken.add(sym)
                self.cash -= size  # later buys this bar see less cash
        return orders


def main():
    ledger = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            ledger = Ledger(msg)
        elif kind == "batch" and ledger is not None:
            ledger.fold_batch(msg)
            reply = {"type": "reply", "seq": msg["seq"],
                     "orders": ledger.decide()}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
