"""Replicate XU100 and XK100 daily total returns from their members and compare
with the official total-return indices.

Usage: python replicate_index.py PANELDIR SEGMENTS.csv INDEXDIR OUTDIR

Weights on day t = free-float market cap at the previous trading day (İş Yatırım
HAO_PD) of the members in force on day t; member return = total-return close
change. Reported uncapped and with a 10% single-stock cap. Agreement jointly
tests membership, prices, corporate-action factors (incl. dividends) and
free-float data.
"""
import json, sys, pathlib
import numpy as np, pandas as pd

PANEL, SEG, IDX, OUT = map(pathlib.Path, sys.argv[1:5]); OUT.mkdir(parents=True, exist_ok=True)
p = pd.read_csv(PANEL / "prices.csv", parse_dates=["date"])
ff = pd.read_csv(PANEL / "free_float.csv", parse_dates=["date"])
seg = pd.read_csv(SEG, encoding="utf-8-sig", parse_dates=["from (inclusive)", "to (inclusive)"])
seg.columns = ["symbol", "index", "ticker", "from", "to"]

ret = p.pivot(index="date", columns="symbol", values="total_return_close")
cal = ret.index
R = (ret / ret.ffill().shift(1) - 1)          # return since last trade; NaN on no-trade days
R = R.where(ret.notna(), 0.0)                  # suspended member: price unchanged
W = ff.pivot(index="date", columns="symbol", values="free_float_mcap_try").reindex(cal).ffill()

def capped(w, cap=0.10):
    w = w / w.sum()
    for _ in range(50):
        over = w > cap
        if not over.any(): break
        excess = (w[over] - cap).sum(); w[over] = cap
        free = ~over & (w > 0)
        w[free] += excess * w[free] / w[free].sum()
    return w

def official(code):
    d = pd.DataFrame(json.loads((IDX / f"{code}.json").read_text())["data"])
    s = d.assign(date=pd.to_datetime(d.hisTs)).set_index("date").clval.sort_index()
    return s.pct_change()

summary = {}
for idx, code, start in [("XU100", "XU100_CFNNTLTL", "2021-10-04"), ("XK100", "XK100_CFCNTLTL", "2021-11-15")]:
    sg = seg[seg["index"] == idx]
    off = official(code)
    rows = []
    days = [d for d in cal if d >= pd.Timestamp(start)]
    last_set, cf = None, None
    for t in days:
        mem = sg[(sg["from"] <= t) & (sg["to"] >= t)].symbol.unique()
        prev = cal[cal.get_loc(t) - 1]
        w = W.loc[prev, W.columns.intersection(mem)].dropna()
        w = w[w > 0]
        r = R.loc[t, w.index]
        # cap fixed at each rebalance (member-set change), then weights drift with prices
        if last_set is None or set(mem) != last_set:
            c = capped(w.copy()); cf = (c / (w / w.sum())).rename("cf"); last_set = set(mem)
        wd = w * cf.reindex(w.index).fillna(1.0); wd = wd / wd.sum()
        rows.append({"date": t, "members": len(mem), "weighted": len(w),
                     "rep_uncapped": float((w / w.sum() * r).sum()),
                     "rep_capped10": float((capped(w.copy()) * r).sum()),
                     "rep_capped10_drift": float((wd * r).sum()),
                     "max_weight": float((w / w.sum()).max())})
    d = pd.DataFrame(rows).set_index("date")
    d["official"] = off.reindex(d.index)
    # sessions missing from the official series (e.g. 24.04.2023) are kept for patching, not compared
    d[d.official.isna()].to_csv(OUT / f"{idx}_sessions_missing_official.csv")
    d = d.dropna(subset=["official"])
    d.to_csv(OUT / f"{idx}_replication_daily.csv")
    res = {}
    for col in ["rep_uncapped", "rep_capped10", "rep_capped10_drift"]:
        diff = d[col] - d.official
        res[col] = {"days": len(d), "corr": round(float(d[col].corr(d.official)), 6),
                    "mean_abs_diff_bps": round(float(diff.abs().mean() * 1e4), 2),
                    "median_abs_diff_bps": round(float(diff.abs().median() * 1e4), 2),
                    "tracking_error_annual_pct": round(float(diff.std() * np.sqrt(252) * 100), 3),
                    "days_abs_diff_over_10bps": int((diff.abs() > 1e-3).sum()),
                    "days_abs_diff_over_50bps": int((diff.abs() > 5e-3).sum()),
                    "cum_official_pct": round(float((1 + d.official).prod() - 1) * 100, 2),
                    "cum_replicated_pct": round(float((1 + d[col]).prod() - 1) * 100, 2)}
    res["members_min_max"] = [int(d.members.min()), int(d.members.max())]
    res["weighted_min"] = int(d.weighted.min())
    res["max_single_weight"] = round(float(d.max_weight.max()), 4)
    summary[idx] = res
    worst = (d.rep_capped10 - d.official).abs().sort_values(ascending=False).head(15)
    worst.rename("abs_diff").to_csv(OUT / f"{idx}_worst_days.csv")
(OUT / "replication_summary.json").write_text(json.dumps(summary, indent=1))
print(json.dumps(summary, indent=1))
