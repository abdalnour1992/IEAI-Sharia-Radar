"""Parse raw pilot responses into tidy daily tables.

Usage: python parse_pilot.py RAWDIR OUTDIR
Writes isy_daily.csv, yahoo_daily.csv, yahoo_events.csv
"""
import json, sys, pathlib, datetime as dt
import pandas as pd

RAW, OUT = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)

rows = []
for f in sorted((RAW / "isy").glob("*.json")):
    j = json.loads(f.read_text())
    for r in (j.get("value") or []):
        rows.append({
            "query_ticker": f.stem.rsplit("_", 1)[0],
            "ticker": r["HGDG_HS_KODU"],
            "date": dt.datetime.strptime(r["HGDG_TARIH"], "%d-%m-%Y").date(),
            "close_adj": r["HGDG_KAPANIS"], "vwap_adj": r["HGDG_AOF"],
            "low_adj": r["HGDG_MIN"], "high_adj": r["HGDG_MAX"],
            "close_raw": r["HG_KAPANIS"], "vwap_raw": r["HG_AOF"],
            "low_raw": r["HG_MIN"], "high_raw": r["HG_MAX"],
            "volume_try": r["HG_HACIM"], "paid_in_capital": r["SERMAYE"],
            "mcap": r["PD"], "free_float_mcap": r["HAO_PD"],
            "xu100_close": r["END_DEGER"], "usdtry": r["DD_DEGER"],
        })
isy = pd.DataFrame(rows).drop_duplicates(["ticker", "date"]).sort_values(["query_ticker", "date"])
isy.to_csv(OUT / "isy_daily.csv", index=False)

yrows, ev = [], []
for f in sorted((RAW / "yahoo").glob("*.json")):
    res = json.loads(f.read_text())["chart"]["result"][0]
    sym = f.stem
    ts = res.get("timestamp") or []
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose", [None] * len(ts))
    for i, t in enumerate(ts):
        d = (dt.datetime.utcfromtimestamp(t) + dt.timedelta(hours=3)).date()
        yrows.append({"symbol": sym, "date": d, "open": q["open"][i], "high": q["high"][i],
                      "low": q["low"][i], "close": q["close"][i], "adjclose": adj[i],
                      "volume_shares": q["volume"][i]})
    for kind, evs in (res.get("events") or {}).items():
        for k, e in evs.items():
            ev.append({"symbol": sym, "kind": kind,
                       "date": (dt.datetime.utcfromtimestamp(int(e["date"])) + dt.timedelta(hours=3)).date(),
                       "amount": e.get("amount"), "numerator": e.get("numerator"),
                       "denominator": e.get("denominator"), "ratio": e.get("splitRatio")})
pd.DataFrame(yrows).to_csv(OUT / "yahoo_daily.csv", index=False)
pd.DataFrame(ev).sort_values(["symbol", "date"]).to_csv(OUT / "yahoo_events.csv", index=False)
print(isy.groupby("query_ticker").date.agg(["min", "max", "count"]))
