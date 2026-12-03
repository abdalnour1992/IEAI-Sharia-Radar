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
# F1 (v1.1, researcher decision 03.12.2026): the model passes when accuracy does not differ between
# groups beyond sampling noise: Cochran's Q on group AUC and on group Brier score, with standard errors
# from a block bootstrap over sessions, each at 5%. The max-min AUC gap is still reported, against the
# 0.05 reference, but no longer decides alone: in the development run its sampling noise alone was 0.14.
F1_ALPHA = 0.05
F1_BOOT_REPS = 200
F1_BLOCK = 20
F1_SEED = 20261203
# An AUC on a handful of events is sampling noise, not (un)fairness: F1 compares only groups with at
# least this many events AND non-events; the groups left out are reported by name.
F1_MIN_CLASS_ROWS = 100


def _auc(y, p):
    from sklearn.metrics import roc_auc_score
    return roc_auc_score(y, p) if 0 < y.sum() < len(y) else np.nan


def f1_heterogeneity(model_rows, min_class_rows=F1_MIN_CLASS_ROWS, reps=F1_BOOT_REPS, block=F1_BLOCK, seed=F1_SEED):
    """F1: does the model's accuracy differ between sectors, or between size groups, beyond noise?

    model_rows: target_event, probability, sector, size_group, and date (blocks of `block` sessions are
    resampled; without a date column rows are resampled one by one). Groups need at least
    `min_class_rows` events and non-events; the others are reported by name."""
    from scipy.stats import chi2
    rows = model_rows.reset_index(drop=True)
    rng = np.random.default_rng(seed)
    if "date" in rows:
        dates = np.sort(rows.date.unique())
        idx_of = rows.groupby("date").indices
        nblocks = max(1, len(dates) // block)
        def draw():
            starts = rng.integers(0, max(1, len(dates) - block + 1), size=nblocks)
            return np.concatenate([idx_of[d] for s0 in starts for d in dates[s0:s0 + block]])
    else:
        def draw():
            return rng.integers(0, len(rows), size=len(rows))
    samples = [draw() for _ in range(reps)]
    groups, skipped, tests = {}, [], {}
    for col in ("sector", "size_group"):
        kept = []
        for group, g in rows.groupby(col):
            counts = g.target_event.value_counts()
            if counts.get(1, 0) >= min_class_rows and counts.get(0, 0) >= min_class_rows:
                kept.append(group)
            else:
                skipped.append(f"{col}={group}")
        if len(kept) < 2:
            continue
        y, p, g = rows.target_event.to_numpy(), rows.probability.to_numpy(), rows[col].to_numpy()
        est = {k: (_auc(y[g == k], p[g == k]), float(np.mean((p[g == k] - y[g == k]) ** 2))) for k in kept}
        boot = {k: [] for k in kept}
        for ix in samples:
            yy, pp, gg = y[ix], p[ix], g[ix]
            for k in kept:
                m = gg == k
                boot[k].append((_auc(yy[m], pp[m]), float(np.mean((pp[m] - yy[m]) ** 2)) if m.any() else np.nan))
        result = {}
        for j, metric in enumerate(("auc", "brier")):
            x = np.array([est[k][j] for k in kept])
            se = np.array([np.nanstd([b[j] for b in boot[k]], ddof=1) for k in kept])
            w = 1 / se ** 2
            q = float(np.sum(w * (x - np.sum(w * x) / np.sum(w)) ** 2))
            result[metric] = {"Q": round(q, 3), "df": len(kept) - 1, "p_value": round(float(chi2.sf(q, len(kept) - 1)), 4)}
        tests[col] = result
        for k in kept:
            groups[f"{col}={k}"] = round(est[k][0], 4)
    aucs = list(groups.values())
    gap = max(aucs) - min(aucs) if len(aucs) >= 2 else np.nan
    ps = [t[m]["p_value"] for t in tests.values() for m in ("auc", "brier")]
    return {"value": gap, "reference_gap": FAIRNESS_THRESHOLDS["auc_gap"],
            "pass": bool(min(ps) >= F1_ALPHA) if ps else None,
            "criterion": "Cochran Q on group AUC and Brier (block-bootstrap SE) not significant at 5%",
            "tests": tests, "groups": groups, "groups_too_small": skipped}


F1_MIN_GROUP_ROWS = 200     # regression F1: a group needs at least this many forecasts (cf. 100 + 100 above)


def _block_sampler(rows, reps, block, seed):
    rng = np.random.default_rng(seed)
    if "date" in rows:
        dates = np.sort(rows.date.unique())
        idx_of = rows.groupby("date").indices
        nblocks = max(1, len(dates) // block)
        def draw():
            starts = rng.integers(0, max(1, len(dates) - block + 1), size=nblocks)
            return np.concatenate([idx_of[d] for s0 in starts for d in dates[s0:s0 + block]])
    else:
        def draw():
            return rng.integers(0, len(rows), size=len(rows))
    return [draw() for _ in range(reps)]


def f1_regression_heterogeneity(model_rows, min_rows=F1_MIN_GROUP_ROWS, reps=F1_BOOT_REPS, block=F1_BLOCK, seed=F1_SEED):
    """F1 for the downside-volatility forecaster (docs/ML_RISK_SPEC.md): does the model's skill or its
    bias differ between sectors, or between size groups, beyond noise?

    model_rows: date, actual, predicted, naive (all on the log scale), sector, size_group.
    skill = 1 - SSE(model) / SSE(naive) within the group; bias = mean(predicted - actual).
    Cochran Q with block-bootstrap standard errors (blocks of `block` sessions), 5% level."""
    from scipy.stats import chi2
    rows = model_rows.reset_index(drop=True)
    samples = _block_sampler(rows, reps, block, seed)
    a, f, n = rows.actual.to_numpy(), rows.predicted.to_numpy(), rows.naive.to_numpy()

    def stats(ix):
        em, en = f[ix] - a[ix], n[ix] - a[ix]
        if len(ix) == 0 or not np.sum(en ** 2) > 0:
            return np.nan, np.nan
        return 1 - np.sum(em ** 2) / np.sum(en ** 2), float(np.mean(em))

    groups, skipped, tests = {}, [], {}
    for col in ("sector", "size_group"):
        g = rows[col].to_numpy()
        kept = []
        for k, size in rows.groupby(col).size().items():
            (kept if size >= min_rows else skipped).append(k if size >= min_rows else f"{col}={k}")
        if len(kept) < 2:
            continue
        est = {k: stats(np.flatnonzero(g == k)) for k in kept}
        boot = {k: [] for k in kept}
        for ix in samples:
            gg = g[ix]
            for k in kept:
                boot[k].append(stats(ix[gg == k]))
        result = {}
        for j, metric in enumerate(("skill", "bias")):
            x = np.array([est[k][j] for k in kept])
            se = np.array([np.nanstd([b[j] for b in boot[k]], ddof=1) for k in kept])
            w = 1 / se ** 2
            q = float(np.sum(w * (x - np.sum(w * x) / np.sum(w)) ** 2))
            result[metric] = {"Q": round(q, 3), "df": len(kept) - 1, "p_value": round(float(chi2.sf(q, len(kept) - 1)), 4)}
        tests[col] = result
        for k in kept:
            groups[f"{col}={k}"] = {"skill": round(float(est[k][0]), 4), "bias": round(float(est[k][1]), 4),
                                    "rows": int((g == k).sum())}
    ps = [t[m]["p_value"] for t in tests.values() for m in ("skill", "bias")]
    skills = [v["skill"] for v in groups.values()]
    return {"value": max(skills) - min(skills) if len(skills) >= 2 else np.nan,
            "pass": bool(min(ps) >= F1_ALPHA) if ps else None,
            "criterion": "Cochran Q on group skill (R2 vs naive) and bias (mean log error), block-bootstrap SE, not significant at 5%",
            "tests": tests, "groups": groups, "groups_too_small": skipped}


def fairness_audit(model_rows, portfolio_weights, universe, min_class_rows=F1_MIN_CLASS_ROWS):
    """D4 algorithmic-fairness audit (mandatory; thresholds fixed in IEACS_SPEC.md).

    model_rows        target_event, probability, sector, size_group  (validation predictions)
    portfolio_weights date, symbol, weight
    universe          date, symbol, sector, market_cap  (eligible set the portfolio chooses from)
    Returns a dict with each test's statistic and pass/fail.
    """
    if "target_event" in model_rows:
        out = {"F1_auc_gap": f1_heterogeneity(model_rows, min_class_rows)}
    else:
        out = {"F1_skill_bias": f1_regression_heterogeneity(model_rows)}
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
