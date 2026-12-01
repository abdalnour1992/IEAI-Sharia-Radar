"""Fetch pilot daily prices from two public sources (İş Yatırım, Yahoo Finance).

Usage: python fetch_pilot.py OUTDIR
Raw responses are saved verbatim under OUTDIR/isy/ and OUTDIR/yahoo/ with a
SHA-256 manifest, so every later number can be traced to a stored response.
"""
import datetime as dt, hashlib, json, sys, time, urllib.request, pathlib

OUT = pathlib.Path(sys.argv[1])
UA = {"User-Agent": "Mozilla/5.0 (academic research; IEAI-Sharia-Radar pilot)"}
START, END = dt.date(2021, 1, 1), dt.date(2026, 12, 1)
# pilot ticker -> list of tickers to query (old and new code for renames)
PILOT = {
    "BIMAS": ["BIMAS"], "ASELS": ["ASELS"], "SASA": ["SASA"],
    "KOZAL": ["KOZAL", "TRALT"], "PEHOL": ["PEHOL", "TEHOL"],
    "ORGE": ["ORGE"], "OZBAL": ["OZBAL"], "TIRE": ["TIRE"],
    "KONTR": ["KONTR"], "USAK": ["USAK"],
}
INDICES_YAHOO = ["XU100.IS", "XKTUM.IS"]

def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()

manifest = []
def save(path, data, url):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    manifest.append({"file": str(path.relative_to(OUT)), "url": url,
                     "sha256": hashlib.sha256(data).hexdigest(),
                     "bytes": len(data), "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")})

tickers = sorted({t for v in PILOT.values() for t in v})
for t in tickers:
    # İş Yatırım: one request per calendar year
    for y in range(START.year, END.year + 1):
        a = max(START, dt.date(y, 1, 1)); b = min(END, dt.date(y, 12, 31))
        url = ("https://www.isyatirim.com.tr/_layouts/15/Isyatirim.Website/Common/Data.aspx/HisseTekil"
               f"?hisse={t}&startdate={a:%d-%m-%Y}&enddate={b:%d-%m-%Y}")
        try:
            save(OUT / "isy" / f"{t}_{y}.json", get(url), url)
        except Exception as e:
            print("ISY FAIL", t, y, e)
        time.sleep(0.4)

for sym in [t + ".IS" for t in tickers] + INDICES_YAHOO:
    p1 = int(dt.datetime(START.year, START.month, START.day).timestamp())
    p2 = int(dt.datetime(END.year, END.month, END.day).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?period1={p1}&period2={p2}"
           "&interval=1d&events=div%2Csplit&includeAdjustedClose=true")
    try:
        save(OUT / "yahoo" / f"{sym}.json", get(url), url)
    except Exception as e:
        print("YAHOO FAIL", sym, e)
    time.sleep(0.4)

(OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
print("saved", len(manifest), "responses")
