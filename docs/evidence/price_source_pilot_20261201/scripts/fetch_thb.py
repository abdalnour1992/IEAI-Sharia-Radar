"""Download Borsa İstanbul official daily equity bulletins (thbYYYYMMDD1.zip).

Usage: python fetch_thb.py OUTDIR START END
Each weekday is requested once; HTTP status, size and SHA-256 are logged to
OUTDIR/thb_log.csv so non-trading days (404) are documented, not guessed.
Resumable: existing files are skipped.
"""
import csv, datetime as dt, hashlib, pathlib, sys, time, urllib.request, urllib.error

OUT = pathlib.Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
start = dt.date.fromisoformat(sys.argv[2]); end = dt.date.fromisoformat(sys.argv[3])
UA = {"User-Agent": "Mozilla/5.0 (academic research; IEAI-Sharia-Radar)"}
log_path = OUT / "thb_log.csv"
done = set()
if log_path.exists():
    with log_path.open() as f:
        done = {r["date"] for r in csv.DictReader(f) if r["status"] in ("200", "404")}
new = not log_path.exists()
with log_path.open("a", newline="") as lf:
    w = csv.writer(lf)
    if new:
        w.writerow(["date", "status", "bytes", "sha256", "url", "fetched_utc"])
    d = start
    while d <= end:
        if d.weekday() < 5 and d.isoformat() not in done:
            url = f"https://www.borsaistanbul.com/data/thb/{d:%Y}/{d:%m}/thb{d:%Y%m%d}1.zip"
            status, data = None, b""
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                        status, data = r.status, r.read()
                    break
                except urllib.error.HTTPError as e:
                    status = e.code
                    if e.code == 404:
                        break
                except Exception as e:
                    status = f"ERR:{type(e).__name__}"
                time.sleep(2 * (attempt + 1))
            sha = ""
            if status == 200:
                p = OUT / f"{d:%Y}" / f"thb{d:%Y%m%d}1.zip"
                p.parent.mkdir(exist_ok=True)
                p.write_bytes(data)
                sha = hashlib.sha256(data).hexdigest()
            w.writerow([d.isoformat(), status, len(data), sha, url,
                        dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")])
            lf.flush()
            time.sleep(0.25)
        d += dt.timedelta(days=1)
print("done")
