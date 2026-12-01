"""Package derived (non-raw) evidence of the price panel build for the public repo.

Usage: python package_evidence.py PANELDIR REPLDIR ISYDIR THBLOG OUTDIR
No prices, no vendor rows: only per-security checks, flagged events, corporate-action
factors, replication statistics, download logs and SHA-256 hashes of the private outputs.
"""
import hashlib, json, shutil, sys, pathlib
import pandas as pd

PANEL, REPL, ISY, THBLOG, OUT = map(pathlib.Path, sys.argv[1:6]); OUT.mkdir(parents=True, exist_ok=True)
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()

d = pd.read_csv(PANEL / "daily_checks.csv.gz")
c = pd.read_csv(PANEL / "security_checks.csv")
c.to_csv(OUT / "security_checks.csv", index=False)
pd.read_csv(PANEL / "no_trade_days.csv").to_csv(OUT / "no_trade_days.csv", index=False)
ev = d[d.event | d.breach | d.isy_factor_rejected | d.manual_factor]
ev[["symbol", "date", "code", "market", "raw_ret", "isy_f_original", "f", "adj_ret", "breach", "event",
    "adj_range_ok", "unexplained_breach", "isy_factor_rejected", "manual_factor"]].round(6).to_csv(
    OUT / "corporate_action_factors.csv", index=False)
d[d.isy_mismatch][["symbol", "date", "code", "close"]].to_csv(OUT / "isy_raw_price_mismatches.csv", index=False)
for f in REPL.glob("*"):
    if f.suffix in {".json", ".csv"}: shutil.copy(f, OUT / f.name)
m = pd.read_csv(ISY / "manifest.csv"); m = m[m.status.astype(str) == "200"].drop_duplicates("file", keep="last")
m.to_csv(OUT / "isy_download_manifest.csv", index=False)
shutil.copy(THBLOG, OUT / "bulletin_download_log.csv")
hashes = {p.name: sha(p) for p in sorted(PANEL.glob("*")) if p.is_file()}
(OUT / "private_outputs_sha256.json").write_text(json.dumps(hashes, indent=1))
print(json.dumps({"files": sorted(x.name for x in OUT.iterdir())}, indent=1))
