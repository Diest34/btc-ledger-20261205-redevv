# STRATEGY.md — BTC Ledger bot

## What it does

A trend-following bot for ETH, SOL and RAY quoted in BTC on 15-minute candles.
It starts with 1 BTC of paper money, buys an asset when that asset is in a
confirmed uptrend against BTC, holds through ordinary pullbacks, and sells
everything only when the whole portfolio has drawn down 3% from its peak. When
no asset is trending it stays flat in BTC.

## How it decides, line by line

The bot reads one JSON candle line per asset per 15-minute step
(`{"asset","t","open","high","low","close","volume":"0"}`, prices as integer
strings in pBTC) and answers each line with exactly one decision before the
next line is sent. It keeps, per asset, the history of closes, and it mirrors
the house ledger exactly — BTC balance, quantities, pending fills, latest
closes, all in integer pBTC — so it always knows its total holdings, what it
holds, and which of its orders are still waiting to fill at the next open.

**Entry** (only when the asset is not held, no order is pending for it, the
drawdown guard is not active, the asset was not just sold, and the step is
not past 280 of the 288):

- Fast momentum: the close is up more than 0.5% over the last 4 hours
  (16 steps); a *strong* entry needs more than 1.2%.
- Medium momentum: the close is up more than 1.5% over the last 12 hours
  (48 steps); strong needs more than 0.8%.
- Slow momentum: the close is up more than 1.0% over the last 24 hours
  (96 steps); strong needs more than 0.5%. Early in the window each
  momentum is measured over the history available (at least 8 steps).
- The close is above its 12-hour average by at least 0.1%, and that average
  is itself rising (today's 12h average above the one from 24 steps ago).
- Breadth: at least two of the three assets are in an uptrend at the same
  time (24h momentum above 0.5% and close above their 12h average).
  Alt/BTC trends move together; a lone bounce is noise, and this filter is
  what keeps the bot out of choppy windows.
- Size: 40% of total holdings on a standard entry, 50% on a strong one.
  A buy is only sent when the bot's own ledger says the BTC balance covers
  it after pending buys.

**Holding:** there is no exit on small pullbacks. A 15-minute candle moves
~0.3–0.5% on a normal day, so a 1–2% pullback inside a rally is noise; every
exit costs a 0.3% fee plus a fill at the next candle's open, and the backtests
show exits on momentum, moving-average or trailing-stop rules all lose money
to churn. A position is therefore held until the guard fires or the window
ends (the house sells everything at the latest closes at the end).

**Drawdown guard:** the bot tracks portfolio equity (BTC + positions at
latest closes) against its peak. While flat the peak resets to current
equity, so a realised loss cannot lock the bot out forever. While invested,
if equity falls 3% below its peak the bot sells every held position (100%
each, as its lines arrive) and takes no new entries for 16 steps. The guard
is the only exit, and it exists to cap the worst drawdown, which the score
multiplies against the final BTC.

**End of window:** no new buys after step 280 (the window is 288 steps);
orders decided on the last step would never fill anyway.

## Why this shape

The score is `final BTC × (1 − worst drawdown)`. Two things follow:

1. Drawdown is as costly as lost return, and it is already recorded the
   moment the equity curve dips — selling at the dip does not undo it. So
   the bot avoids *creating* drawdown (few trades, no churn, no catching
   falling knives) rather than trying to trade out of it.
2. The fee is 0.3% per fill and every order fills at the *next* candle's
   open, so a trade must clear ~0.6% round-trip plus lag. Signals weaker
   than that are noise. The entry bars above are set well clear of it.

## Backtests (exact replay of the house engine)

Practice window (the kit's frozen dev data, 2026-12-01 → 2026-12-04, 288 steps):

| Bot | Score (BTC) | Final BTC | Worst DD | Trades |
|-----|-------------|-----------|----------|--------|
| Hold (never trade) | 1.0000 | 1.0000 | 0.00% | 0 |
| House momentum baseline | 0.6209 | 0.7880 | 21.20% | 440 |
| Buy 33% of each, hold | 1.0544 | 1.0809 | 2.45% | 3 |
| Buy 100% ETH, hold | 1.0689 | 1.0886 | 1.81% | 1 |
| **This bot** | **1.0414** | **1.0667** | **2.37%** | **2** |

Out-of-sample: the same bot on ten other 72-hour windows of ETH/SOL/RAY
quoted in BTC (Binance spot klines, RAY via RAY/USDT ÷ BTC/USDT). Mean
score 0.987, worst window 0.953, best 1.018. It stays flat (score exactly
1.000, zero trades) in the two outright downtrend windows, and it scores
above 1.00 in five of the ten. The practice window — the only one cut from
the same pool recordings as the final — is its best result at 1.0414.

What the tuning showed, in order of importance: (1) a lone-asset entry
without the breadth filter loses ~3% per choppy window to false breakouts;
(2) any exit rule tighter than the guard (momentum, average-break, trailing
stop) loses money to churn — the baseline's 440 trades score 0.62; (3) the
guard's peak must reset while flat, or one realised loss locks the bot out
of the rest of the window; (4) sizing 40–50% per entry beats 20–30% when the
trend is real and costs little extra when it is not, because the guard caps
the downside.

## Risks

- The final window (2026-12-11 → 2026-12-14) is a fresh 72 hours. If alts
  fall against BTC the whole time, the bot stays flat and scores 1.000 with
  one or two small trades — it cannot win that window, only not lose it.
- If the rally comes in the first 24 hours, the bot enters late: momentum
  needs history, so the first entries can only fire once the trend is
  already established.
- A sharp crash late in the window, after the bot is 90% invested, is
  caught only by the 3% guard; the score would carry that drawdown.
- The bot assumes the window is 288 steps (no buys after step 280) and the
  asset universe is ETH, SOL, RAY, as the competition states.

## Runtime

Pure Python 3.13 standard library, no imports beyond `json` and `sys`, no
network, no clock, no randomness, no environment read. Deterministic: two
runs on the same candles give byte-identical decisions. Runs the 864-line
practice window in ~0.3 s, far inside the 300 s wall budget, and exits as
soon as stdin closes.
