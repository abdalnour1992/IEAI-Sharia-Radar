"""Map the study universe to KAP sectors and derive the analysis-sector groups used by the IEACS
fairness audit and within-sector normalisation.
analysis_sector: sub-sector inside İMALAT and MALİ KURULUŞLAR (too broad as single groups), main sector
elsewhere; any group with fewer than 5 study securities is merged into DİĞER.
Usage: python build_sectors.py KAP_SECTORS.csv UNIVERSE.csv OUT.csv"""
import sys
import pandas as pd
s = pd.read_csv(sys.argv[1])
u = pd.read_csv(sys.argv[2], encoding="utf-8-sig")
u.columns = ["id", "cur", "ren", "name", "dk", "dx", "db", "grp", "first", "last", "pfrom", "pto", "trading"]
u["code"] = u.cur.where(u.cur.notna(), u.id)
m = u[["id", "code", "name"]].merge(s, on="code", how="left")
# OZBAL (merged into ERCB in 2022) is absent from today's KAP list: steel pipes -> basic metals
manual = {"OZBAL": ("İMALAT", "ANA METAL SANAYİ")}
for k, (a, b) in manual.items():
    m.loc[m.id == k, ["main_sector", "sub_sector"]] = [a, b]
m["classification_source"] = ["manual: steel pipe producer (Özbal Çelik Boru)" if i in manual else
                              "KAP sector list, snapshot 2026-12-01 (https://www.kap.org.tr/tr/api/company/sectors/excel)" for i in m.id]
split = {"İMALAT", "MALİ KURULUŞLAR"}
m["analysis_sector"] = [f"{a}: {b}" if a in split and isinstance(b, str) else a for a, b in zip(m.main_sector, m.sub_sector)]
small = m.analysis_sector.value_counts()
small = set(small[small < 5].index)
m.loc[m.analysis_sector.isin(small), "analysis_sector"] = "DİĞER"
m.rename(columns={"id": "symbol"})[["symbol", "code", "name", "main_sector", "sub_sector", "analysis_sector",
                                    "classification_source"]].to_csv(sys.argv[3], index=False)
print(m.analysis_sector.value_counts().to_string())
