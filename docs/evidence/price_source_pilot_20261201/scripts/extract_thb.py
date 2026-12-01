"""Extract equity (.E) rows from official BIST daily bulletins.

Usage: python extract_thb.py THBDIR OUT.csv.gz
Columns are taken by header name, so layout changes across years are safe.
"""
import csv, gzip, io, pathlib, sys, zipfile

THB, OUT = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
KEEP = {
    "TARIH": "date", "ISLEM  KODU": "code", "BULTEN ADI": "name",
    "PAZAR GRUBU": "market_group", "PAZAR": "market", "BIST 100 ENDEKS": "in_xu100",
    "BIST 30 ENDEKS": "in_xu030", "BIST KATILIM TUM ENDEKS": "in_xktum",
    "GECICI DURDURMA": "halted", "ONCEKI KAPANIS FIYATI": "prev_close",
    "ACILIS FIYATI": "open", "EN DUSUK FIYAT": "low", "EN YUKSEK FIYAT": "high",
    "KAPANIS FIYATI": "close", "A.O.F": "vwap", "TOPLAM ISLEM HACMI": "value_try",
    "TOPLAM ISLEM ADEDI": "volume_shares", "REFERANS FIYAT": "ref_price",
}
cols = list(KEEP.values())
n = 0
with gzip.open(OUT, "wt", newline="") as fo:
    w = csv.DictWriter(fo, fieldnames=cols + ["source_file"])
    w.writeheader()
    for z in sorted(THB.glob("*/thb*.zip")):
        with zipfile.ZipFile(z) as zf:
            name = [m for m in zf.namelist() if m.lower().endswith(".csv")][0]
            text = zf.read(name).decode("utf-8", errors="replace")
        lines = text.splitlines()
        hdr = [h.strip().lstrip("\ufeff") for h in lines[0].split(";")]
        for line in lines[2:]:  # line 1 = English header
            parts = line.split(";")
            if len(parts) < 10:
                continue
            row = dict(zip(hdr, parts))
            if not row.get("ISLEM  KODU", "").endswith(".E"):
                continue
            out = {v: row.get(k, "").strip() for k, v in KEEP.items()}
            out["code"] = out["code"][:-2]
            out["source_file"] = z.name
            w.writerow(out); n += 1
print("rows", n)
