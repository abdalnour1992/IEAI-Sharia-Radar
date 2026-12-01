"""Do KAFİF-based TKBB ratios reproduce the official participation list?
At each KAFİF review (publication session): ratios vs max(total assets, market value), tolerance rule
(<=10% excess -> watch; >10% -> out; watch twice -> out); activity answer 'EVET' -> out. Status holds to
the next form. Compared daily with the official BIST Katılım Tüm bulletin flag (from 25.09.2023) on
index-member days. Also reports the daily debt monitor's breach rate among officially compliant days.
Usage: python validate_kafif_tkbb.py PANELDIR THB.csv.gz SEGMENTS.csv OUT.json"""
import sys, json, pathlib
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/ieai-sharia-radar")
from ieai.debt_monitor import monitor
P, THB, SEG, OUT = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
prices = pd.read_csv(P / "prices.csv", parse_dates=["date"])
shares = pd.read_csv(P / "shares.csv", parse_dates=["effective_from"])
kafif = pd.read_csv(P / "kafif.csv", parse_dates=["available_at", "period_end"])
stq = pd.read_csv(P / "statements_q.csv", parse_dates=["available_at", "period_end"])
ev = pd.read_csv(P / "debt_events.csv", parse_dates=["available_at"])
sessions = pd.DatetimeIndex(sorted(prices.date.unique()))
TH = {"debt": .33, "assets": .33, "income": .05}
rows = []
for sym, px in prices.groupby("symbol"):
    px = px.set_index("date").sort_index()
    sh = shares[shares.symbol == sym].sort_values("effective_from").set_index("effective_from").shares_outstanding
    sh = sh[~sh.index.duplicated(keep="last")]
    mv = px.close * sh.reindex(px.index.union(sh.index)).ffill().reindex(px.index)
    st = pd.Series("unknown", index=px.index); prev_watch = False
    for _, r in kafif[kafif.symbol == sym].sort_values("available_at").iterrows():
        start = px.index[px.index >= r.available_at]
        if not len(start): continue
        t0 = start[0]; m0 = mv.get(t0, np.nan)
        denom = max(r.total_assets, m0) if np.isfinite(m0) else r.total_assets
        rat = {"debt": r.noncompliant_debts / denom, "assets": r.noncompliant_assets / denom, "income": r.noncompliant_income_pct / 100}
        exc = {k: rat[k] / TH[k] - 1 for k in TH if np.isfinite(rat[k])}
        flags = [str(r.get(c, "")).upper() == "EVET" for c in ("noncompliant_activity_in_articles",
                 "direct_noncompliant_activity", "supports_section_1_5_actions")]
        if any(flags): s = "out"
        elif any(e > .10 for e in exc.values()): s = "out"
        elif any(e > 0 for e in exc.values()): s = "out" if prev_watch else "in"
        else: s = "in"
        prev_watch = any(e > 0 for e in exc.values())
        st[px.index >= t0] = s
    rows.append(pd.DataFrame({"date": px.index, "symbol": sym, "kafif_status": st.values}))
ks = pd.concat(rows)
seg = pd.read_csv(SEG, encoding="utf-8-sig", parse_dates=["from (inclusive)", "to (inclusive)"]); seg.columns = ["symbol", "index", "ticker", "from", "to"]
mem = pd.concat([pd.DataFrame({"date": sessions[(sessions >= r["from"]) & (sessions <= r["to"])], "symbol": r.symbol}) for _, r in seg.iterrows()]).drop_duplicates()
b = pd.read_csv(THB, usecols=["date", "code", "in_xktum"], parse_dates=["date"])
dc = pd.read_csv(P / "daily_checks.csv.gz", usecols=["symbol", "date", "code"], parse_dates=["date"])
off = dc.merge(b, on=["date", "code"]); off = off[off.date >= "2023-09-25"]
off["official"] = off.in_xktum.astype(str).isin(["1", "1.0", "True"])
v = off.merge(mem, on=["date", "symbol"]).merge(ks, on=["date", "symbol"], how="left")
known = v[v.kafif_status.isin(["in", "out"])]
res = {"member_days_from_2023_09_25": int(len(v)), "kafif_known_share": round(float(len(known) / len(v)), 4),
       "agreement": round(float((known.official == (known.kafif_status == "in")).mean()), 4),
       "recall_of_official_compliant": round(float((known[known.official].kafif_status == "in").mean()), 4),
       "precision_kafif_compliant": round(float(known[known.kafif_status == "in"].official.mean()), 4),
       "official_in_kafif_out_top": known[known.official & (known.kafif_status == "out")].symbol.value_counts().head(10).to_dict(),
       "official_out_kafif_in_top": known[~known.official & (known.kafif_status == "in")].symbol.value_counts().head(10).to_dict()}
mon = monitor(prices[["date", "symbol", "close"]], shares, kafif, stq, ev)
mv_ = mon.merge(v[["date", "symbol", "official"]], on=["date", "symbol"])
res["monitor_breach_share_on_official_compliant_days"] = round(float(mv_[mv_.official].debt_breach.mean()), 4)
res["monitor_basis_share_on_official_compliant_days"] = mv_[mv_.official].basis.value_counts(normalize=True).round(4).to_dict()
res["monitor_breach_symbols_top"] = mv_[mv_.official & mv_.debt_breach].symbol.value_counts().head(12).to_dict()
# lead time: official compliant -> official removal; was the monitor already in breach before removal?
pathlib.Path(OUT).write_text(json.dumps(res, indent=1, ensure_ascii=False))
mon.to_csv(P / "debt_monitor_daily.csv.gz", index=False)
print(json.dumps(res, indent=1, ensure_ascii=False))
