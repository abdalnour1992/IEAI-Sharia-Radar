"""Fetch İş Yatırım daily stock records (HisseTekil), one request per security
covering its price window, a few requests in parallel.

Usage: python fetch_isy.py UNIVERSE.csv OUTDIR LAST_DATE [WORKERS]
Saves each response verbatim with a SHA-256 manifest (OUTDIR/manifest.csv).
Resumable: existing files are skipped.
"""
import csv, datetime as dt, hashlib, pathlib, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

uni, OUT, last = sys.argv[1], pathlib.Path(sys.argv[2]), dt.date.fromisoformat(sys.argv[3])
workers = int(sys.argv[4]) if len(sys.argv) > 4 else 6
OUT.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (academic research; IEAI-Sharia-Radar)"}
jobs = []
with open(uni, encoding="utf-8-sig") as f:
    for r in csv.reader(f):
        if r[0].startswith("security_id"): continue
        code = r[1] or r[0]
        a = dt.date.fromisoformat(r[10]); b = min(dt.date.fromisoformat(r[11]), last)
        jobs.append((code, a, b))
lock = threading.Lock()
man = (OUT / "manifest.csv").open("a", newline="")
w = csv.writer(man)
if man.tell() == 0: w.writerow(["file", "url", "status", "bytes", "sha256", "fetched_utc"])

def one(job):
    code, a, b = job
    p = OUT / f"{code}.json"
    if p.exists(): return
    url = ("https://www.isyatirim.com.tr/_layouts/15/Isyatirim.Website/Common/Data.aspx/HisseTekil"
           f"?hisse={code}&startdate={a:%d-%m-%Y}&enddate={b:%d-%m-%Y}")
    status, data = "", b""
    for k in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r:
                status, data = r.status, r.read()
            break
        except Exception as e:
            status = f"ERR:{type(e).__name__}"; time.sleep(5 * (k + 1))
    if status == 200: p.write_bytes(data)
    with lock:
        w.writerow([p.name, url, status, len(data), hashlib.sha256(data).hexdigest() if data else "",
                    dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")]); man.flush()

with ThreadPoolExecutor(workers) as ex:
    list(ex.map(one, jobs))
print("done", len(jobs))
