"""Fetch semiannual and annual financial statements (İş Yatırım MaliTablo) for the study universe.
Four periods per request; industrial format XI_29, falling back to the bank format UFRS.
Saves each response verbatim with a SHA-256 manifest. Resumable.
Usage: python fetch_isy_fin.py UNIVERSE.csv OUTDIR [WORKERS]"""
import sys, csv, json, time, hashlib, datetime as dt, pathlib, urllib.request, threading
from concurrent.futures import ThreadPoolExecutor
UNI, OUT = sys.argv[1], pathlib.Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
W = int(sys.argv[3]) if len(sys.argv) > 3 else 4
rows = list(csv.reader(open(UNI, encoding="utf-8-sig")))[1:]
codes = sorted({(r[1] or r[0]) for r in rows})
periods = [(y, p) for y in range(2019, 2027) for p in (6, 12) if (y, p) <= (2026, 6)]
chunks = [periods[i:i + 4] for i in range(0, len(periods), 4)]
lock = threading.Lock()
man = (OUT / "manifest.csv").open("a", newline=""); w = csv.writer(man)
if man.tell() == 0: w.writerow(["file", "url", "status", "items", "bytes", "sha256", "fetched_utc"])
BASE = "https://www.isyatirim.com.tr/_layouts/15/IsYatirim.Website/Common/Data.aspx/MaliTablo?companyCode={c}&exchange=TRY&financialGroup={g}"
def job(code, chunk):
    p = OUT / f"{code}_{chunk[0][0]}{chunk[0][1]:02d}.json"
    if p.exists(): return
    for group in ("XI_29", "UFRS"):
        url = BASE.format(c=code, g=group) + "".join(f"&year{i+1}={y}&period{i+1}={m}" for i, (y, m) in enumerate(chunk))
        status, data = "", b""
        for k in range(3):
            try:
                with urllib.request.urlopen(url, timeout=120) as r:
                    status, data = r.status, r.read(); break
            except Exception as ex:
                status = f"ERR:{type(ex).__name__}"; time.sleep(3 * (k + 1))
        items = len(json.loads(data).get("value") or []) if status == 200 else 0
        if items: break
    if status == 200: p.write_bytes(data)
    with lock:
        w.writerow([p.name, url, status, items, len(data), hashlib.sha256(data).hexdigest() if data else "",
                    dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")]); man.flush()
with ThreadPoolExecutor(W) as ex:
    list(ex.map(lambda a: job(*a), [(c, ch) for c in codes for ch in chunks]))
print("done", len(codes), "codes x", len(chunks), "chunks")
