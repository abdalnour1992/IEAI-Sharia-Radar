"""Extract the bulletin's corporate-action flag (OZSERMAYE HALI / CORPORATE ACTION) for every .E row.
Usage: python extract_ca_flag.py THBDIR OUT.csv"""
import sys, zipfile, io, csv, pathlib
THB, OUT = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
rows = []
for z in sorted(THB.rglob("*.zip")):
    with zipfile.ZipFile(z) as f:
        for n in f.namelist():
            txt = f.read(n).decode("utf-8", "replace").splitlines()
            hdr = [h.strip().lstrip("﻿") for h in txt[0].split(";")]
            i_d, i_c, i_ca, i_h = hdr.index("TARIH"), hdr.index("ISLEM  KODU"), hdr.index("OZSERMAYE HALI"), hdr.index("GECICI DURDURMA")
            for line in txt[2:]:
                p = line.split(";")
                if len(p) <= i_ca or not p[i_c].endswith(".E"): continue
                if p[i_ca].strip() not in ("", "0"):
                    rows.append((p[i_d], p[i_c][:-2], p[i_ca].strip(), p[i_h].strip(), z.name))
with OUT.open("w", newline="") as f:
    w = csv.writer(f); w.writerow(["date", "code", "corporate_action_flag", "halted", "source_file"]); w.writerows(rows)
print(len(rows))
