"""Daily TKBB eligibility (Standard No.1 §3.1) and validation against official participation lists.
Review at each statement's availability: ratios against max(total assets, market value at review);
excess <= 10% of a threshold -> watch (stays eligible); excess > 10% -> excluded; watch at two
consecutive reviews -> excluded. Status holds until the next review; a statement older than 400 days -> unknown.
Usage: python tkbb_status.py PANELDIR THB.csv.gz SEGMENTS.csv OUTDIR"""
import sys, json, pathlib
import numpy as np, pandas as pd
P, THB, SEG, OUT = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3], pathlib.Path(sys.argv[4]); OUT.mkdir(parents=True, exist_ok=True)
TH = {"debt": .33, "assets": .33, "income": .05}
prices = pd.read_csv(P / "prices.csv", parse_dates=["date"])
shares = pd.read_csv(P / "shares.csv", parse_dates=["effective_from"])
fin = pd.read_csv(P / "financials.csv", parse_dates=["available_at", "period_end"])
sessions = pd.DatetimeIndex(sorted(prices.date.unique()))
out = []
for sym, px in prices.groupby("symbol"):
    px = px.set_index("date").sort_index()
    sh = shares[shares.symbol == sym].sort_values("effective_from").set_index("effective_from").shares_outstanding
    sh = sh[~sh.index.duplicated(keep="last")]
    mv = px.close * sh.reindex(px.index.union(sh.index)).ffill().reindex(px.index)
    f = fin[fin.symbol == sym].sort_values(["available_at", "period_end"])
    status = pd.Series("unknown", index=px.index); reason = pd.Series("missing_financials", index=px.index)
    ratios = pd.DataFrame(index=px.index, columns=["debt", "assets", "income"], dtype=float)
    prev_watch, latest_end = False, pd.Timestamp.min
    for _, r in f.iterrows():
        if r.period_end <= latest_end: continue          # a late old report never overrides a newer one
        latest_end = r.period_end
        start = px.index[px.index >= r.available_at]
        if not len(start): continue
        t0 = start[0]
        denom = max(r.total_assets, mv.get(t0, np.nan) if np.isfinite(mv.get(t0, np.nan)) else r.total_assets)
        rat = {"debt": r.interest_bearing_debt / denom, "assets": r.interest_bearing_assets / denom,
               "income": r.noncompliant_revenue / r.total_revenue if r.total_revenue > 0 else np.nan}
        excess = {k: rat[k] / TH[k] - 1 for k in TH if np.isfinite(rat[k])}
        if not r.activity_pass:
            st, why = "ineligible", f"activity:{r.activity_reason}"
        elif any(e > .10 for e in excess.values()):
            st, why = "ineligible", "ratio_above_tolerance:" + ",".join(k for k, e in excess.items() if e > .10)
        elif any(e > 0 for e in excess.values()):
            st, why = ("ineligible", "ratio_above_threshold_two_reviews") if prev_watch else ("eligible", "watch_within_10pct_tolerance")
        else:
            st, why = "eligible", "pass"
        prev_watch = any(e > 0 for e in excess.values())
        mask = px.index >= t0
        status[mask], reason[mask] = st, why
        for k in rat: ratios.loc[mask, k] = rat[k]
        stale = mask & ((px.index - r.period_end).days > 400)
        status[stale], reason[stale] = "unknown", "stale_financials"
    out.append(pd.DataFrame({"date": px.index, "symbol": sym, "status": status.values, "reason": reason.values,
                             "debt_ratio": ratios.debt.values, "assets_ratio": ratios.assets.values,
                             "income_ratio": ratios.income.values}))
st = pd.concat(out)
st.to_csv(OUT / "tkbb_daily_status.csv.gz", index=False)
# --- validation
seg = pd.read_csv(SEG, encoding="utf-8-sig", parse_dates=["from (inclusive)", "to (inclusive)"]); seg.columns = ["symbol", "index", "ticker", "from", "to"]
mem = []
for _, r in seg.iterrows():
    dd = sessions[(sessions >= r["from"]) & (sessions <= r["to"])]
    mem.append(pd.DataFrame({"date": dd, "symbol": r.symbol, "index": r["index"]}))
mem = pd.concat(mem)
xk = mem[mem["index"] == "XK100"][["date", "symbol"]].drop_duplicates().merge(st, on=["date", "symbol"], how="left")
b = pd.read_csv(THB, usecols=["date", "code", "in_xktum"], parse_dates=["date"])
dc = pd.read_csv(P / "daily_checks.csv.gz", usecols=["symbol", "date", "code"], parse_dates=["date"])
off = dc.merge(b, on=["date", "code"], how="left")
off = off[off.date >= "2023-09-25"].merge(st, on=["date", "symbol"], how="left")
members = mem[["date", "symbol"]].drop_duplicates()
off = off.merge(members, on=["date", "symbol"])                       # index members only
off["official"] = off.in_xktum.astype(str).isin(["1", "1.0", "True"])
known = off[off.status != "unknown"]
cm = pd.crosstab(known.official, known.status == "eligible")
res = {"xk100_member_days": int(len(xk)),
       "xk100_status_share": xk.status.value_counts(normalize=True).round(4).to_dict(),
       "official_list_from_2023_09_25_member_days": int(len(off)),
       "unknown_share": round(float((off.status == "unknown").mean()), 4),
       "confusion_official_vs_computed": {f"official={a}": {f"computed_eligible={c}": int(cm.loc[a, c]) for c in cm.columns} for a in cm.index},
       "agreement": round(float((known.official == (known.status == "eligible")).mean()), 4),
       "recall_of_official_eligible": round(float((known[known.official].status == "eligible").mean()), 4),
       "precision_computed_eligible": round(float(known[known.status == "eligible"].official.mean()), 4)}
xk_fail = xk[xk.status == "ineligible"].reason.str.split(":").str[0].value_counts(normalize=True).round(3).to_dict()
res["xk100_ineligible_reasons"] = xk_fail
fp = known[(~known.official) & (known.status == "eligible")].symbol.value_counts().head(15).to_dict()
fn = known[(known.official) & (known.status != "eligible")]
res["computed_eligible_not_official_top"] = fp
res["official_not_computed_top"] = fn.symbol.value_counts().head(15).to_dict()
res["official_not_computed_reasons"] = fn.reason.str.split(":").str[0].value_counts().to_dict()
(OUT / "tkbb_validation.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
print(json.dumps(res, indent=1, ensure_ascii=False))
