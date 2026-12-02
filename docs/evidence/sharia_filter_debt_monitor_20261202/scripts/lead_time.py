"""Lead time of the debt monitor before official removals from BIST Katılım Tüm (from 25.09.2023).
A removal = a session (any priced stock) where the official flag turns 0 after being 1 on its previous session.
Warned = the monitor showed debt_breach in the 6 months before (any day, including before 25.09.2023).
Usage: lead_time.py PANELDIR THB.csv.gz SEGMENTS.csv OUT_PREFIX"""
import sys, json, pathlib
import pandas as pd
P, THB, SEG, OUT = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
mon = pd.read_csv(P / "debt_monitor_daily.csv.gz", usecols=["date", "symbol", "debt_breach", "debt_reason"], parse_dates=["date"])
sessions = pd.DatetimeIndex(sorted(mon.date.unique()))
seg = pd.read_csv(SEG, encoding="utf-8-sig", parse_dates=["from (inclusive)", "to (inclusive)"]); seg.columns = ["symbol", "index", "ticker", "from", "to"]
mem = pd.concat([pd.DataFrame({"date": sessions[(sessions >= r["from"]) & (sessions <= r["to"])], "symbol": r.symbol}) for _, r in seg.iterrows()]).drop_duplicates()
b = pd.read_csv(THB, usecols=["date", "code", "in_xktum"], parse_dates=["date"])
dc = pd.read_csv(P / "daily_checks.csv.gz", usecols=["symbol", "date", "code"], parse_dates=["date"])
off = dc.merge(b, on=["date", "code"]); off = off[off.date >= "2023-09-25"]
off["official"] = off.in_xktum.astype(str).isin(["1", "1.0", "True"])
v = off.sort_values(["symbol", "date"]).merge(mon, on=["date", "symbol"], how="left")
v["debt_breach"] = v.debt_breach.fillna(False).astype(bool)
rows = []
for sym, g in v.groupby("symbol"):
    g = g.reset_index(drop=True)
    for i in range(1, len(g)):
        if g.official[i - 1] and not g.official[i]:
            d = g.date[i]
            ms = mon[(mon.symbol == sym)]
            w = ms[(ms.date < d) & (ms.date >= d - pd.DateOffset(months=6)) & ms.debt_breach.fillna(False).astype(bool)]
            rows.append({"symbol": sym, "removal_date": d.date(), "warned": len(w) > 0,
                         "first_warning": w.date.min().date() if len(w) else None,
                         "lead_days": (d - w.date.min()).days if len(w) else None,
                         "reason_at_first_warning": w.debt_reason.iloc[0] if len(w) else ""})
r = pd.DataFrame(rows)
res = {"official_removals": len(r), "warned_before_removal": int(r.warned.sum()),
       "share_warned": round(float(r.warned.mean()), 3), "median_lead_days": float(r.lead_days.median())}
r.to_csv(OUT + ".csv", index=False); pathlib.Path(OUT + ".json").write_text(json.dumps(res))
print(res)
