"""Extract the exchange's per-session surveillance/market measures for every .E row.
gross_settlement = BRUT TAKAS == 1; single_price = ISLEM YONTEMI == TF; watchlist = PAZAR == W.
Usage: python extract_market_measures.py THBDIR OUT.csv.gz"""
import sys, zipfile, csv, gzip, pathlib
THB, OUT = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
n = 0
with gzip.open(OUT, "wt", newline="") as fo:
    w = csv.writer(fo); w.writerow(["date", "code", "gross_settlement", "single_price", "watchlist", "trading_method", "market"])
    for z in sorted(THB.rglob("*.zip")):
        with zipfile.ZipFile(z) as f:
            for name in f.namelist():
                txt = f.read(name).decode("utf-8", "replace").splitlines()
                h = [x.strip().lstrip("﻿") for x in txt[0].split(";")]
                i = {k: h.index(k) for k in ("TARIH", "ISLEM  KODU", "BRUT TAKAS", "ISLEM YONTEMI", "PAZAR")}
                for line in txt[2:]:
                    p = line.split(";")
                    if len(p) <= max(i.values()) or not p[i["ISLEM  KODU"]].endswith(".E"):
                        continue
                    m, tm = p[i["PAZAR"]].strip(), p[i["ISLEM YONTEMI"]].strip()
                    w.writerow([p[i["TARIH"]], p[i["ISLEM  KODU"]][:-2], int(p[i["BRUT TAKAS"]].strip() == "1"),
                                int(tm == "TF"), int(m == "W"), tm, m]); n += 1
print(n)
