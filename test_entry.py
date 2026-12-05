"""Local smoke tests for main.py (no kit data needed).

Run: python3 test_entry.py
Checks: one well-formed decision per input line (hold, or buy/sell with an
integer pct 20-100); malformed input is answered with a hold, never a crash;
two runs over the same feed give byte-identical decisions; a strong rally is
bought and a flat feed is left alone; the bot exits promptly at end of input.
"""
import json
import subprocess
import sys

BOT = ["python3", "-P", "-s", "main.py"]
STEP = 15 * 60_000
T0 = 1796084100000  # a 15-minute boundary


def candle(asset, k, price_pbtc, open_pbtc=None):
    o = open_pbtc if open_pbtc is not None else price_pbtc
    return {"asset": asset, "t": T0 + k * STEP, "open": str(o),
            "high": str(max(o, price_pbtc)), "low": str(min(o, price_pbtc)),
            "close": str(price_pbtc), "volume": "0"}


def run_bot(lines):
    inp = "".join(json.dumps(x, separators=(",", ":")) + "\n" for x in lines)
    p = subprocess.run(BOT, input=inp, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, f"bot exited {p.returncode}: {p.stderr[:500]}"
    assert p.stderr == "", f"bot wrote to stderr: {p.stderr[:500]}"
    out = p.stdout.strip().split("\n") if p.stdout.strip() else []
    return out


def check_decisions(out, n):
    assert len(out) == n, f"expected {n} decisions, got {len(out)}"
    for line in out:
        d = json.loads(line)
        assert set(d) in ({"action"}, {"action", "pct"}), f"bad keys: {d}"
        if d["action"] == "hold":
            assert set(d) == {"action"}, f"hold with extra keys: {d}"
        else:
            assert d["action"] in ("buy", "sell"), f"bad action: {d}"
            assert type(d["pct"]) is int and 20 <= d["pct"] <= 100, f"bad pct: {d}"


def feed(prices):
    """prices: {asset: [close_pbtc, ...]}; one line per asset per step, ETH/SOL/RAY."""
    lines = []
    n = max(len(v) for v in prices.values())
    for k in range(n):
        for a in ("ETH", "SOL", "RAY"):
            series = prices[a]
            c = series[min(k, len(series) - 1)]
            o = series[min(k - 1, len(series) - 1)] if k else c
            lines.append(candle(a, k, c, o))
    return lines


def test_protocol_and_determinism():
    prices = {
        "ETH": [28000000000 + i * 10000000 for i in range(120)],
        "SOL": [1200000000 + i * 1000000 for i in range(120)],
        "RAY": [23000000 + i * 10000 for i in range(120)],
    }
    lines = feed(prices)
    out1 = run_bot(lines)
    out2 = run_bot(lines)
    assert out1 == out2, "run is not deterministic"
    check_decisions(out1, len(lines))
    buys = sum(1 for d in out1 if json.loads(d)["action"] == "buy")
    assert buys >= 1, "rally feed produced no buy"
    print(f"protocol+determinism: PASS ({len(lines)} lines, {buys} buys)")


def test_flat_feed_stays_out():
    prices = {a: [10000000000] * 120 for a in ("ETH", "SOL", "RAY")}
    prices["SOL"] = [1200000000] * 120
    prices["RAY"] = [23000000] * 120
    out = run_bot(feed(prices))
    check_decisions(out, 360)
    assert all(json.loads(d)["action"] == "hold" for d in out), "flat feed traded"
    print("flat feed stays out: PASS")


def test_malformed_input():
    raw = "\n".join([
        "not json",
        '{"asset":"ETH"}',
        '{"asset":"ETH","t":"x","open":"1","close":"2"}',
        '{"asset":"DOGE","t":1,"open":"1","close":"2"}',
        json.dumps(candle("ETH", 0, 28000000000)),
        "",
    ]) + "\n"
    p = subprocess.run(BOT, input=raw, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, f"bot exited {p.returncode}: {p.stderr[:500]}"
    out = p.stdout.strip().split("\n")
    assert len(out) == 6, f"expected 6 decisions, got {len(out)}"
    assert all(json.loads(d) == {"action": "hold"} for d in out), out
    print("malformed input answered with holds: PASS")


def test_crash_sells_everything():
    up = [28000000000 + i * 200000000 for i in range(60)]
    down = [up[-1] - i * 400000000 for i in range(1, 61)]
    sol_up = [1200000000 + i * 6000000 for i in range(60)]
    sol_down = [sol_up[-1] - i * 12000000 for i in range(1, 61)]
    prices = {"ETH": up + down, "SOL": sol_up + sol_down, "RAY": [23000000] * 120}
    out = run_bot(feed(prices))
    check_decisions(out, 360)
    acts = [json.loads(d)["action"] for d in out]
    assert "buy" in acts, "rally leg produced no buy"
    assert "sell" in acts, "crash leg produced no sell (guard did not fire)"
    print("crash triggers the guard sell: PASS")


if __name__ == "__main__":
    test_protocol_and_determinism()
    test_flat_feed_stays_out()
    test_malformed_input()
    test_crash_sells_everything()
    print("test_entry.py: 4/4 PASS")
