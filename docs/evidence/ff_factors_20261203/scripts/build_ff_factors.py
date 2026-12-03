"""Build daily Fama-French factors for Borsa Istanbul (FF3 and FF5), 2×3 sorts, value-weighted.

Researcher decision 03.12.2026: build Turkish SMB/HML/RMW/CMA from the whole non-financial market
rather than declare FF3/FF5 a limitation.

Usage: python build_ff_factors.py CONFIG.json
CONFIG keys: prices (list of csv), mcap (list of free_float.csv files with date,symbol,mcap_try),
  shares (list of shares.csv), statements_dirs (list of İş MaliTablo dirs), code_map (csv symbol,isy_code),
  securities (ff_securities.csv), bulletin (thb_all.csv.gz), market_factors (market_factors.csv),
  start, end, out_dir

Method (Fama & French 1993; 2015), adapted to Borsa Istanbul:
- Universe at each formation (last session of June, year t): common shares traded that day on
  Yıldız, Ana or Alt Pazar (bulletin market Z/N/T/S); KAP sector not "Mali Kuruluşlar" (banks,
  insurance, holdings and investment companies, REITs, leasing, brokers, investment trusts).
- Size = market cap on the formation day. B/M = parent book equity at Dec t-1 / market cap at the
  last session of Dec t-1 (BE > 0). OP = (gross profit - selling - G&A - R&D - financial expenses)
  for fiscal year t-1 / BE (R&D is left out in every year, because KAP pages show it only for some
  firms). INV = total assets Dec t-1 / total assets Dec t-2 - 1.
- Breakpoints: size median; B/M, OP, INV 30th/70th percentiles, all from the eligible stocks.
- Portfolios held July t to June t+1, buy-and-hold value weights from the formation-day market cap.
  A stock that stops trading keeps its last value (cash), as in the engine's delisting rule.
- HML = (SH+BH)/2 - (SL+BL)/2; RMW = (SR+BR)/2 - (SW+BW)/2; CMA = (SC+BC)/2 - (SA+BA)/2.
  SMB(FF3) = SMB from the B/M sort; SMB(FF5) = mean of the SMBs of the three sorts.
- Market excess and rf are taken unchanged from market_factors.csv (XU100 total return - TLREF),
  so the engine's FF3/FF5/CAPM share one market and cash reference.
Accounting basis: all fundamentals come from the KAP annual reports as published (config "published",
"published_years" 2020-2025), parsed by XBRL element. İş Yatırım shows December values restated under
TMS 29 (FY2022 firm-specifically, published only in 2024), so it is used only for FY2020-FY2021 when a
KAP report is missing ("isy_fallback_years"), years in which İş equals the published values. A report
published after the formation day leaves the firm unsorted that year.
No performance of any study strategy is computed here.
"""
import json, sys, pathlib
import numpy as np, pandas as pd

cfg = json.loads(pathlib.Path(sys.argv[1]).read_text())
OUT = pathlib.Path(cfg["out_dir"]); OUT.mkdir(parents=True, exist_ok=True)
START, END = pd.Timestamp(cfg["start"]), pd.Timestamp(cfg["end"])

# ---------- prices and market caps
px = pd.concat([pd.read_csv(p, usecols=["date", "symbol", "close", "total_return_close"], parse_dates=["date"])
                for p in cfg["prices"]]).drop_duplicates(["date", "symbol"])
tr = px.pivot(index="date", columns="symbol", values="total_return_close").sort_index()
close = px.pivot(index="date", columns="symbol", values="close").sort_index()
mc = pd.concat([pd.read_csv(p, usecols=["date", "symbol", "mcap_try"], parse_dates=["date"]) for p in cfg["mcap"]])
mc = mc.drop_duplicates(["date", "symbol"]).pivot(index="date", columns="symbol", values="mcap_try").reindex(tr.index)
sh = pd.concat([pd.read_csv(p, parse_dates=["effective_from"]) for p in cfg["shares"]])
shares = (sh.sort_values("effective_from").pivot_table(index="effective_from", columns="symbol",
          values="shares_outstanding", aggfunc="last").reindex(tr.index.union(sh.effective_from.unique()))
          .sort_index().ffill().reindex(tr.index))
mcap = mc.combine_first(close * shares.reindex(columns=close.columns))       # İş market cap, else close × shares
sessions = tr.index

# ---------- security metadata: bulletin market and sector
sec = pd.read_csv(cfg["securities"])
codemap = pd.read_csv(cfg["code_map"])                                         # symbol, isy_code
codes_of = {}
for _, r in sec.iterrows():
    for c in r.codes.split("|"):
        codes_of[c] = r.sec
sym_sec = {s: codes_of.get(s, codes_of.get(i, i)) for s, i in zip(codemap.symbol, codemap.isy_code)}
financial = dict(zip(sec.sec, sec.financial))
bull = pd.read_csv(cfg["bulletin"], usecols=["date", "code", "market"], parse_dates=["date"], dtype={"market": str})
bull["sec"] = bull.code.map(codes_of)

# ---------- annual statements (December), parent equity, total assets, operating profitability
def annual(code):
    rows = {}
    for d in cfg["statements_dirs"]:
        for p in sorted(pathlib.Path(d).glob(f"{code}_*03.json")):
            year = int(p.stem.split("_")[1][:4])
            items = {it["itemCode"]: it.get("value4") for it in (json.loads(p.read_text()).get("value") or [])}
            def g(k):
                v = items.get(k)
                try: return float(v)
                except (TypeError, ValueError): return np.nan
            rows[year] = {"be": g("2O"), "ta": g("1BL"), "gp": g("3D"), "sell": g("3DA"), "ga": g("3DB"),
                          "rd": g("3DC"), "fin": g("3HC")}
    return pd.DataFrame.from_dict(rows, orient="index")
fund = {s: annual(i) for s, i in zip(codemap.symbol, codemap.isy_code)}

# As-published KAP values replace İş Yatırım for the years İş shows on another accounting basis:
# FY2022 (İş shows the TMS 29 restated comparative published in 2024, firm-specific and later than
# the June 2023 formation) and FY2025 (restated to the latest interim unit, which differs by firm).
# For those years only published values are used; a firm without its KAP report is left unsorted.
PUBLISHED_YEARS = set(cfg.get("published_years", []))
pub = {}
for line in (pathlib.Path(cfg["published"]).read_text().splitlines() if cfg.get("published") else []):
    r = json.loads(line); it = r.get("items") or {}
    if it.get("error") or "total_assets" not in it: continue
    pub[(r["sec"], r["year"])] = {**it, "_published": pd.to_datetime(r["published"], format="%d.%m.%Y %H:%M:%S")}
ISY_FALLBACK_YEARS = set(cfg.get("isy_fallback_years", []))   # years where İş equals the published values
PUB_USED = {y: 0 for y in PUBLISHED_YEARS}; LATE = {}

def last_session(year, month):
    s = sessions[(sessions.year == year) & (sessions.month == month)]
    return s.max() if len(s) else None

def characteristics(t):
    f_day, d_day = last_session(t, 6), last_session(t - 1, 12)
    on = bull[(bull.date == f_day) & bull.market.isin(["Z", "N", "T", "S"])].sec
    rows = []
    for s in tr.columns:
        sid = sym_sec.get(s, s)
        if financial.get(sid, False) or sid not in set(on): continue
        me, me_dec = mcap.at[f_day, s], (mcap.at[d_day, s] if d_day is not None else np.nan)
        if not (me > 0) or pd.isna(tr.at[f_day, s]): continue
        it, late = pub.get((sid, t - 1)), False
        if it is not None and it["_published"] > f_day:            # not yet public at formation: unsorted
            late = True; LATE[t - 1] = LATE.get(t - 1, 0) + 1
        if late:
            be = op_num = inv = np.nan
        elif t - 1 in PUBLISHED_YEARS and (it is not None or t - 1 not in ISY_FALLBACK_YEARS):
            if it is None:
                be = op_num = inv = np.nan
            else:
                PUB_USED[t - 1] += 1
                be = it.get("equity_parent", np.nan)
                op_num = (it.get("gross_profit", np.nan) - abs(it.get("marketing", 0.0)) - abs(it.get("general_admin", 0.0))
                          - abs(it.get("finance_costs", 0.0)))
                inv = it["total_assets"] / it["total_assets_prior"] - 1 if it.get("total_assets_prior", 0) > 0 else np.nan
        else:
            a = fund.get(s, pd.DataFrame())
            y1, y2 = (a.loc[t - 1] if t - 1 in a.index else None), (a.loc[t - 2] if t - 2 in a.index else None)
            be = y1.be if y1 is not None else np.nan
            op_num = (y1.gp - abs(np.nan_to_num(y1.sell)) - abs(np.nan_to_num(y1.ga)) - abs(np.nan_to_num(y1.fin))) if y1 is not None else np.nan
            inv = y1.ta / y2.ta - 1 if y1 is not None and y2 is not None and y2.ta > 0 else np.nan
        rows.append({"symbol": s, "me": me, "bm": be / me_dec if be > 0 and me_dec > 0 else np.nan,
                     "op": op_num / be if be > 0 else np.nan, "inv": inv})
    return f_day, pd.DataFrame(rows)

def sort2x3(c, var, labels):
    d = c.dropna(subset=[var]).copy()
    size_bp = d.me.median()
    lo, hi = d[var].quantile([.3, .7])
    d["s"] = np.where(d.me <= size_bp, "S", "B")
    d["v"] = np.where(d[var] <= lo, labels[0], np.where(d[var] >= hi, labels[2], labels[1]))
    return d

def vw_returns(members, f_day, until):
    """Daily buy-and-hold value-weighted returns from the session after f_day through `until`."""
    idx = sessions[(sessions >= f_day) & (sessions <= until)]
    p = tr.loc[idx, members.symbol].ffill()                                    # stopped stock -> last value
    rel = p / p.iloc[0]
    value = (rel * members.set_index("symbol").me.reindex(p.columns).to_numpy()).sum(axis=1)
    return value.pct_change().iloc[1:]

years = range(START.year - (1 if START.month < 7 else 0), END.year + 1)
series, counts = [], []
for t in years:
    f_day, c = characteristics(t)
    if f_day is None: continue
    nxt = last_session(t + 1, 6)
    until = min(nxt if nxt is not None else sessions.max(), sessions.max())
    port = {}
    for var, labels, tag in [("bm", "LNH", "BM"), ("op", "WNR", "OP"), ("inv", "CNA", "INV")]:
        d = sort2x3(c, var, labels)
        for (s, v), m in d.groupby(["s", "v"]):
            port[(tag, s + v)] = vw_returns(m, f_day, until)
            counts.append({"formation": f_day.date(), "sort": tag, "portfolio": s + v, "stocks": len(m),
                           "me_share": round(m.me.sum() / c.me.sum(), 4)})
    P = lambda tag, k: port[(tag, k)]
    smb_bm = (P("BM", "SL") + P("BM", "SN") + P("BM", "SH")) / 3 - (P("BM", "BL") + P("BM", "BN") + P("BM", "BH")) / 3
    smb_op = (P("OP", "SR") + P("OP", "SN") + P("OP", "SW")) / 3 - (P("OP", "BR") + P("OP", "BN") + P("OP", "BW")) / 3
    smb_inv = (P("INV", "SC") + P("INV", "SN") + P("INV", "SA")) / 3 - (P("INV", "BC") + P("INV", "BN") + P("INV", "BA")) / 3
    series.append(pd.DataFrame({
        "smb_ff3": smb_bm, "smb": (smb_bm + smb_op + smb_inv) / 3,
        "hml": (P("BM", "SH") + P("BM", "BH")) / 2 - (P("BM", "SL") + P("BM", "BL")) / 2,
        "rmw": (P("OP", "SR") + P("OP", "BR")) / 2 - (P("OP", "SW") + P("OP", "BW")) / 2,
        "cma": (P("INV", "SC") + P("INV", "BC")) / 2 - (P("INV", "SA") + P("INV", "BA")) / 2}))
    counts.append({"formation": f_day.date(), "sort": "ALL", "portfolio": "eligible", "stocks": len(c), "me_share": 1.0})

fac = pd.concat(series).sort_index()
fac = fac[~fac.index.duplicated(keep="first")]
mf = pd.read_csv(cfg["market_factors"], parse_dates=["date"]).set_index("date")
fac = mf.join(fac, how="left").loc[START:END]
missing = fac[["smb", "hml", "rmw", "cma"]].isna().any(axis=1)
out5 = fac[["market_excess", "smb", "hml", "rmw", "cma", "rf"]].reset_index()
out3 = fac[["market_excess", "smb_ff3", "hml", "rf"]].rename(columns={"smb_ff3": "smb"}).reset_index()
out5.to_csv(OUT / "factors.csv", index=False)
out3.to_csv(OUT / "factors_ff3.csv", index=False)
pd.DataFrame(counts).to_csv(OUT / "ff_portfolio_counts.csv", index=False)
log = {"published_kap_values_used": PUB_USED, "kap_reports_after_formation": LATE, "sessions": int(len(fac)), "sessions_missing_factor": int(missing.sum()),
       "first": str(fac.index.min().date()), "last": str(fac.index.max().date()),
       "formations": sorted({str(x["formation"]) for x in counts}),
       "min_stocks_in_a_portfolio": int(pd.DataFrame(counts).query("sort != 'ALL'").stocks.min()),
       "factor_correlations": fac[["market_excess", "smb", "hml", "rmw", "cma"]].corr().round(3).to_dict()}
(OUT / "ff_build_log.json").write_text(json.dumps(log, indent=1, ensure_ascii=False))
print(json.dumps({k: v for k, v in log.items() if k != "factor_correlations"}, indent=1))
