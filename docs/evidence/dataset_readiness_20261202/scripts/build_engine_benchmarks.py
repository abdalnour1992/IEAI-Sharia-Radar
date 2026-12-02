"""Engine benchmarks.csv and market_factors.csv on the official session calendar.

Inputs: the official acquisition folder (fetch-official), the replication files of sessions missing
from the official series, and prices.csv (the session calendar = days with official bulletin trades).
  * 08.02.2023: the graphic series repeats the 07.02 level on a day the equity market was closed
    (earthquake); it is not a session and is dropped.
  * 24.04.2023: a trading session absent from the official graphic series; the total-return level is
    patched with the member-based replicated return (XU100: uncapped, median error 2.8 bps;
    XK100: capped 10% with drift, median error 1.6 bps). Logged.
  * TLREF has no 24.04.2023 value either; it is interpolated geometrically by calendar days between
    20.04 and 25.04 (one day), then market_controls aligns the accrual as in fetch-official.
Only the two total-return series used by the engine are written.
Usage: build_engine_benchmarks.py OFFICIAL_DIR REPL_DIR PRICES OUT_DIR START END
"""
import json, sys, pathlib
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]) if len(pathlib.Path(__file__).resolve().parents) > 4 else ".")
from ieai.official import market_controls, parse_index
from ieai.data import validate_frame

OFF, REPL, PRICES, OUT = map(pathlib.Path, sys.argv[1:5]); START, END = sys.argv[5:7]
OUT.mkdir(parents=True, exist_ok=True)
sessions = pd.DatetimeIndex(sorted(pd.read_csv(PRICES, usecols=["date"], parse_dates=["date"]).date.unique()))
window = sessions[(sessions >= START) & (sessions <= END)]
bench = pd.read_csv(OFF / "benchmarks.csv", parse_dates=["date"])
variant = {"BIST_100": ("XU100", "rep_uncapped"), "BIST_PARTICIPATION_100": ("XK100", "rep_capped10_drift")}
frames, log = [], {"dropped_non_sessions": {}, "patched_sessions": []}
for name, (code, col) in variant.items():
    s = bench[bench.benchmark == name].set_index("date").level.sort_index()
    extra = s.index.difference(sessions)
    log["dropped_non_sessions"][name] = [str(d.date()) for d in extra if START <= str(d.date()) <= END]
    s = s.drop(extra)
    miss = pd.read_csv(REPL / f"{code}_sessions_missing_official.csv", parse_dates=["date"])
    for _, r in miss.iterrows():
        prev = s[s.index < r.date]
        s.loc[r.date] = prev.iloc[-1] * (1 + r[col])
        log["patched_sessions"].append({"benchmark": name, "date": str(r.date.date()), "variant": col,
                                        "replicated_return": round(float(r[col]), 6)})
    s = s.sort_index()
    gaps = window.difference(s.index)
    if len(gaps):
        raise SystemExit(f"{name}: sessions still missing {list(gaps)[:5]}")
    frames.append(pd.DataFrame({"date": s.index, "benchmark": name, "level": s.values, "kind": "total_return", "currency": "TRY"}))
benchmarks = validate_frame("benchmarks.csv", pd.concat(frames))
benchmarks = benchmarks[benchmarks.date <= END]
benchmarks.to_csv(OUT / "benchmarks.csv", index=False, date_format="%Y-%m-%d")
tl = parse_index(json.loads((OFF / "raw" / "BISTTLREF.bin").read_bytes()), "BISTTLREF").set_index("date").level
for d in window.difference(tl.index):
    before, after = tl[tl.index < d], tl[tl.index > d]
    a, b = before.index[-1], after.index[0]
    share = (d - a).days / (b - a).days
    tl.loc[d] = before.iloc[-1] * (after.iloc[0] / before.iloc[-1]) ** share
    log.setdefault("tlref_interpolated", []).append({"date": str(d.date()), "between": [str(a.date()), str(b.date())]})
tl = tl.sort_index()
# full official history (so the first study session has its preceding closes), same calendar fixes
full = parse_index(json.loads((OFF / "raw" / "XU100_CFNNTLTL.bin").read_bytes()), "XU100_CFNNTLTL").set_index("date").level
full = full[(full.index < START) | full.index.isin(sessions)]
patched_xu = benchmarks[benchmarks.benchmark == "BIST_100"].set_index("date").level
full = pd.concat([full[full.index < START], patched_xu]).sort_index()
controls = market_controls(full.rename("level").reset_index(), tl.rename("level").reset_index(), START, END)
validate_frame("market_factors.csv", controls).to_csv(OUT / "market_factors.csv", index=False, date_format="%Y-%m-%d")
log.update({"sessions": len(window), "benchmark_rows": len(benchmarks), "market_factor_rows": len(controls)})
(OUT / "engine_benchmarks_log.json").write_text(json.dumps(log, indent=1))
print(json.dumps(log, indent=1))
