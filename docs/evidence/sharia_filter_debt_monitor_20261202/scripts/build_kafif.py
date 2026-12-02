"""kafif.csv for the debt monitor from parsed KAFİF PDFs + KAP listing metadata.
period_end from the listing (year, period: 2 -> 30.06, 4 -> 31.12; other quarters likewise), shifted for
non-calendar fiscal years inferred in disclosures.csv; available_at = next day if filed after 18:00.
One row per (symbol, period_end): the earliest original filing.
Usage: python build_kafif.py PDFDIR LIST.json DISCLOSURES.csv UNIVERSE.csv OUT.csv"""
import sys, json, glob, pathlib
import pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from parse_kafif import parse
PDF, LST, DISC, UNI, OUT = sys.argv[1:6]
meta = {x["disclosureIndex"]: x for x in json.load(open(LST))}
u = pd.read_csv(UNI, encoding="utf-8-sig"); u["code"] = u.iloc[:, 1].where(u.iloc[:, 1].notna(), u.iloc[:, 0])
code2sym = dict(zip(u.code, u.iloc[:, 0])); code2sym.update({c: c for c in u.iloc[:, 0]})
code2sym.update({"PEGYO": "PEHOL", "GRTRK": "GRTHO", "TEHOL": "PEHOL", "MNDTR": "TIRE", "LRSHO": "ITTFH", "BESLR": "KERVT",
                 "EFOR": "EFORC", "TRMET": "KOZAA", "TRALT": "KOZAL", "TRENJ": "IPEKE"})
shift = pd.read_csv(DISC).groupby("symbol").fiscal_shift_months.max().to_dict()
rows = []
for f in sorted(glob.glob(f"{PDF}/*.pdf")):
    try:
        r = parse(f)
    except Exception as ex:
        rows.append({"disclosure_index": int(pathlib.Path(f).stem), "parse_error": type(ex).__name__}); continue
    m = meta.get(r["disclosure_index"], {})
    syms = [code2sym[c.strip()] for c in (m.get("stockCodes") or "").split(",") if c.strip() in code2sym]
    for s in sorted(set(syms)):
        rows.append({**r, "symbol": s, "list_year": m.get("year"), "list_period": m.get("period"), "publishDate": m.get("publishDate")})
k = pd.DataFrame(rows)
errors = int(k.get("parse_error", pd.Series(dtype=object)).notna().sum()) if "parse_error" in k else 0
k = k.dropna(subset=["symbol"])
ends = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
k["period_end"] = pd.to_datetime(k.list_year.astype(int).astype(str) + "-" + k.list_period.astype(int).map(ends))
for s, m in shift.items():
    if m:
        sel = k.symbol == s
        k.loc[sel, "period_end"] = k.loc[sel, "period_end"] + pd.offsets.MonthEnd(int(m))
pub = pd.to_datetime(k.publishDate, format="%d.%m.%Y %H:%M:%S")
k["available_at"] = pub.dt.normalize() + pd.to_timedelta((pub.dt.hour >= 18).astype(int), unit="D")
k["source_url"] = "https://www.kap.org.tr/tr/Bildirim/" + k.disclosure_index.astype(int).astype(str)
k = k.sort_values("available_at").drop_duplicates(["symbol", "period_end"], keep="first")
# 2024+ form: amounts = printed ratio x total assets
for amt, pct in [("noncompliant_debts", "noncompliant_debts_pct_of_ta"), ("noncompliant_assets", "noncompliant_assets_pct_of_ta")]:
    fill = k[amt].isna() & k[pct].notna() & k.total_assets.notna()
    k.loc[fill, amt] = k.loc[fill, pct] / 100 * k.loc[fill, "total_assets"]
# every form declares its reporting unit ("TL", "1.000 TL", "1.000.000 TL"): amounts are scaled to TL
UNIT = {"TL": 1.0, "1.000 TL": 1e3, "1.000.000 TL": 1e6}
k["unit_factor"] = k.currency.map(UNIT).fillna(1.0)
for c in ["total_assets", "noncompliant_debts", "noncompliant_assets", "gross_borrowings_h_total",
          "participation_bank_loans", "lease_liabilities", "sukuk_issued"]:
    k[c] = k[c] * k.unit_factor
k["form_version"] = k.noncompliant_debts_pct_of_ta.notna().map({True: "2024_ratios", False: "2022_amounts"})
cols = ["symbol", "available_at", "period_end", "total_assets", "noncompliant_debts", "noncompliant_assets",
        "noncompliant_income_pct", "source_url", "consolidation", "currency", "noncompliant_activity_in_articles",
        "noncompliant_privilege", "gross_borrowings_h_total", "participation_bank_loans", "lease_liabilities",
        "sukuk_issued", "supports_section_1_5_actions", "direct_noncompliant_activity", "form_version", "disclosure_index", "unit_factor"]
k[cols].sort_values(["symbol", "period_end"]).to_csv(OUT, index=False, date_format="%Y-%m-%d")
print(len(k), "forms for", k.symbol.nunique(), "securities; parse errors", errors)
print("field coverage:", k[["total_assets", "noncompliant_debts", "noncompliant_assets", "noncompliant_income_pct"]].notna().mean().round(3).to_dict())
