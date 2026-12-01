"""Inputs of the debt monitor:
  statements_q.csv  quarterly statements (İş Yatırım): total assets, gross borrowings (2AA+2BA),
                    cash + financial investments (1AA+1AB+1BC); available_at = first KAP publication session
                    of the matching report (disclosures.csv) or period end + 75/100 days.
  debt_events.csv   KAP issuance documents ('İhraç Belgesi', 'Tertip İhraç Belgesi'): instrument =
                    sukuk if the text mentions kira sertifikası/sukuk, conventional_bond if borçlanma aracı,
                    tahvil, bono, GMTN, eurobond; else other. available_at = next day if filed after 18:00.
Usage: python build_monitor_inputs.py FIN_Q_DIR DISCLOSURES.csv UNIVERSE.csv ISSUANCE.json OUTDIR"""
import sys, json, glob, pathlib, re
import numpy as np, pandas as pd
FINQ, DISC, UNI, ISS, OUT = sys.argv[1:6]; OUT = pathlib.Path(OUT)
u = pd.read_csv(UNI, encoding="utf-8-sig"); u["code"] = u.iloc[:, 1].where(u.iloc[:, 1].notna(), u.iloc[:, 0])
code2sym = dict(zip(u.code, u.iloc[:, 0])); code2sym.update({c: c for c in u.iloc[:, 0]})
code2sym.update({"PEGYO": "PEHOL", "GRTRK": "GRTHO", "TEHOL": "PEHOL", "MNDTR": "TIRE", "LRSHO": "ITTFH", "BESLR": "KERVT",
                 "EFOR": "EFORC", "TRMET": "KOZAA", "TRALT": "KOZAL", "TRENJ": "IPEKE"})
rows = []
for f in sorted(glob.glob(f"{FINQ}/*.json")):
    code, start = pathlib.Path(f).stem.rsplit("_", 1)
    y, p = int(start[:4]), int(start[4:])
    periods = []
    for _ in range(4):
        periods.append((y, p)); y, p = (y, p + 3) if p < 12 else (y + 1, 3)
    items = json.load(open(f)).get("value") or []
    v = {it["itemCode"]: [it.get(f"value{i+1}") for i in range(4)] for it in items}
    g = lambda c, i: float(v[c][i]) if c in v and v[c][i] not in (None, "") else np.nan
    for i, (yy, pp) in enumerate(periods):
        ta = g("1BL", i)
        if not np.isfinite(ta) or ta <= 0: continue
        rows.append({"symbol": code2sym.get(code, code), "year": yy, "month": pp, "total_assets": ta,
                     "gross_borrowings": np.nansum([g("2AA", i), g("2BA", i)]),
                     "cash_and_investments": np.nansum([g("1AA", i), g("1AB", i), g("1BC", i)])})
q = pd.DataFrame(rows).drop_duplicates(["symbol", "year", "month"])
q["period_end"] = pd.to_datetime(q.year.astype(str) + "-" + q.month.map({3: "03-31", 6: "06-30", 9: "09-30", 12: "12-31"}))
d = pd.read_csv(DISC, parse_dates=["available_at"])
d = d[d.fiscal_shift_months == 0].assign(month=d.period.map({1: 3, 2: 6, 3: 9, 4: 12}))
q = q.merge(d[["symbol", "year", "month", "available_at", "source_url"]], on=["symbol", "year", "month"], how="left")
q["available_at"] = q.available_at.fillna(q.period_end + pd.to_timedelta(np.where(q.month == 12, 100, 75), unit="D"))
q["source_url"] = q.source_url.fillna("https://www.isyatirim.com.tr/tr-tr/analiz/hisse/Sayfalar/sirket-karti.aspx?hisse=" + q.symbol)
q[["symbol", "available_at", "period_end", "total_assets", "gross_borrowings", "cash_and_investments", "source_url"]].sort_values(
    ["symbol", "period_end"]).to_csv(OUT / "statements_q.csv", index=False, date_format="%Y-%m-%d")
print("statements_q:", len(q), "rows,", q.symbol.nunique(), "securities")
ev = []
for x in json.load(open(ISS)):
    text = f"{x.get('subject','')} {x.get('summary') or ''}".lower()
    inst = ("sukuk" if re.search(r"kira sertifika|sukuk|kira sertifikası", text) else
            "conventional_bond" if re.search(r"borçlanma|tahvil|bono|gmtn|eurobond|finansman bonosu|debt", text) else "other")
    pub = pd.to_datetime(x["publishDate"], format="%d.%m.%Y %H:%M:%S")
    for c in (x.get("stockCodes") or "").split(","):
        if c.strip() in code2sym:
            ev.append({"symbol": code2sym[c.strip()], "available_at": pub.normalize() + pd.Timedelta(days=int(pub.hour >= 18)),
                       "instrument": inst, "summary": (x.get("summary") or x.get("subject"))[:120],
                       "source_url": f"https://www.kap.org.tr/tr/Bildirim/{x['disclosureIndex']}"})
e = pd.DataFrame(ev).drop_duplicates(["symbol", "available_at", "instrument", "source_url"])
e.to_csv(OUT / "debt_events.csv", index=False, date_format="%Y-%m-%d")
print("debt_events:", e.instrument.value_counts().to_dict(), "securities", e.symbol.nunique())
print(e.groupby("instrument").symbol.agg(lambda s: sorted(set(s))[:12]).to_dict())
