"""Parse KAP's sector export (api/company/sectors/excel) into main/sub sector per stock code.
Blocks appear as: header row, 'Sıra/Kod/Şirket Unvanı', company rows. A block whose companies are a
subset of the current main block is its sub-sector; otherwise it starts a new main sector.
Usage: python parse_kap_sectors.py SECTORS.xlsx OUT.csv"""
import sys, warnings
import pandas as pd
warnings.filterwarnings("ignore")
x = pd.read_excel(sys.argv[1], header=None, dtype=str)
blocks, cur = [], None
for _, r in x.iterrows():
    a, b = r[0], r[1]
    if isinstance(a, str) and a.strip() and (not isinstance(b, str) or not b.strip()) and a.strip() not in ("Kayıt Bulunamadı",):
        cur = {"name": a.strip(), "codes": []}; blocks.append(cur)
    elif cur is not None and isinstance(b, str) and b.strip() and b.strip() != "Kod":
        cur["codes"] += [c.strip() for c in b.split(",") if c.strip()]
rows, main = [], None
for bl in blocks:
    s = set(bl["codes"])
    if not s:
        continue
    if main is not None and s <= main["set"]:
        for c in s: rows.append((c, main["name"], bl["name"]))
    else:
        main = {"name": bl["name"], "set": s}
out = pd.DataFrame(rows, columns=["code", "main_sector", "sub_sector"]).drop_duplicates()
mains = {}
for bl in blocks:
    pass
# companies listed only under a main block (no sub block): keep main with empty sub
allmain = []
main = None
for bl in blocks:
    s = set(bl["codes"])
    if not s: continue
    if main is not None and s <= main["set"]: continue
    main = {"name": bl["name"], "set": s}; allmain += [(c, bl["name"]) for c in s]
m = pd.DataFrame(allmain, columns=["code", "main_sector"]).drop_duplicates("code")
sub = out.groupby("code").sub_sector.first()
m["sub_sector"] = m.code.map(sub)
m.to_csv(sys.argv[2], index=False)
print(len(m), m.main_sector.nunique()); print(m.main_sector.value_counts().to_string())
