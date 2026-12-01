"""Fetch KAP financial-report (FR) disclosure metadata, weekly windows, for all listed companies.
Saves each response verbatim with a SHA-256 manifest. Resumable. One request per second.
Usage: python fetch_kap_fr.py OUTDIR START END"""
import sys, json, time, hashlib, csv, datetime as dt, pathlib, urllib.request
OUT = pathlib.Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
start, end = dt.date.fromisoformat(sys.argv[2]), dt.date.fromisoformat(sys.argv[3])
URL = "https://www.kap.org.tr/tr/api/disclosure/members/byCriteria"
man = (OUT / "manifest.csv").open("a", newline=""); w = csv.writer(man)
if man.tell() == 0: w.writerow(["file", "from", "to", "status", "rows", "bytes", "sha256", "fetched_utc"])
d = start
while d <= end:
    e = min(d + dt.timedelta(days=6), end)
    p = OUT / f"fr_{d.isoformat()}_{e.isoformat()}.json"
    if not p.exists():
        body = {"fromDate": d.isoformat(), "toDate": e.isoformat(), "memberType": "IGS", "mkkMemberOidList": [],
                "inactiveMkkMemberOidList": [], "disclosureClass": "FR", "subjectList": [], "isLate": "", "mainSector": "",
                "sector": "", "subSector": "", "marketOid": "", "index": "", "bdkReview": "", "bdkMemberOidList": [],
                "year": "", "term": "", "ruleType": "", "period": "", "fromSrc": False, "srcCategory": "", "disclosureIndexList": []}
        status, data = "", b""
        for k in range(3):
            try:
                req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST",
                                             headers={"Content-Type": "application/json", "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    status, data = r.status, r.read()
                break
            except Exception as ex:
                status = f"ERR:{type(ex).__name__}"; time.sleep(5 * (k + 1))
        rows = len(json.loads(data)) if status == 200 else 0
        if status == 200: p.write_bytes(data)
        w.writerow([p.name, d, e, status, rows, len(data), hashlib.sha256(data).hexdigest() if data else "",
                    dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")]); man.flush()
        time.sleep(1)
    d = e + dt.timedelta(days=1)
print("done")
