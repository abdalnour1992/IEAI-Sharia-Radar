"""Download KAFİF form PDFs (api/BildirimPdf/{index}) for a list of disclosures. Resumable, SHA-256 manifest,
two workers each pausing 1 s between requests.
Usage: python fetch_kafif.py LIST.json OUTDIR"""
import sys, json, time, hashlib, csv, datetime as dt, pathlib, urllib.request, threading
from concurrent.futures import ThreadPoolExecutor
items = json.load(open(sys.argv[1])); OUT = pathlib.Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
lock = threading.Lock()
man = (OUT / "manifest.csv").open("a", newline=""); w = csv.writer(man)
if man.tell() == 0: w.writerow(["disclosure_index", "stock_codes", "published", "status", "bytes", "sha256", "fetched_utc"])
def job(x):
    idx = x["disclosureIndex"]; p = OUT / f"{idx}.pdf"
    if p.exists(): return
    status, data = "", b""
    for k in range(3):
        try:
            with urllib.request.urlopen(f"https://www.kap.org.tr/tr/api/BildirimPdf/{idx}", timeout=120) as r:
                status, data = r.status, r.read(); break
        except Exception as ex:
            status = f"ERR:{type(ex).__name__}"; time.sleep(5 * (k + 1))
    if status == 200 and data[:4] == b"%PDF": p.write_bytes(data)
    with lock:
        w.writerow([idx, x.get("stockCodes"), x.get("publishDate"), status, len(data),
                    hashlib.sha256(data).hexdigest() if data else "", dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")]); man.flush()
    time.sleep(1)
with ThreadPoolExecutor(int(sys.argv[3]) if len(sys.argv) > 3 else 2) as ex:
    list(ex.map(job, items))
print("done", len(items))
