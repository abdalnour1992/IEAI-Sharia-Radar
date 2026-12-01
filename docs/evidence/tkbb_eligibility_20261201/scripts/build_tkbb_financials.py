"""Build financials.csv (engine schema) from İş Yatırım semiannual/annual statements, approximating the
TKBB Standard No.1 §3.1 inputs from public statements:
  interest_bearing_debt   = short + long financial borrowings (2AA + 2BA)          [upper bound: incl. leases,
                                                                                    participation finance]
  interest_bearing_assets = cash & equivalents + short + long financial investments (1AA + 1AB + 1BC) [upper bound]
  noncompliant_revenue    = finance income outside main operations (3HB)            [upper bound: incl. FX gains]
  total_revenue           = revenue (3C) + finance income (3HB)                     (total income)
available_at = first KAP publication session of the matching report (disclosures.csv); if absent,
period end + 75 days (half-year) / + 100 days (annual), never earlier.
activity_pass from the activity screen (prohibited activities, Standard §1.1).
Usage: python build_tkbb_financials.py FINDIR DISCLOSURES.csv SECTORS.csv UNIVERSE.csv OUT.csv"""
import sys, json, glob, pathlib
import numpy as np, pandas as pd
FIN, DISC, SEC, UNI, OUT = sys.argv[1:6]
u = pd.read_csv(UNI, encoding="utf-8-sig"); u["code"] = u.iloc[:, 1].where(u.iloc[:, 1].notna(), u.iloc[:, 0])
code2sym = dict(zip(u.code, u.iloc[:, 0]))
rows = []
for f in sorted(glob.glob(f"{FIN}/*.json")):
    name = pathlib.Path(f).stem; code, start = name.rsplit("_", 1)
    y0, p0 = int(start[:4]), int(start[4:])
    periods = []
    y, p = y0, p0
    for _ in range(4):
        periods.append((y, p)); y, p = (y, 12) if p == 6 else (y + 1, 6)
    items = json.load(open(f)).get("value") or []
    if not items: continue
    v = {it["itemCode"]: [it.get(f"value{i+1}") for i in range(4)] for it in items}
    def g(c, i):
        x = v.get(c, [None] * 4)[i]
        return float(x) if x not in (None, "") else np.nan
    for i, (y, p) in enumerate(periods):
        ta = g("1BL", i)
        if not np.isfinite(ta) or ta <= 0: continue
        rows.append({"symbol": code2sym.get(code, code), "year": y, "month": p, "total_assets": ta,
                     "interest_bearing_debt": np.nansum([g("2AA", i), g("2BA", i)]),
                     "interest_bearing_assets": np.nansum([g("1AA", i), g("1AB", i), g("1BC", i)]),
                     "revenue": g("3C", i), "finance_income": g("3HB", i)})
fin = pd.DataFrame(rows).drop_duplicates(["symbol", "year", "month"])
fin["period_end"] = pd.to_datetime(fin.year.astype(str) + "-" + fin.month.map({6: "06-30", 12: "12-31"}))
fin["noncompliant_revenue"] = fin.finance_income.clip(lower=0).fillna(0)
fin["total_revenue"] = fin.revenue.clip(lower=0).fillna(0) + fin.noncompliant_revenue
d = pd.read_csv(DISC, parse_dates=["period_end", "available_at"])
d = d[d.fiscal_shift_months == 0].assign(month=d.period.map({2: 6, 4: 12}))
fin = fin.merge(d[["symbol", "year", "month", "available_at", "source_url"]], on=["symbol", "year", "month"], how="left")
fallback = fin.period_end + pd.to_timedelta(np.where(fin.month == 6, 75, 100), unit="D")
fin["availability_source"] = np.where(fin.available_at.notna(), "kap_publication", "statutory_deadline_fallback")
fin["available_at"] = fin.available_at.fillna(fallback)
fin["source_url"] = fin.source_url.fillna("https://www.isyatirim.com.tr/tr-tr/analiz/hisse/Sayfalar/sirket-karti.aspx?hisse=" + fin.symbol)
# activity screen (Standard §1.1): interest-based finance, alcohol, tobacco ...
sec = pd.read_csv(SEC).set_index("symbol")
prohibited_sub = {"BANKALAR", "SİGORTA ŞİRKETLERİ", "FİNANSAL KİRALAMA VE FAKTORİNG ŞİRKETLERİ", "ARACI KURUMLAR", "FİNANSMAN ŞİRKETLERİ"}
participation_finance = {"ALBRK", "KTLEV"}   # participation bank; interest-free savings finance (Katılım Evim)
alcohol_tobacco = {"AEFES", "TBORG"}          # beer producers (Standard §1.1: alcoholic drinks)
def activity(sym):
    if sym in participation_finance: return True, "participation_bank"
    if sym in alcohol_tobacco: return False, "alcohol"
    if sec.sub_sector.get(sym) in prohibited_sub: return False, "interest_based_finance:" + sec.sub_sector.get(sym)
    return True, "permissible_sector"
act = {s: activity(s) for s in set(fin.symbol) | set(sec.index)}
fin["activity_pass"] = fin.symbol.map(lambda s: act[s][0]); fin["activity_reason"] = fin.symbol.map(lambda s: act[s][1])
fin["other_criteria_pass"] = True
cols = ["symbol", "available_at", "period_end", "total_assets", "interest_bearing_debt", "interest_bearing_assets",
        "total_revenue", "noncompliant_revenue", "activity_pass", "other_criteria_pass", "source_url",
        "availability_source", "activity_reason"]
fin[cols].sort_values(["symbol", "period_end"]).to_csv(OUT, index=False)
print(len(fin), "statements,", fin.symbol.nunique(), "securities;", fin.availability_source.value_counts().to_dict())
print("activity fails:", sorted({s for s, (ok, _) in act.items() if not ok and s in set(u.iloc[:, 0])}))
