"""eligibility.csv from the OFFICIAL TKBB screening outcome (researcher decision 01.12.2026):
  1) XK100 membership intervals (every XK100 member passed the official TKBB/BIST participation screen)
  2) from 25.09.2023, the daily official BIST Katılım Tüm flag in the exchange bulletin (adds compliant
     stocks outside XK100; within the sample: ALTNY, SARKY, TABGD on 121 member-days)
Only days on which the stock is a member of XK100 or XU100 are attested (no look-ahead through price windows).
Absence of an attestation means not eligible (engine: missing_eligibility).
Usage: python build_eligibility.py SEGMENTS.csv THB.csv.gz DAILY_CHECKS.csv.gz OUT.csv"""
import sys
import pandas as pd
SEG, THB, DC, OUT = sys.argv[1:5]
seg = pd.read_csv(SEG, encoding="utf-8-sig", parse_dates=["from (inclusive)", "to (inclusive)"])
seg.columns = ["symbol", "index", "ticker", "from", "to"]
xk = seg[seg["index"] == "XK100"]
b = pd.read_csv(THB, usecols=["date", "code", "in_xktum"], parse_dates=["date"])
dc = pd.read_csv(DC, usecols=["symbol", "date", "code"], parse_dates=["date"])
sessions = pd.DatetimeIndex(sorted(dc.date.unique())); pos = {d: i for i, d in enumerate(sessions)}
days = []
for _, r in xk.iterrows():
    dd = sessions[(sessions >= r["from"]) & (sessions <= r["to"])]
    days.append(pd.DataFrame({"symbol": r.symbol, "date": dd, "src": "XK100"}))
o = dc.merge(b, on=["date", "code"])
o = o[(o.date >= "2023-09-25") & o.in_xktum.astype(str).isin(["1", "1.0", "True"])]
# Only while the stock is a member of XK100 or XU100: price windows extend before entry into an index,
# and eligibility there would let a portfolio buy a stock because it is known to enter later (look-ahead).
member = []
for _, r in seg.iterrows():
    dd = sessions[(sessions >= r["from"]) & (sessions <= r["to"])]
    member.append(pd.DataFrame({"symbol": r.symbol, "date": dd}))
member = pd.concat(member).drop_duplicates()
days.append(o[["symbol", "date"]].merge(member, on=["symbol", "date"]).assign(src="XKTUM"))
d = pd.concat(days).groupby(["symbol", "date"]).src.agg(lambda x: "+".join(sorted(set(x)))).reset_index()
labels = {"XK100": "TKBB_official:XK100_membership", "XKTUM": "TKBB_official:BIST_Katilim_Tum_bulletin_flag",
          "XK100+XKTUM": "TKBB_official:XK100_and_Katilim_Tum"}
rows = []
for sym, g in d.groupby("symbol"):
    g = g.sort_values("date")
    run = ((g.date.map(pos).diff() != 1) | (g.src != g.src.shift())).cumsum()
    for _, r in g.groupby(run):
        src = r.src.iloc[0]
        rows.append({"symbol": sym, "available_at": r.date.min(), "effective_from": r.date.min(), "effective_to": r.date.max(),
                     "eligible": True, "rule_set": labels[src],
                     "source_url": "https://www.borsaistanbul.com/data/thb/" if src == "XKTUM" else
                     "https://github.com/abdalnour1992/IEAI-Sharia-Radar/tree/main/docs/evidence/xk100_membership_20261130"})
e = pd.DataFrame(rows).sort_values(["symbol", "effective_from"])
e.to_csv(OUT, index=False, date_format="%Y-%m-%d")
print(len(e), "attestations for", e.symbol.nunique(), "securities;", e.rule_set.value_counts().to_dict())
