"""Build disclosures.csv (first publication of each periodic financial report) for the study universe.
Input: KAP FR metadata JSON files (fetch_kap_fr.py). Keeps subject 'Finansal Rapor'; a report later amended keeps its FIRST publication date (03.12.2026: original filings that were amended were dropped before)
(modifyStatus null), the earliest per (security, year, period). period_end = calendar quarter end.
published_at keeps the time of day: a report filed after the close is usable from the next session.
Usage: python parse_kap_fr.py FRDIR UNIVERSE.csv OUT.csv"""
import sys, json, glob, pathlib
import pandas as pd
FR, UNI, OUT = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
rows = []
for f in sorted(glob.glob(str(FR / "fr_*.json"))):
    for d in json.load(open(f)):
        if d.get("subject") != "Finansal Rapor" or not d.get("period") or not d.get("stockCodes"):
            continue
        for code in [c.strip() for c in d["stockCodes"].split(",") if c.strip()]:
            rows.append({"code": code, "year": int(d["year"]), "period": int(d["period"]), "rule_type": d["ruleType"],
                         "published_at": pd.to_datetime(d["publishDate"], format="%d.%m.%Y %H:%M:%S"),
                         "is_late": bool(d.get("isLate")), "disclosure_index": int(d["disclosureIndex"]),
                         "company": d.get("kapTitle")})
r = pd.DataFrame(rows)
u = pd.read_csv(UNI, encoding="utf-8-sig")
u.columns = ["id", "cur", "ren", "name", "dk", "dx", "db", "grp", "first", "last", "pfrom", "pto", "trading"]
code_map = {}
for _, x in u.iterrows():
    code_map[x.id] = x.id
    if isinstance(x.cur, str): code_map[x.cur] = x.id
# codes used before the study-start ticker (bulletin chains)
code_map.update({"PEGYO": "PEHOL", "GRTRK": "GRTHO", "TEHOL": "PEHOL", "MNDTR": "TIRE", "LRSHO": "ITTFH", "BESLR": "KERVT",
                 "EFOR": "EFORC", "TRMET": "KOZAA", "TRALT": "KOZAL", "TRENJ": "IPEKE"})
r["symbol"] = r.code.map(code_map)
r = r.dropna(subset=["symbol"])
r = r.sort_values("published_at").drop_duplicates(["symbol", "year", "period"], keep="first")
ends = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
r["period_end"] = pd.to_datetime(r.year.astype(str) + "-" + r.period.map(ends))
# Non-calendar fiscal years (e.g. football clubs, June-May): KAP labels periods by fiscal quarter.
# Infer a month shift only when it is unambiguous: the calendar mapping gives a median lag > 120 days,
# and the smallest shift that keeps every lag >= 0 and puts the most reports within 5-100 days is used.
shifts = {}
for sym, x in r.groupby("symbol"):
    lag0 = (x.published_at.dt.normalize() - x.period_end).dt.days
    if lag0.median() <= 120:
        continue
    best = None
    for k in range(1, 12):
        lag = (x.published_at.dt.normalize() - (x.period_end + pd.offsets.MonthEnd(k))).dt.days
        if (lag >= 0).all():
            cand = (int(lag.between(5, 100).sum()), -k)
            best = max(best, (cand, k)) if best else (cand, k)
    if best and best[0][0] >= 0.8 * len(x):
        shifts[sym] = best[1]
r["fiscal_shift_months"] = r.symbol.map(shifts).fillna(0).astype(int)
for k in set(shifts.values()):
    m = r.fiscal_shift_months == k
    r.loc[m, "period_end"] = r.loc[m, "period_end"] + pd.offsets.MonthEnd(k)
print("fiscal shifts inferred:", shifts)
r["lag_days"] = (r.published_at.dt.normalize() - r.period_end).dt.days
# usable from the publication day if filed before the 18:00 close, otherwise from the next day
r["available_at"] = r.published_at.dt.normalize() + pd.to_timedelta((r.published_at.dt.hour >= 18).astype(int), unit="D")
r["source_url"] = "https://www.kap.org.tr/tr/Bildirim/" + r.disclosure_index.astype(str)
r = r[["symbol", "code", "year", "period", "rule_type", "period_end", "published_at", "available_at", "lag_days", "is_late", "fiscal_shift_months",
       "disclosure_index", "source_url"]].sort_values(["symbol", "period_end"])
r.to_csv(OUT, index=False)
print(len(r), "reports for", r.symbol.nunique(), "securities")
print(r.lag_days.describe().round(1).to_dict()); print("late flagged", int(r.is_late.sum()))
print("anomalies (lag<0 or >200):", int(((r.lag_days < 0) | (r.lag_days > 200)).sum()))
