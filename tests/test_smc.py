"""quant/smc.py (the smart-money read ported from Market Lab) and its browser twin,
firebase/next/ml/mlsmc.js.

The pop-up chart computes its read in JavaScript (any timeframe, from the published 1-minute bars),
while the tiles carry the read the server computed in Python. Two implementations that drift apart
would show one structure on a tile and another on the chart it opens, so the last test runs both on
the same bars and requires the same answer.
"""
import json
import os
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

import smc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "firebase", "next", "ml", "mlsmc.js")


def session(day, closes, minutes=5, volume=True, open_px=None):
    """5-minute bars from 09:15 IST for a list of closes; open = previous close."""
    t0 = pd.Timestamp(f"{day} 09:15", tz="Asia/Kolkata").tz_convert("UTC")
    idx = pd.DatetimeIndex([t0 + pd.Timedelta(minutes=minutes * i) for i in range(len(closes))])
    c = np.asarray(closes, float)
    o = np.r_[open_px if open_px is not None else c[0], c[:-1]]
    h = np.maximum(o, c) + 0.2
    lo = np.minimum(o, c) - 0.2
    v = np.full(len(c), 1000.0) if volume else np.zeros(len(c))
    return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": v}, index=idx)


def walk(seed, n=75, start=100.0):
    rng = np.random.default_rng(seed)
    return start * np.exp(np.cumsum(rng.normal(0, 0.004, n)))


def two_days(seed):
    a = walk(seed)
    b = walk(seed + 1000, start=a[-1] * (1 + np.random.default_rng(seed).normal(0, 0.01)))
    return pd.concat([session("2026-12-07", a), session("2026-12-08", b)])


# ----------------------------------------------------------------------------- patterns
def test_bullish_fvg_found_and_tracked():
    df = session("2026-12-08", [100, 100, 100, 101, 104, 105, 105.5, 106] + [106] * 30)
    gaps = [g for g in smc.fvgs(df) if g["dir"] == 1]
    assert gaps, "a three-candle gap up should be found"
    g = gaps[0]
    assert g["lo"] < g["hi"]
    assert g["status"] in ("untouched", "touched, not filled", "filled")


def test_break_of_structure_then_change_of_character():
    up = list(np.linspace(100, 110, 20)) + [108, 107, 109, 112, 115]   # rally, dip, new high
    down = list(np.linspace(114, 100, 20))                             # through the last swing low
    a = smc.analyse(session("2026-12-08", up + down), 2)
    kinds = [(e["type"], e["dir"]) for _, e in a["events"].iterrows()]
    assert ("BOS", "bull") in kinds
    assert ("CHoCH", "bear") in kinds
    assert a["bias"] == "bearish"


def test_previous_day_high_sweep_is_reported():
    prev = session("2026-12-07", list(np.linspace(100, 105, 75)))
    today = session("2026-12-08", [104] * 10 + [106, 107, 105] + [104] * 30, open_px=104)
    r = smc.read(pd.concat([prev, today]))
    assert any(s.startswith("PDH ") for s in r["liquidity"]["swept"])
    assert any("PDH swept" == e["text"] for e in r["events"])


def test_too_few_bars_gives_no_read():
    assert smc.read(session("2026-12-08", [100] * 29)) is None
    assert smc.tape_read(session("2026-12-08", [100] * 11)) is None


def test_index_without_volume_has_no_vwap():
    r = smc.read(session("2026-12-08", walk(3, 60), volume=False))
    assert "vwap" not in r and r["chart"]["vwap"] == []


def test_tape_read_shape():
    t = smc.tape_read(two_days(7))
    assert set(t) == {"struct", "ob", "fvg", "liq", "ev"}
    for m, d in t["ev"]:
        assert isinstance(m, int) and d in (1, -1)


def test_read_is_json_safe():
    json.dumps(smc.read(two_days(11)))


# ----------------------------------------------------------------------------- Python vs JavaScript
def _close(a, b, path="$"):
    if isinstance(a, dict) and isinstance(b, dict):
        assert set(a) == set(b), f"{path}: keys {sorted(set(a) ^ set(b))}"
        for k in a:
            _close(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list) and isinstance(b, list):
        assert len(a) == len(b), f"{path}: {len(a)} vs {len(b)} items"
        for i, (x, y) in enumerate(zip(a, b)):
            _close(x, y, f"{path}[{i}]")
    elif isinstance(a, bool) or isinstance(b, bool) or a is None or b is None or isinstance(a, str):
        assert a == b, f"{path}: {a!r} vs {b!r}"
    else:
        assert abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(a))), f"{path}: {a} vs {b}"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_javascript_read_matches_python(tmp_path):
    cases = []
    for seed in range(12):
        df = two_days(seed)
        bars = [{"time": int(t.timestamp()), "open": r.open, "high": r.high, "low": r.low,
                 "close": r.close, "volume": r.volume} for t, r in df.iterrows()]
        cases.append({"bars": bars, "py": smc.read(df, 2)})
    src = tmp_path / "cases.json"
    src.write_text(json.dumps([c["bars"] for c in cases]))
    script = ("const m=require(process.argv[1]);const fs=require('fs');"
              "const cs=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));"
              "process.stdout.write(JSON.stringify(cs.map(b=>m.read(b,2))));")
    out = subprocess.run(["node", "-e", script, JS, str(src)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    js = json.loads(out.stdout)
    for i, (c, j) in enumerate(zip(cases, js)):
        _close(json.loads(json.dumps(c["py"])), j, f"case {i}")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_javascript_resample_anchors_at_915():
    script = ("const m=require(process.argv[1]);const t0=Date.parse('2026-12-08T03:45:00Z')/1000;"
              "const b=[...Array(30)].map((_,i)=>({time:t0+60*i,open:i,high:i+1,low:i-1,close:i+.5,volume:10}));"
              "process.stdout.write(JSON.stringify(m.resample(b,'15m')));")
    out = subprocess.run(["node", "-e", script, JS], capture_output=True, text=True, timeout=30)
    r = json.loads(out.stdout)
    t0 = int(pd.Timestamp("2026-12-08 03:45", tz="UTC").timestamp())
    assert [x["time"] for x in r] == [t0, t0 + 900]
    assert r[0] == {"time": t0, "open": 0, "high": 15, "low": -1, "close": 14.5, "volume": 150}
