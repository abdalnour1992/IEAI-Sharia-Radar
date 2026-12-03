"""IEACS stock-level indicators, dimension scores and composite score (docs/IEACS_SPEC.md).

Objective (not computed here): hifz al-mal, tested on portfolio outcomes (H0-H2).
Scored dimensions per stock and session:
  D1 gharar reduction   G1 idiosyncratic volatility, G2 expected shortfall, G3 disclosure lag
  D2 speculation control S1 official exchange measures, S2 abnormal turnover, S3 price-limit hits
  D3 market stability   M1 downside beta, M2 Amihud illiquidity, M3 free-float ratio
D4 algorithmic fairness is an audit of the model/portfolio, not a stock score (see fairness_audit).
H4 robustness only (researcher decision 03.12.2026): IEACS_D5 adds a fifth dimension, D5 leverage,
from the debt monitor's interest-bearing debt ratio (see leverage_variant). The main IEACS never uses it.

Every indicator at session t uses data up to and including t only. Rolling windows require a
complete window of valid observations; nothing is forward filled or imputed.
"""
import numpy as np
import pandas as pd

INDICATORS = {
    "D1_gharar": ["G1_idio_vol", "G2_expected_shortfall", "G3_disclosure_lag"],
    "D2_speculation": ["S1_official_measures", "S2_abnormal_turnover", "S3_limit_hits"],
    "D3_stability": ["M1_downside_beta", "M2_amihud", "M3_free_float"],
}
# +1: higher is better; -1: lower is better.
DIRECTION = {"G1_idio_vol": -1, "G2_expected_shortfall": -1, "G3_disclosure_lag": -1,
             "S1_official_measures": -1, "S2_abnormal_turnover": -1, "S3_limit_hits": -1,
             "M1_downside_beta": -1, "M2_amihud": -1, "M3_free_float": 1}
DIMENSIONS = list(INDICATORS)
MIN_INDICATORS = 2          # a dimension needs at least two of its three indicators
LIMIT_HIT = 0.095           # |daily move| counted as reaching the ±10% BIST price limit


def _full(series, window):
    """Rolling helper that demands a complete window of valid observations."""
    return series.rolling(window, min_periods=window)


def _expected_shortfall(values, tail=0.05):
    k = max(1, int(np.floor(len(values) * tail)))
    return float(-np.sort(values)[:k].mean())


def stock_indicators(prices, market_tr, shares=None, free_float=None, measures=None,
                     disclosures=None, lookback=63, long_window=252, short_window=20):
    """Raw indicator values per (date, symbol).

    prices      date, symbol, total_return_close, volume, value_traded_try
    market_tr   Series indexed by date: market total-return level (XU100 TR)
    shares      symbol, effective_from, shares_outstanding        (for S2)
    free_float  date, symbol, free_float_ratio                    (for M3)
    measures    date, symbol, gross_settlement, single_price, watchlist   (for S1; booleans)
    disclosures symbol, period_end, available_at                  (for G3; first session the report is usable)
    """
    sessions = pd.DatetimeIndex(sorted(prices.date.unique()))
    rm = market_tr.reindex(sessions).pct_change(fill_method=None)
    down = rm.where(rm < 0)
    out = []
    for symbol, frame in prices.groupby("symbol", sort=True):
        f = frame.set_index("date").reindex(sessions)
        r = f.total_return_close.pct_change(fill_method=None)
        valid = r.notna().astype(float)
        full_short = _full(valid, lookback).sum() == lookback
        full_long = _full(valid, long_window).sum() == long_window
        res = pd.DataFrame(index=sessions)
        # G1: residual volatility of r on rm over `lookback` sessions
        cov = r.rolling(lookback, min_periods=lookback).cov(rm)
        var_m = rm.rolling(lookback, min_periods=lookback).var()
        var_r = r.rolling(lookback, min_periods=lookback).var()
        res["G1_idio_vol"] = np.sqrt((var_r - cov ** 2 / var_m).clip(lower=0)).where(full_short)
        # G2: expected shortfall of the worst 5% daily returns over `long_window`
        res["G2_expected_shortfall"] = _full(r, long_window).apply(_expected_shortfall, raw=True)
        # S2: turnover(short)/turnover(long), shares as of each session (point in time)
        if shares is not None and len(shares):
            sh = shares[shares.symbol == symbol].sort_values("effective_from")
            so = sh.set_index("effective_from").shares_outstanding
            so = so[~so.index.duplicated(keep="last")].reindex(sessions.union(so.index)).ffill().reindex(sessions)
            turnover = f.volume / so
            res["S2_abnormal_turnover"] = _full(turnover, short_window).mean() / _full(turnover, long_window).mean()
        # S3: share of sessions reaching the price limit
        res["S3_limit_hits"] = _full((r.abs() >= LIMIT_HIT).astype(float).where(r.notna()), lookback).mean()
        # M1: downside beta over `long_window` sessions (market-down days only)
        rd = r.where(down.notna())
        n = _full(valid, long_window).sum().where(full_long)
        pair = rd.notna() & down.notna()
        x, y = down.where(pair), rd.where(pair)
        cnt = pair.astype(float).rolling(long_window).sum()
        sx, sy = x.fillna(0).rolling(long_window).sum(), y.fillna(0).rolling(long_window).sum()
        sxy, sxx = (x * y).fillna(0).rolling(long_window).sum(), (x * x).fillna(0).rolling(long_window).sum()
        res["M1_downside_beta"] = ((sxy - sx * sy / cnt) / (sxx - sx ** 2 / cnt)).where(n.notna() & (cnt >= 20))
        # M2: Amihud illiquidity over `lookback` sessions
        value = f.value_traded_try.where(f.value_traded_try > 0)
        res["M2_amihud"] = _full(r.abs() / value, lookback).mean()
        res["symbol"] = symbol
        out.append(res)
    panel = pd.concat(out).rename_axis("date").reset_index()
    # Inputs that are already daily, point-in-time facts
    if measures is not None and len(measures):
        m = measures.copy()
        m["any_measure"] = (m[["gross_settlement", "single_price", "watchlist"]].astype(bool)).any(axis=1).astype(float)
        wide = m.pivot(index="date", columns="symbol", values="any_measure").reindex(sessions)
        traded = prices.pivot(index="date", columns="symbol", values="total_return_close").reindex(sessions).notna()
        wide = wide.where(traded)
        s1 = wide.rolling(lookback, min_periods=lookback).mean().stack(future_stack=True).rename("S1_official_measures")
        panel = panel.merge(s1.rename_axis(["date", "symbol"]).reset_index(), on=["date", "symbol"], how="left")
    if free_float is not None and len(free_float):
        panel = panel.merge(free_float[["date", "symbol", "free_float_ratio"]].rename(
            columns={"free_float_ratio": "M3_free_float"}), on=["date", "symbol"], how="left")
    if disclosures is not None and len(disclosures):
        d = disclosures.dropna(subset=["available_at", "period_end"]).copy()
        d["available_at"] = pd.to_datetime(d.available_at)
        d["lag"] = (d.available_at - pd.to_datetime(d.period_end)).dt.days.astype(float)
        d = d.sort_values("available_at")
        panel = pd.merge_asof(panel.sort_values("date"), d[["available_at", "symbol", "lag"]].rename(
            columns={"available_at": "date", "lag": "G3_disclosure_lag"}), on="date", by="symbol",
            direction="backward")
    for col in DIRECTION:
        if col not in panel:
            panel[col] = np.nan
    return panel.sort_values(["date", "symbol"]).reset_index(drop=True)


def ieacs_scores(indicators, universe=None):
    """Percentile ranks (higher = better), dimension scores and the IEACS composite.

    universe: optional DataFrame date, symbol of the stocks ranked on each date (e.g. eligible
    index members). Ranks are cross-sectional within that set; outside it nothing is scored.
    """
    p = indicators.copy()
    if universe is not None:
        p = p.merge(universe[["date", "symbol"]].drop_duplicates(), on=["date", "symbol"], how="inner")
    for col, sign in DIRECTION.items():
        # rank/n in (0, 100]: the best stock gets 100, nobody gets 0 (keeps the geometric mean defined)
        p[f"rank_{col}"] = (sign * p[col]).groupby(p.date).rank(method="average", pct=True) * 100
    for dim, cols in INDICATORS.items():
        ranks = p[[f"rank_{c}" for c in cols]]
        p[dim] = ranks.mean(axis=1).where(ranks.notna().sum(axis=1) >= MIN_INDICATORS)
    dims = p[DIMENSIONS]
    # Non-compensatory composite (researcher decision 01.12.2026); arithmetic kept for robustness.
    p["IEACS"] = np.exp(np.log(dims).mean(axis=1)).where(dims.notna().all(axis=1))
    p["IEACS_arithmetic"] = dims.mean(axis=1).where(dims.notna().all(axis=1))
    return p


LEVERAGE_INDICATOR = "L1_interest_debt_ratio"   # debt monitor: interest-bearing debt / max(total assets, market value)


def leverage_variant(ranked, monitor_frame):
    """H4 robustness variant: IEACS_D5 = geometric mean of D1, D2, D3 and D5 leverage.

    D5 is the percentile rank (lower debt = higher score) of the point-in-time interest-bearing debt
    ratio of the debt monitor, ranked within the same eligible, tradable set as the main IEACS.
    A stock without a debt ratio that day gets no IEACS_D5 (nothing imputed)."""
    m = monitor_frame[["date", "symbol", "debt_ratio"]].rename(columns={"debt_ratio": LEVERAGE_INDICATOR})
    p = ranked[["date", "symbol"] + DIMENSIONS].merge(m, on=["date", "symbol"], how="left")
    p["D5_leverage"] = (-p[LEVERAGE_INDICATOR]).groupby(p.date).rank(method="average", pct=True) * 100
    dims = p[DIMENSIONS + ["D5_leverage"]]
    p["IEACS_D5"] = np.exp(np.log(dims).mean(axis=1)).where(dims.notna().all(axis=1))
    return p[["date", "symbol", LEVERAGE_INDICATOR, "D5_leverage", "IEACS_D5"]]


FAIRNESS_THRESHOLDS = {"auc_gap": 0.05, "size_tilt_sd": 0.5, "sector_tilt_pp": 15.0}
# An AUC on a handful of events is sampling noise, not (un)fairness: F1 compares only groups with at
# least this many events AND non-events; the groups left out are reported by name.
F1_MIN_CLASS_ROWS = 100


def fairness_audit(model_rows, portfolio_weights, universe, min_class_rows=F1_MIN_CLASS_ROWS):
    """D4 algorithmic-fairness audit (mandatory; thresholds fixed in IEACS_SPEC.md).

    model_rows        target_event, probability, sector, size_group  (validation predictions)
    portfolio_weights date, symbol, weight
    universe          date, symbol, sector, market_cap  (eligible set the portfolio chooses from)
    Returns a dict with each test's statistic and pass/fail.
    """
    from sklearn.metrics import roc_auc_score
    out = {}
    aucs, skipped = {}, []
    for col in ("sector", "size_group"):
        for group, g in model_rows.groupby(col):
            counts = g.target_event.value_counts()
            if counts.get(1, 0) >= min_class_rows and counts.get(0, 0) >= min_class_rows:
                aucs[(col, group)] = roc_auc_score(g.target_event, g.probability)
            else:
                skipped.append(f"{col}={group}")
    gap = max(aucs.values()) - min(aucs.values()) if len(aucs) >= 2 else np.nan
    out["F1_auc_gap"] = {"value": gap, "pass": bool(gap <= FAIRNESS_THRESHOLDS["auc_gap"]) if np.isfinite(gap) else None,
                         "groups": {f"{k[0]}={k[1]}": round(v, 4) for k, v in aucs.items()},
                         "groups_too_small": skipped}
    pw_ = portfolio_weights[portfolio_weights.weight > 0].copy()
    # audit the composition of the equity sleeve: cash held by AEWS is not a sector or size bet
    pw_["weight"] = pw_.weight / pw_.groupby("date").weight.transform("sum")
    merged = pw_.merge(universe, on=["date", "symbol"], how="left")
    u = universe.assign(log_cap=np.log(universe.market_cap))
    port_cap = merged.assign(log_cap=np.log(merged.market_cap)).groupby("date").apply(
        lambda g: np.average(g.log_cap, weights=g.weight), include_groups=False)
    # The reference is the market-cap-weighted universe, as in F3: a portfolio built on market-cap
    # weights is compared with the same weighting of the eligible set, so F2 measures the tilt that
    # IEACS adds, not the weighting itself (v1.1, researcher decision 03.12.2026).
    uni = u.groupby("date").apply(lambda g: pd.Series({"mean": np.average(g.log_cap, weights=g.market_cap),
                                                         "std": g.log_cap.std()}), include_groups=False)
    tilt = ((port_cap - uni["mean"]) / uni["std"]).abs().mean()
    out["F2_size_tilt_sd"] = {"value": float(tilt), "pass": bool(tilt <= FAIRNESS_THRESHOLDS["size_tilt_sd"])}
    pw = merged.groupby(["date", "sector"]).weight.sum() * 100
    uw = universe.groupby(["date", "sector"]).market_cap.sum()
    uw = uw / uw.groupby(level=0).transform("sum") * 100
    diff = (pw.reindex(uw.index.union(pw.index), fill_value=0) - uw.reindex(uw.index.union(pw.index), fill_value=0)).abs()
    worst = float(diff.groupby(level=0).max().mean())
    out["F3_sector_tilt_pp"] = {"value": worst, "pass": bool(worst <= FAIRNESS_THRESHOLDS["sector_tilt_pp"])}
    out["passed"] = all(v["pass"] for v in out.values() if isinstance(v, dict) and v.get("pass") is not None)
    return out
