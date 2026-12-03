"""Put statements_q.csv (debt-monitor input) on the as-published basis.

İş Yatırım's quarterly balance sheets equal the published values for March, June and September (checked:
ARCLK, MIATK, THYAO 2023Q3 identical; June ratio to KAFİF 1.000), but its December values are the
TMS 29 restated comparatives from the following year's statements, in a later purchasing power and
published a year later. Each December row is therefore replaced by the values in the KAP annual report
as published: total assets, gross borrowings (current borrowings + current portion of non-current
borrowings + non-current borrowings) and cash + financial investments (cash and cash equivalents +
current + non-current financial investments). A December row without its KAP report is dropped, so the
monitor falls back to the previous quarter or to KAFİF (FY2019-FY2021 rows keep İş, which equals the published values).
Usage: python build_statements_q_published.py statements_q.csv kap_annual_v2.jsonl targets_all.csv OUT.csv LOG.json"""
import sys, json
import numpy as np, pandas as pd

SQ, KAP, TG, OUT, LOG = sys.argv[1:6]
q = pd.read_csv(SQ, parse_dates=["available_at", "period_end"])
tg = pd.read_csv(TG).dropna(subset=["study_symbol"])
kap = {}
for line in open(KAP):
    r = json.loads(line); it = r.get("items") or {}
    if "total_assets" in it and not it.get("error"):
        kap[r["idx"]] = (it, r["url"])
dec = q.period_end.dt.month == 12
log = {"december_rows": int(dec.sum()), "replaced": 0, "dropped_no_kap_report": 0,
       "median_ratio_isy_to_published_total_assets": {}}
ratios = []
keep = np.ones(len(q), bool)
idx_of = {(s, int(y)): int(i) for s, y, i in zip(tg.study_symbol, tg.year, tg.idx)}
for k in np.where(dec)[0]:
    sym, year = q.at[k, "symbol"], q.at[k, "period_end"].year
    hit = kap.get(idx_of.get((sym, year)))
    if hit is None:
        if year >= 2022:                       # restated basis in İş: drop; up to FY2021 İş equals the published values
            keep[k] = False; log["dropped_no_kap_report"] += 1
        else:
            log["kept_isy_pre_tms29"] = log.get("kept_isy_pre_tms29", 0) + 1
        continue
    it, url = hit
    ratios.append((year, q.at[k, "total_assets"] / it["total_assets"]))
    q.at[k, "total_assets"] = it["total_assets"]
    q.at[k, "gross_borrowings"] = sum(it.get(f, 0.0) for f in
                                      ["current_borrowings", "current_portion_noncurrent_borrowings", "noncurrent_borrowings"])
    q.at[k, "cash_and_investments"] = sum(it.get(f, 0.0) for f in
                                          ["cash", "current_financial_investments", "noncurrent_financial_investments"])
    q.at[k, "source_url"] = url
    log["replaced"] += 1
q = q[keep]
r = pd.DataFrame(ratios, columns=["year", "ratio"])
log["median_ratio_isy_to_published_total_assets"] = {int(y): round(float(g.ratio.median()), 4) for y, g in r.groupby("year")}
q.sort_values(["symbol", "period_end"]).to_csv(OUT, index=False, date_format="%Y-%m-%d")
json.dump(log, open(LOG, "w"), indent=1)
print(json.dumps(log, indent=1))
