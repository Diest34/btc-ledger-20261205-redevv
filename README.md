# btc-ledger-20261205-redevv

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Diest34/btc-ledger-20261205-redevv/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Diest34/btc-ledger-20261205-redevv/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A trend-following BTC Ledger bot: it rides ETH, SOL and RAY uptrends against
BTC and stays flat in BTC otherwise, for the
[make.fun bounty of the same name](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4).

## Run it

```sh
python3 main.py
```

It reads one JSON candle line per asset per 15-minute step on stdin
(`{"asset","t","open","high","low","close","volume":"0"}`, prices as integer
strings in pBTC) and writes exactly one decision per line on stdout
(`{"action":"hold"}` or `{"action":"buy","pct":N}` /
`{"action":"sell","pct":N}`, N a whole number 20–100). See
[STRATEGY.md](STRATEGY.md) for how it decides.

```sh
python3 test_entry.py   # local protocol smoke tests (no kit data needed)
```

## How it works

`main.py` (Python 3.13, standard library only, no network, deterministic)
mirrors the house ledger exactly — BTC balance, positions, pending fills —
and trades only on a confirmed, market-wide uptrend:

- **Entry:** 4h, 12h and 24h momentum all positive, the close above its
  12h average with that average rising, and at least two of the three
  assets trending up at the same time (breadth — a lone bounce is noise).
  Size 40% of total holdings, 50% on a strong signal.
- **Holding:** no exit on small pullbacks — they are normal in a rally
  and every exit costs a 0.3% fee plus a fill at the next open.
- **Guard:** if portfolio equity falls 3% below its peak, everything is
  sold and no new entries are taken for 16 steps.

## Local results

Exact replay of the house engine on the kit's practice window
(2026-12-01 → 2026-12-04, 288 steps):

- **Score 1.0414 BTC** — final BTC 1.0667, worst drawdown 2.37%,
  2 trades, 0 rejects, deterministic across two runs, ~0.3 s runtime.
- For comparison on the same window: never trading scores 1.0000, the
  house momentum baseline scores 0.6209 (440 trades), buy-and-hold
  100% ETH scores 1.0689.
- Out-of-sample (ten other 72-hour windows): mean score 0.987, worst
  0.953; the bot stays flat (score exactly 1.000, zero trades) in both
  outright downtrend windows.

## Referral

Built with [make.fun](https://make.fun) — referral code `y12bs3e6`.

## License

MIT — see [LICENSE](LICENSE).
