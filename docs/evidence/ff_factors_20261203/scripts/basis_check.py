"""Compare İş Yatırım December values with the values as published on KAP (total assets, parent equity).
Usage: python basis_check.py kap_annual.jsonl ISYDIR[,ISYDIR...] OUT.csv"""
import sys, json, pathlib, pandas as pd, numpy as np
dirs = [pathlib.Path(d) for d in sys.argv[2].split(",")]
def isy(code, year):
    for d in dirs:
        p = d / f"{code}_{year}03.json"
        if p.exists():
            v = {x["itemCode"]: x.get("value4") for x in (json.loads(p.read_text()).get("value") or [])}
            try: return float(v.get("1BL")), float(v.get("2O"))
            except (TypeError, ValueError): return None
    return None
rows = []
for l in open(sys.argv[1]):
    r = json.loads(l); it = r.get("items") or {}
    if "total_assets" not in it: continue
    for label, year, ta, be in [("current", r["year"], it.get("total_assets"), it.get("equity_parent")),
                                ("prior", r["year"] - 1, it.get("total_assets_prior"), it.get("equity_parent_prior"))]:
        v = isy(r["sec"], year)
        if v and ta and v[0]:
            rows.append({"sec": r["sec"], "report_year": r["year"], "column": label, "fiscal_year": year,
                         "ta_ratio_kap_to_isy": ta / v[0], "be_ratio_kap_to_isy": (be / v[1]) if be and v[1] else np.nan,
                         "be_sign_differs": bool(be and v[1] and np.sign(be) != np.sign(v[1]))})
d = pd.DataFrame(rows); d.to_csv(sys.argv[3], index=False)
def s(x): return pd.Series({"firms": len(x), "ta_median": x.ta_ratio_kap_to_isy.median(),
    "ta_within_1pct_of_median": ((x.ta_ratio_kap_to_isy / x.ta_ratio_kap_to_isy.median() - 1).abs() <= .01).mean(),
    "be_within_1pct_of_ta_median": ((x.be_ratio_kap_to_isy / x.ta_ratio_kap_to_isy.median() - 1).abs() <= .01).mean(),
    "be_sign_differs": int(x.be_sign_differs.sum())})
print(d.groupby(["report_year", "column", "fiscal_year"]).apply(s).round(3).to_string())
