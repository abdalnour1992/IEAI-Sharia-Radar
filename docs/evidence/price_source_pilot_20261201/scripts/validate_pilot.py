"""Pilot validation: official BIST bulletin vs İş Yatırım vs Yahoo, plus a
daily check of the reconstructed XU100/XK100 membership.

Usage: python validate_pilot.py THB.csv.gz PILOTDIR EVIDENCEDIR OUTDIR
"""
import json, sys, pathlib
import numpy as np, pandas as pd

THB, PILOT, EVID, OUT = map(pathlib.Path, sys.argv[1:5])
OUT.mkdir(parents=True, exist_ok=True)

b = pd.read_csv(THB, dtype={"code": str}, parse_dates=["date"])
for c in ["prev_close", "close", "open", "low", "high", "vwap", "value_try", "volume_shares", "ref_price"]:
    b[c] = pd.to_numeric(b[c], errors="coerce")
# a zero close means no trade that day (e.g. the 8-14 Feb 2023 market closure,
# or a suspended share); treat it as missing, never as a price
for c in ["prev_close", "close", "open", "low", "high", "vwap"]:
    b.loc[b[c] <= 0, c] = np.nan
b = b.sort_values(["code", "date"])
cal_all = pd.Index(sorted(b.date.unique()))
cal = pd.Index(sorted(b[b.close.notna()].date.unique()))  # days with any trade

# ---- pilot securities: security id -> [(code, from, to_exclusive)]
PILOT_MAP = {
    "BIMAS": [("BIMAS", None, None)], "ASELS": [("ASELS", None, None)],
    "SASA": [("SASA", None, None)], "ORGE": [("ORGE", None, None)],
    "KOZAL": [("KOZAL", None, "2025-11-24"), ("TRALT", "2025-11-24", None)],
    "PEHOL": [("PEGYO", None, "2024-06-03"), ("PEHOL", "2024-06-03", "2025-08-01"), ("TEHOL", "2025-08-01", None)],
    "OZBAL": [("OZBAL", None, None)], "TIRE": [("TIRE", None, None)],
    "KONTR": [("KONTR", None, None)], "USAK": [("USAK", None, None)],
}
NEW_CODE = {"KOZAL": "TRALT", "PEHOL": "TEHOL"}

def official(sec):
    parts = []
    for code, a, z in PILOT_MAP[sec]:
        s = b[b.code == code]
        if a: s = s[s.date >= a]
        if z: s = s[s.date < z]
        parts.append(s)
    s = pd.concat(parts).sort_values("date").copy()
    s["sec"] = sec
    # The bulletin's previous close is the unadjusted traded close and REFERANS
    # FIYAT is 0 on ordinary days, so the bulletin gives no adjustment factor.
    # It does give a detector: a raw move beyond the ±10% daily price limit is
    # impossible without a corporate action that reset the base price.
    s = s[s.close.notna()].copy()
    s["raw_ret"] = s.close / s.prev_close - 1
    s["breach"] = s.raw_ret.abs() > 0.1005
    return s

isy = pd.read_csv(PILOT / "isy_daily.csv", parse_dates=["date"])
yh = pd.read_csv(PILOT / "yahoo_daily.csv", parse_dates=["date"])
ye = pd.read_csv(PILOT / "yahoo_events.csv", parse_dates=["date"])

summary, events = [], []
for sec in PILOT_MAP:
    o = official(sec)
    code_alt = NEW_CODE.get(sec, sec)
    i = isy[isy.ticker == code_alt][["date", "close_raw", "close_adj"]]
    y = yh[yh.symbol == code_alt + ".IS"][["date", "close", "adjclose"]].rename(columns={"close": "y_close", "adjclose": "y_adjclose"}).copy()
    sp = ye[(ye.symbol == code_alt + ".IS") & (ye.kind == "splits")]
    # undo Yahoo split adjustment to recover the traded price
    y["split_mult"] = [np.prod([n / d for dd, n, d in zip(sp.date, sp.numerator, sp.denominator) if dd > x]) for x in y.date]
    y["y_raw"] = y.y_close * y.split_mult
    m = o.merge(i, on="date", how="outer").merge(y, on="date", how="outer")
    m = m.sort_values("date")
    rec = {"security": sec, "official_days": int(o.close.notna().sum()),
           "official_first": o.date.min(), "official_last": o.date.max(),
           "isy_days": int(i.shape[0]), "yahoo_days": int(y.shape[0])}
    both = m.dropna(subset=["close", "close_raw"])
    d = (both.close_raw / both.close - 1).abs()
    rec.update(isy_overlap=len(both), isy_exact=int((d < 1e-6).sum()), isy_max_abs_pct=float(d.max() * 100) if len(d) else None)
    bothy = m.dropna(subset=["close", "y_raw"])
    dy = (bothy.y_raw / bothy.close - 1).abs()
    rec.update(yahoo_overlap=len(bothy), yahoo_within_0_5pct=int((dy < 0.005).sum()),
               yahoo_max_abs_pct=float(dy.max() * 100) if len(dy) else None)
    rec["official_missing_in_isy"] = int(m.close.notna().sum() - len(both)) if len(i) else None
    rec["yahoo_days_not_in_official"] = [str(x.date()) for x in m[m.close.isna() & m.y_raw.notna()].date] if len(o) else "no official rows"
    summary.append(rec)

    # corporate-action factors: official vs İş Yatırım vs Yahoo splits
    if len(i):
        ii = i.sort_values("date").copy()
        g = ii.close_raw / ii.close_adj
        ii["f_isy"] = (g / g.shift(1))
        m2 = o[["date", "raw_ret", "breach", "prev_close", "close", "low", "high"]].merge(ii[["date", "f_isy"]], on="date", how="left")
    else:
        m2 = o[["date", "raw_ret", "breach", "prev_close", "close", "low", "high"]].assign(f_isy=np.nan)
    ev = m2[m2.breach | ((m2.f_isy - 1).abs() > 2e-3)].copy()
    for _, r in ev.iterrows():
        s = sp[sp.date == r.date]
        f = r.f_isy if pd.notna(r.f_isy) else np.nan
        base = r.prev_close * f
        events.append({"security": sec, "date": r.date.date(),
                       "raw_return_pct": round(r.raw_ret * 100, 2), "beyond_price_limit": bool(r.breach),
                       "factor_isy": None if pd.isna(f) else round(f, 6),
                       "factor_yahoo_split": round(float(s.denominator.iloc[0] / s.numerator.iloc[0]), 6) if len(s) else None,
                       "adj_return_pct": None if pd.isna(f) else round((r.close / base - 1) * 100, 2),
                       "adj_low_high_inside_limits": None if pd.isna(f) else bool(r.low >= base * 0.8995 and r.high <= base * 1.1005)})

pd.DataFrame(summary).to_csv(OUT / "pilot_source_agreement.csv", index=False)
evd = pd.DataFrame(events)
evd.to_csv(OUT / "pilot_corporate_action_factors.csv", index=False)

# ---- daily membership check
def daily_members(path, start):
    iv = pd.read_csv(path, encoding="utf-8-sig")
    iv.columns = ["ticker", "name", "from", "until", "es", "xs"]
    iv["from"] = pd.to_datetime(iv["from"]); iv["until"] = pd.to_datetime(iv["until"])
    days = cal[(cal >= start) & (cal <= pd.Timestamp("2026-11-30"))]
    return {d: set(iv[(iv["from"] <= d) & (iv["until"].isna() | (iv["until"] > d))].ticker) for d in days}

xu_rec = daily_members(EVID / "xu100_membership_20261201/xu100_membership_intervals.csv", pd.Timestamp("2021-10-01"))
flag = b[b.in_xu100.astype(str) == "1"].groupby("date").code.apply(set)
rows = []
for d, rec in xu_rec.items():
    off = flag.get(d, set())
    rows.append({"date": d.date(), "official_n": len(off), "reconstructed_n": len(rec),
                 "only_official": " ".join(sorted(off - rec)), "only_reconstructed": " ".join(sorted(rec - off))})
xu = pd.DataFrame(rows)
xu.to_csv(OUT / "xu100_daily_membership_check.csv", index=False)

xk_rec = daily_members(EVID / "xk100_membership_20261130/xk100_membership_intervals.csv", pd.Timestamp("2021-11-12"))
has_xktum = b[b.in_xktum.notna() & (b.in_xktum.astype(str).str.len() > 0)]
xkt = b[b.in_xktum.astype(str).isin(["1", "1.0"])].groupby("date").code.apply(set)
rows = []
for d, rec in xk_rec.items():
    if d not in xkt.index:
        continue
    rows.append({"date": d.date(), "xk100_reconstructed_n": len(rec), "xktum_official_n": len(xkt[d]),
                 "xk100_not_in_xktum": " ".join(sorted(rec - xkt[d]))})
xk = pd.DataFrame(rows)
xk.to_csv(OUT / "xk100_subset_of_xktum_check.csv", index=False)

res = {
    "bulletin_files": len(cal_all), "bulletin_days_with_trades": len(cal),
    "bulletin_days_without_trades": [str(d.date()) for d in cal_all.difference(cal)], "bulletin_first": str(cal.min().date()), "bulletin_last": str(cal.max().date()),
    "xu100_days_checked": len(xu), "xu100_days_exact_match": int(((xu.only_official == "") & (xu.only_reconstructed == "")).sum()),
    "xu100_days_with_official_n_not_100": int((xu.official_n != 100).sum()),
    "xktum_flag_first_day": str(xkt.index.min().date()) if len(xkt) else None,
    "xk100_days_checked_vs_xktum": len(xk),
    "xk100_days_fully_inside_xktum": int((xk.xk100_not_in_xktum == "").sum()) if len(xk) else 0,
    "event_rows": len(evd),
    "limit_breaches_official": int(evd.beyond_price_limit.sum()),
    "limit_breaches_explained_by_isy_factor": int((evd.beyond_price_limit & evd.factor_isy.notna() & (evd.factor_isy.sub(1).abs() > 2e-3)).sum()),
    "isy_events_with_adjusted_range_inside_limits": int(evd.adj_low_high_inside_limits.fillna(False).astype(bool).sum()),
}
(OUT / "pilot_validation_summary.json").write_text(json.dumps(res, indent=1, default=str))
print(json.dumps(res, indent=1, default=str))
