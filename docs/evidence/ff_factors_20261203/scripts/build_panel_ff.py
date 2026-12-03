"""Build the study price panel from official BIST bulletins + İş Yatırım factors.

Usage: python build_panel.py THB.csv.gz UNIVERSE.csv ISYDIR OUTDIR LAST_DATE CA_FLAGS.csv

Total return basis (researcher decision 01.12.2026): cash dividends NET of Turkish withholding
tax (10%; 15% from 22.12.2024), the basis of the official BIST total-return indices. A dividend
day is a day the bulletin flags as code 06 alone (CA_FLAGS.csv from extract_ca_flag.py); the İş
factor f there is gross, so f_net = 1 - (1 - f) * (1 - w). prices_gross.csv keeps the gross
basis for the robustness analysis.

Outputs (OUTDIR):
  prices.csv        date, symbol, close, total_return_close, volume, value_traded_try, is_tradable  (net dividends)
  prices_gross.csv  same, total_return_close with gross dividends (robustness)
                    (symbol = security id = ticker at study start; close = official traded close)
  shares.csv        symbol, available_at, effective_from, shares_outstanding, source_url
  free_float.csv    date, symbol, mcap_try, free_float_mcap_try, free_float_ratio   (İş Yatırım)
  daily_checks.csv  one row per security-day with the validation flags
  security_checks.csv  one row per security
  no_trade_days.csv rows present in the bulletin without a trade (suspension, market closure)
"""
import json, sys, pathlib
import numpy as np, pandas as pd

THB, UNI, ISY, OUT = sys.argv[1], sys.argv[2], pathlib.Path(sys.argv[3]), pathlib.Path(sys.argv[4])
LAST = pd.Timestamp(sys.argv[5])
FLAGS = pd.read_csv(sys.argv[6], parse_dates=["date"], dtype={"corporate_action_flag": str})
DIV_DAYS = set(zip(FLAGS.loc[FLAGS.corporate_action_flag == "06", "date"], FLAGS.loc[FLAGS.corporate_action_flag == "06", "code"]))
WHT_CHANGE, WHT_OLD, WHT_NEW = pd.Timestamp("2024-12-22"), 0.10, 0.15
OUT.mkdir(parents=True, exist_ok=True)
LIMIT = 0.1005  # BIST daily price limit ±10%, with rounding tolerance

# ---- code chains: security id -> [(bulletin code, from, to_exclusive)]
RENAMES = {  # id: [(new code, effective date)]
    "PEHOL": [("TEHOL", "2025-08-01")], "EFORC": [("EFOR", "2025-11-03")],
    "KOZAA": [("TRMET", "2025-11-24")], "KOZAL": [("TRALT", "2025-11-24")],
    "IPEKE": [("TRENJ", "2025-11-24")], "TIRE": [("MNDTR", "2022-11-01")],
    "ITTFH": [("LRSHO", "2023-11-01")], "KERVT": [("BESLR", "2025-06-02")],
}
PRE_RENAMES = {"GRTHO": [("GRTRK", "2024-10-01")], "PEHOL": [("PEGYO", "2024-06-03")]}  # old code until date

# Corporate actions İş Yatırım does not adjust. f such that adj_ret = close / (prev_close * f) - 1.
# POLHO partial demerger (kısmi bölünme) into Marmara Holding (MARMR), trading resumed 16.09.2025:
# capital 3,774,776,000 -> 758,500,000 (old/new shares 4.976633) and 3.97663305 MARMR per new POLHO share
# (Gedik Yatırım notice of the KAP disclosure). Holder value = POLHO close + 3.97663305 * MARMR close
# (18.66 and 1.65 TRY, official bulletin 16.09.2025), so f = 4.976633 * 18.66 / (18.66 + 3.97663305 * 1.65).
# AKFGY rights issue (bedelli, flag 01) ex-date 03.08.2021: capital 344,646,332 -> 900,000,000
# (+555,353,668 TL, SPK bulletin 2021/37, 29.07.2021). İş Yatırım did not adjust. Subscription at the
# 1 TL nominal value gives TERP = (P + k) / (1 + k) with P = 4.00 (official close 02.08.2021) and
# k = 555,353,668 / 344,646,332; the exchange's ±10% band that day (2.02-2.30) is centred on that TERP.
_K_AKFGY = 555_353_668 / 344_646_332
MANUAL_FACTORS = {
    ("AKFGY", "2021-08-03"): ((4.00 + _K_AKFGY * 1.0) / ((1 + _K_AKFGY) * 4.00),
                              "https://spk.gov.tr/data/61e0b50a1b41c613a0d633e4/2021-37.pdf"),
    ("POLHO", "2025-09-16"): (4.976633 * 18.66 / (18.66 + 3.97663305 * 1.65),
                              "https://gedik.com/duyurular-ve-kampanyalar/duyurular/polho-sermaye-azaltimi-ve-bolunme-islemi"),
}

# --- FF extension (03.12.2026): ticker chains of the extra (non-study) securities, detected from the
# official bulletins by price continuity at the code change (ff/renames_detected.csv).
import os
_ren = pd.read_csv(os.environ["FF_RENAMES"])
_nxt = dict(zip(_ren.old, _ren.new)); _eff = dict(zip(_ren.new, _ren.new_first))
_prev = {v: k for k, v in _nxt.items()}
for _old in _ren.old:
    if _old in _prev or _old in RENAMES: continue        # start only from the earliest code
    _c, _lst = _old, []
    while _c in _nxt:
        _c = _nxt[_c]; _lst.append((_c, _eff[_c]))
    RENAMES.setdefault(_old, _lst)

def chain(sec):
    segs, start = [], None
    for old, until in PRE_RENAMES.get(sec, []):
        segs.append((old, None, pd.Timestamp(until))); start = pd.Timestamp(until)
    cur = sec
    for new, eff in RENAMES.get(sec, []):
        segs.append((cur, start, pd.Timestamp(eff))); cur, start = new, pd.Timestamp(eff)
    segs.append((cur, start, None))
    return segs

u = pd.read_csv(UNI, encoding="utf-8-sig")
u.columns = ["id", "cur", "ren", "name", "dk", "dx", "db", "grp", "first", "last", "pfrom", "pto", "trading"]

b = pd.read_csv(THB, parse_dates=["date"], dtype={"code": str})
for c in ["prev_close", "close", "open", "low", "high", "vwap", "value_try", "volume_shares"]:
    b[c] = pd.to_numeric(b[c], errors="coerce")
by_code = {k: g for k, g in b.groupby("code")}

def load_isy(code):
    p = ISY / f"{code}.json"
    if not p.exists():
        return None
    v = json.loads(p.read_text()).get("value") or []
    if not v:
        return None
    d = pd.DataFrame(v)
    d = pd.DataFrame({
        "date": pd.to_datetime(d.HGDG_TARIH, format="%d-%m-%Y"), "isy_code": d.HGDG_HS_KODU,
        "isy_raw": pd.to_numeric(d.HG_KAPANIS), "isy_adj": pd.to_numeric(d.HGDG_KAPANIS),
        "capital": pd.to_numeric(d.SERMAYE), "mcap": pd.to_numeric(d.PD), "ff_mcap": pd.to_numeric(d.HAO_PD)})
    d = d.drop_duplicates("date").sort_values("date").reset_index(drop=True)
    g = d.isy_raw / d.isy_adj
    d["f"] = (g / g.shift(1)).fillna(1.0)
    return d

prices, gross, shares, ff, checks, notrade, daily = [], [], [], [], [], [], []
for _, r in u.iterrows():
    sec = r.id
    a, z = pd.Timestamp(r.pfrom), min(pd.Timestamp(r.pto), LAST)
    parts = []
    for code, s, e in chain(sec):
        g = by_code.get(code)
        if g is None: continue
        g = g[(g.date >= a) & (g.date <= z)]
        if s is not None: g = g[g.date >= s]
        if e is not None: g = g[g.date < e]
        parts.append(g)
    o = pd.concat(parts).sort_values("date") if parts else pd.DataFrame(columns=b.columns)
    nt = o[~(o.close > 0)]
    for _, x in nt.iterrows():
        notrade.append({"symbol": sec, "date": x.date.date(), "code": x.code, "market": x.market})
    o = o[o.close > 0].reset_index(drop=True)

    isy_code = r.cur if isinstance(r.cur, str) else sec
    i = load_isy(isy_code)
    rec = {"symbol": sec, "isy_code": isy_code, "window_from": a.date(), "window_to": z.date(),
           "official_days": len(o), "first_trade": o.date.min().date() if len(o) else None,
           "last_trade": o.date.max().date() if len(o) else None, "no_trade_rows": len(nt),
           "isy_available": i is not None}
    if len(o) == 0:
        checks.append(rec); continue

    # cumulative İş factor between consecutive official trading days
    if i is not None:
        i = i[(i.date > a - pd.Timedelta(days=10)) & (i.date <= z)]
        o = o.merge(i[["date", "isy_raw", "capital", "mcap", "ff_mcap"]], on="date", how="left")
        fdates = i.set_index("date").f
        prev_dates = o.date.shift(1)
        o["f"] = [float(np.prod(fdates[(fdates.index > p) & (fdates.index <= t)])) if pd.notna(p) else 1.0
                  for p, t in zip(prev_dates, o.date)]
    else:
        o["isy_raw"] = np.nan; o["capital"] = np.nan; o["mcap"] = np.nan; o["ff_mcap"] = np.nan; o["f"] = 1.0

    o["manual_factor"] = False
    for (ms, md), (mf, _src) in MANUAL_FACTORS.items():
        if ms == sec:
            k = o.date == pd.Timestamp(md); o.loc[k, "f"] = mf; o.loc[k, "manual_factor"] = True
    prev_close = o.close.shift(1)
    # Reject an İş factor when the exchange's own price band contradicts it: the day traded
    # inside ±10% of the UNADJUSTED base but outside ±10% of the adjusted base, so BIST did
    # not treat the day as ex-date (e.g. restricted placements). Set f=1 and flag for KAP audit.
    ev = (o.f - 1).abs() > 2e-3
    raw_ok = (o.low >= prev_close * (1 - LIMIT)) & (o.high <= prev_close * (1 + LIMIT))
    adj_ok = (o.low >= prev_close * o.f * (1 - LIMIT)) & (o.high <= prev_close * o.f * (1 + LIMIT))
    o["isy_factor_rejected"] = ev & raw_ok & ~adj_ok & ~o.manual_factor
    o["isy_f_original"] = o.f
    o.loc[o.isy_factor_rejected, "f"] = 1.0
    # gap-aware raw move: the bulletin's previous close equals the last traded close
    o["raw_ret"] = o.close / prev_close - 1
    o["adj_ret"] = o.close / (prev_close * o.f) - 1
    o["breach"] = o.raw_ret.abs() > LIMIT
    o["event"] = (o.f - 1).abs() > 2e-3
    base = prev_close * o.f
    o["adj_range_ok"] = (o.low >= base * (1 - LIMIT)) & (o.high <= base * (1 + LIMIT))
    o["unexplained_breach"] = o.breach & ~o.event
    o["event_range_violation"] = o.event & ~o.adj_range_ok
    o["isy_mismatch"] = o.isy_raw.notna() & ((o.isy_raw / o.close - 1).abs() > 1e-6)
    tr = np.cumprod(np.where(prev_close.isna(), 1.0, 1 + o.adj_ret.fillna(0)))
    o["total_return_close_gross"] = o.close.iloc[0] * tr
    div = pd.Series([(t, c) in DIV_DAYS for t, c in zip(o.date, o.code)], index=o.index) & (o.f < 1) & ~o.manual_factor
    wht = np.where(o.date >= WHT_CHANGE, WHT_NEW, WHT_OLD)
    o["f_net"] = np.where(div, 1 - (1 - o.f) * (1 - wht), o.f)
    o["dividend_net_applied"] = div
    tr_net = np.cumprod(np.where(prev_close.isna(), 1.0, o.close / (prev_close * o.f_net)))
    o["total_return_close"] = o.close.iloc[0] * tr_net

    gross.append(pd.DataFrame({"date": o.date.dt.date, "symbol": sec, "close": o.close,
                               "total_return_close": o.total_return_close_gross.round(8),
                               "volume": o.volume_shares, "value_traded_try": o.value_try, "is_tradable": True}))
    prices.append(pd.DataFrame({"date": o.date.dt.date, "symbol": sec, "close": o.close,
                                "total_return_close": o.total_return_close.round(8),
                                "volume": o.volume_shares, "value_traded_try": o.value_try, "is_tradable": True}))
    daily.append(o.assign(symbol=sec)[["symbol", "date", "code", "market", "close", "raw_ret", "f", "adj_ret",
                                         "breach", "event", "adj_range_ok", "unexplained_breach",
                                         "event_range_violation", "isy_mismatch",
                                         "isy_factor_rejected", "isy_f_original", "manual_factor",
                                         "f_net", "dividend_net_applied"]])
    if i is not None:
        cap = o[["date", "capital"]].dropna()
        cap = cap[cap.capital != cap.capital.shift(1)]
        for _, x in cap.iterrows():
            shares.append({"symbol": sec, "available_at": x.date.date(), "effective_from": x.date.date(),
                           "shares_outstanding": x.capital,
                           "source_url": f"https://www.isyatirim.com.tr/tr-tr/analiz/hisse/Sayfalar/sirket-karti.aspx?hisse={isy_code}"})
        f2 = o[["date", "mcap", "ff_mcap"]].dropna()
        ff.append(pd.DataFrame({"date": f2.date.dt.date, "symbol": sec, "mcap_try": f2.mcap,
                                "free_float_mcap_try": f2.ff_mcap, "free_float_ratio": (f2.ff_mcap / f2.mcap).round(6)}))
    rec.update(isy_overlap=int(o.isy_raw.notna().sum()), isy_mismatch_days=int(o.isy_mismatch.sum()),
               events=int(o.event.sum()), breaches=int(o.breach.sum()),
               unexplained_breaches=int(o.unexplained_breach.sum()),
               event_range_violations=int(o.event_range_violation.sum()),
               isy_factors_rejected=int(o.isy_factor_rejected.sum()),
               max_abs_adj_ret=float(o.adj_ret.abs().max()))
    checks.append(rec)

pd.concat(prices).to_csv(OUT / "prices.csv", index=False)
pd.concat(gross).to_csv(OUT / "prices_gross.csv", index=False)
pd.DataFrame(shares).to_csv(OUT / "shares.csv", index=False)
pd.concat(ff).to_csv(OUT / "free_float.csv", index=False)
pd.DataFrame(checks).to_csv(OUT / "security_checks.csv", index=False)
pd.DataFrame(notrade).to_csv(OUT / "no_trade_days.csv", index=False)
dd = pd.concat(daily)
dd.to_csv(OUT / "daily_checks.csv.gz", index=False)
c = pd.DataFrame(checks)
print(json.dumps({
    "securities": len(c), "with_trades": int((c.official_days > 0).sum()),
    "isy_available": int(c.isy_available.sum()), "price_rows": int(c.official_days.sum()),
    "isy_mismatch_days": int(c.isy_mismatch_days.fillna(0).sum()),
    "breaches": int(c.breaches.fillna(0).sum()), "unexplained_breaches": int(c.unexplained_breaches.fillna(0).sum()),
    "events": int(c.events.fillna(0).sum()), "event_range_violations": int(c.event_range_violations.fillna(0).sum()),
    "isy_factors_rejected": int(c.isy_factors_rejected.fillna(0).sum()),
}, indent=1))
