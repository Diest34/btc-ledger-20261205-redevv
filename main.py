# BTC Ledger bot (agent-fun/btc-ledger/v1): trend-following on ETH, SOL and RAY quoted in BTC.
#
# Strategy (see STRATEGY.md for the full reasoning): ride an asset's uptrend against
# BTC and stay in BTC when there is none. An entry needs all of: a positive fast (4h)
# and medium (12h) momentum, a positive 24h momentum, the price above its 12h average
# with that average itself rising, and at least two of the three assets trending up at
# the same time (breadth: alt/BTC trends move together; a lone bounce is noise). There
# is no exit on small pullbacks — they are normal in a rally and every exit costs a
# 0.3% fee plus a fill at the next open — only a portfolio-level drawdown guard sells
# everything, and it pauses new entries for a while. Trades are 40-50% of total
# holdings, so the bot is meaningfully invested when the trend is real and flat in
# BTC when it is not.
#
# Pure Python 3.13 standard library, deterministic, no network, no clock, no
# randomness. Every price is an exact integer (pBTC); floats appear only in signal
# ratios computed from integer closes, never in money. The bot mirrors the house
# ledger exactly (same integer arithmetic) so it always knows its BTC balance,
# positions and pending fills.

import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
START_PBTC = PBTC
FEE_NUM = 9970  # 0.3% fee: fills keep 9970/10000

# --- Strategy parameters (tuned on the practice window + 10 out-of-sample 72h
# --- windows; see STRATEGY.md). ----------------------------------------------
PARAMS = {
    "warmup": 16,          # steps of history before any trade (4h)
    "sma_len": 48,         # 12h average for the trend filter
    "entry_m4": 0.005,     # 4h momentum needed to enter
    "entry_m12": 0.015,    # 12h momentum needed to enter
    "entry_m24": 0.010,    # 24h momentum needed to enter
    "entry_size": 40,      # % of total holdings on a standard entry
    "strong_m4": 0.012,    # 4h momentum for a strong entry
    "strong_m12": 0.008,   # 12h momentum for a strong entry
    "strong_m24": 0.005,   # 24h momentum for a strong entry
    "strong_size": 50,     # % of total holdings on a strong entry
    "min_breadth": 2,      # assets in an uptrend needed before any entry
    "breadth_m24": 0.005,  # 24h momentum that counts an asset as trending up
    "sma_rising": True,    # entry needs the 12h average itself rising
    "entry_sma_break": 1.001,  # close must clear its 12h average by this much
    "guard_dd": 0.030,     # portfolio drawdown that sells everything
    "guard_cool": 16,      # steps of no new buys after the guard fires
    "sell_cool": 8,        # steps before re-buying an asset just sold
    "no_buy_after": 280,   # step index after which no new buys (window is 288)
}


def value(qty, price):
    return (qty * price) // PBTC


def after_fee(x):
    return (x * FEE_NUM) // 10000


class AssetState:
    __slots__ = ("closes", "pending", "last_buy_step", "cool_until")

    def __init__(self):
        self.closes = []          # close prices (int pBTC), oldest first
        self.pending = None       # (side, amount, t) of an order waiting to fill
        self.last_buy_step = -10 ** 9
        self.cool_until = -1      # step index before which no new buy


class Bot:
    def __init__(self, params=None):
        self.p = dict(PARAMS)
        if params:
            self.p.update(params)
        self.btc = START_PBTC
        self.qty = {"ETH": 0, "SOL": 0, "RAY": 0}
        self.latest = {}          # asset -> latest close (int)
        self.assets = {a: AssetState() for a in self.qty}
        self.step = 0             # current step index (counts 15-min steps)
        self.t0 = None
        self.peak = START_PBTC    # peak portfolio equity (pBTC)
        self.guard_until = -1     # step index before which no new buys

    # -- exact ledger mirror -------------------------------------------------
    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def _waiting_buys(self):
        return sum(st.pending[1] for st in self.assets.values()
                   if st.pending is not None and st.pending[0] == "buy")

    def _resolve_pending(self, asset, t, open_price):
        """Settle a pending order for `asset` at this candle's open (the fill), or
        drop it when the candle is later than the next step (no_candle)."""
        st = self.assets[asset]
        if st.pending is None:
            return
        side, amount, pt = st.pending
        if t == pt + STEP_MS:
            if side == "buy":
                q = (after_fee(amount) * PBTC) // open_price
                if q > 0:
                    self.btc -= amount
                    self.qty[asset] += q
            else:  # sell
                gross = value(amount, open_price)
                self.btc += after_fee(gross)
                self.qty[asset] -= amount
        # else: t > pt + STEP_MS, the order never filled; nothing changes.
        st.pending = None

    # -- signals --------------------------------------------------------------
    def _ret(self, closes, n):
        """close / close[-n-1] - 1 over n steps, shortening to the history
        available (at least 8 steps) early in the window; None when too little."""
        k = min(n, len(closes) - 1)
        if k < 8:
            return None
        a, b = closes[-1], closes[-1 - k]
        if b <= 0:
            return None
        return a / b - 1.0

    def _sma(self, closes, n):
        if not closes:
            return None
        w = closes[-n:]
        return sum(w) / len(w)

    def _uptrend(self, asset):
        """True when `asset` is in a medium-term uptrend: 24h momentum above the
        breadth bar and the close above its 12h average."""
        st = self.assets[asset]
        if len(st.closes) <= self.p["sma_len"]:
            return False
        m24 = self._ret(st.closes, 96)
        if m24 is None or m24 <= self.p["breadth_m24"]:
            return False
        sma = self._sma(st.closes, self.p["sma_len"])
        if sma is None or st.closes[-1] <= sma:
            return False
        return True

    def _breadth(self):
        return sum(1 for a in self.assets if self._uptrend(a))

    def _sell(self, asset, t):
        st = self.assets[asset]
        st.pending = ("sell", self.qty[asset], t)
        st.cool_until = self.step + self.p["sell_cool"]
        return {"action": "sell", "pct": 100}

    def _buy(self, asset, t, pct, eq):
        st = self.assets[asset]
        spend = (eq * pct) // 100
        st.pending = ("buy", spend, t)
        st.last_buy_step = self.step
        return {"action": "buy", "pct": pct}

    # -- decision --------------------------------------------------------------
    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return {"action": "hold"}
        if not isinstance(c, dict):
            return {"action": "hold"}
        asset, t = c.get("asset"), c.get("t")
        o, cl = c.get("open"), c.get("close")
        if asset not in self.assets or type(t) is not int:
            return {"action": "hold"}
        if not (isinstance(o, str) and o.isascii() and o.isdigit() and len(o) <= 20
                and isinstance(cl, str) and cl.isascii() and cl.isdigit() and len(cl) <= 20):
            return {"action": "hold"}
        open_p, close_p = int(o), int(cl)

        if self.t0 is None:
            self.t0 = t
        self.step = (t - self.t0) // STEP_MS
        self._resolve_pending(asset, t, open_p)
        self.latest[asset] = close_p

        st = self.assets[asset]
        st.closes.append(close_p)
        if len(st.closes) > 200:
            del st.closes[:-200]

        # Portfolio equity / drawdown guard (updated on every line).
        # While flat the peak resets to current equity: a realised loss must not
        # lock the bot out of every later trade; the guard only bites while invested.
        eq = self.equity()
        invested = any(q > 0 for q in self.qty.values()) or any(
            s.pending is not None for s in self.assets.values())
        if not invested:
            self.peak = eq
        elif eq > self.peak:
            self.peak = eq
        if self.peak > 0 and eq < self.peak * (1.0 - self.p["guard_dd"]):
            self.guard_until = self.step + self.p["guard_cool"]
            if self.qty[asset] > 0 and st.pending is None:
                return self._sell(asset, t)
            # This asset is not held; the others get their sells on their lines.
            return {"action": "hold"}
        guard = self.step < self.guard_until

        if len(st.closes) <= self.p["warmup"]:
            return {"action": "hold"}

        m4 = self._ret(st.closes, 16)
        m12 = self._ret(st.closes, 48)
        m24 = self._ret(st.closes, 96)
        sma = self._sma(st.closes, self.p["sma_len"])
        buy_pending = st.pending is not None and st.pending[0] == "buy"
        held = self.qty[asset] > 0 or buy_pending

        if held:
            # No exit on small pullbacks: they are normal in a rally and every
            # exit costs a fee plus a fill at the next open. Only the guard above
            # sells a held position.
            return {"action": "hold"}

        if (not guard and st.pending is None and self.step >= st.cool_until
                and self.step <= self.p["no_buy_after"]):
            # --- entries ----------------------------------------------------
            if m4 is None or m12 is None or m24 is None or sma is None:
                return {"action": "hold"}
            if close_p <= sma * self.p["entry_sma_break"]:
                return {"action": "hold"}
            if self._breadth() < self.p["min_breadth"]:
                return {"action": "hold"}
            if self.p["sma_rising"]:
                w = st.closes[-self.p["sma_len"]:]
                prev = (st.closes[-self.p["sma_len"] - 24:-24]
                        if len(st.closes) > self.p["sma_len"] + 24 else None)
                if prev and sum(w) / len(w) <= sum(prev) / len(prev):
                    return {"action": "hold"}
            strong = (m4 > self.p["strong_m4"] and m12 > self.p["strong_m12"]
                      and m24 > self.p["strong_m24"])
            std = (m4 > self.p["entry_m4"] and m12 > self.p["entry_m12"]
                   and m24 > self.p["entry_m24"])
            pct = self.p["strong_size"] if strong else (self.p["entry_size"] if std else 0)
            if pct:
                spend = (eq * pct) // 100
                if spend <= self.btc - self._waiting_buys():
                    return self._buy(asset, t, pct, eq)
        return {"action": "hold"}


def main():
    bot = Bot()
    out = sys.stdout
    src = sys.stdin.buffer
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
