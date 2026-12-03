"""Fetch the KAP annual financial-report pages listed in TARGETS.csv, parse the as-published statement
items (parse_kap_statement.py), keep the parsed values and the page SHA-256, and delete the page.
Resumable; about one request per second per worker.
Usage: python fetch_kap_annual.py TARGETS.csv OUT.jsonl [WORKERS]"""
import sys, csv, json, time, hashlib, pathlib, urllib.request, threading, tempfile, os
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from parse_kap_statement import parse
TG, OUT = sys.argv[1], pathlib.Path(sys.argv[2]); W = int(sys.argv[3]) if len(sys.argv) > 3 else 2
done = set()
if OUT.exists():
    done = {json.loads(l)["idx"] for l in OUT.read_text().splitlines() if l.strip()}
rows = [r for r in csv.DictReader(open(TG)) if int(r["idx"]) not in done]
lock = threading.Lock(); f = OUT.open("a")
def one(r):
    url = f"https://www.kap.org.tr/tr/Bildirim/{r['idx']}"
    data, status = b"", ""
    for k in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (academic research; IEAI-Sharia-Radar)"})
            with urllib.request.urlopen(req, timeout=180) as h: status, data = h.status, h.read()
            break
        except Exception as e:
            status = f"ERR:{type(e).__name__}"; time.sleep(5 * (k + 1))
    rec = {"sec": r["sec"], "code": r["code"], "year": int(r["year"]), "idx": int(r["idx"]), "published": r["published"],
           "url": url, "status": status, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest() if data else ""}
    if data:
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as t: t.write(data); p = t.name
        try: rec["items"] = parse(p)
        except Exception as e: rec["items"] = {"error": f"parse:{type(e).__name__}"}
        finally: os.unlink(p)
    with lock: f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
    time.sleep(1)
with ThreadPoolExecutor(W) as ex: list(ex.map(one, rows))
print("done", len(rows))
