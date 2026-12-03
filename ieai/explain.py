"""Option B of docs/ML_RISK_SPEC.md: what do the IEACS indicators say about a stock's later risk?

Explanatory only: nothing here feeds a portfolio decision, the index or its weights. Results are
associations, not causal effects. Run once, in the final run; the development period and the test
period are reported separately.

Within each period P the sessions are split in time: a random-forest regressor (frozen settings) is
fitted on the first half of P, using only labels that matured before the second half begins, and is
evaluated on the second half (out of sample). On that second half the module reports
  1) permutation importance of each of the nine indicators and of each dimension (its three
     indicators permuted together), as the fall in R2;
  2) partial dependence of the forecast on each indicator (deciles of its values), grouped by dimension;
and on all of P
  3) the daily Spearman correlation between IEACS and the realised next-20-session downside
     volatility, averaged over days, with a Newey-West standard error (lags = horizon - 1, because
     consecutive targets overlap).
"""
import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import r2_score
from .ieacs import INDICATORS

INDICATOR_COLUMNS = [c for cols in INDICATORS.values() for c in cols]
PERMUTATION_REPEATS = 10
MIN_ROWS = 300


def _newey_west_mean(x, lags):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 3:
        return np.nan, np.nan, n
    u = x - x.mean()
    var = u @ u / n
    for lag in range(1, min(lags, n - 1) + 1):
        var += 2 * (1 - lag / (lags + 1)) * (u[lag:] @ u[:-lag]) / n
    return float(x.mean()), float(np.sqrt(var / n)), n


def daily_spearman(rows, horizon):
    r = rows[["date", "IEACS", "forward_downside_vol"]].dropna()
    by_day = r.groupby("date").apply(
        lambda g: g.IEACS.rank().corr(g.forward_downside_vol.rank()) if len(g) >= 10 else np.nan,
        include_groups=False)
    mean, se, n = _newey_west_mean(by_day.to_numpy(), horizon - 1)
    t = mean / se if se and np.isfinite(se) and se > 0 else np.nan
    return {"mean_daily_spearman": mean, "newey_west_se": se, "t": t,
            "p_two_sided": float(2 * norm.sf(abs(t))) if np.isfinite(t) else None, "days": n}


def _period(rows, protocol, name):
    out = {"period": name, "rows": int(len(rows)),
           "spearman_ieacs_vs_next_downside_vol": daily_spearman(rows, protocol.horizon)}
    data = rows.dropna(subset=INDICATOR_COLUMNS + ["forward_downside_vol"])
    data = data[np.isfinite(data[INDICATOR_COLUMNS]).all(axis=1)]
    dates = np.sort(data.date.unique())
    out["complete_indicator_rows"] = int(len(data))
    if len(dates) < 4:
        out["forest"] = {"status": "not_run", "reason": "too few sessions"}
        return out
    split = pd.Timestamp(dates[len(dates) // 2])
    train = data[(data.date < split) & (data.label_end < split)]
    test = data[data.date >= split]
    if len(train) < MIN_ROWS or len(test) < MIN_ROWS:
        out["forest"] = {"status": "not_run", "reason": "too few complete rows", "train": len(train), "test": len(test)}
        return out
    forest = RandomForestRegressor(n_estimators=protocol.trees, max_depth=protocol.max_depth,
                                   min_samples_leaf=protocol.min_samples_leaf, random_state=protocol.random_state, n_jobs=1)
    forest.fit(train[INDICATOR_COLUMNS], np.log(train.forward_downside_vol + 1e-6))
    x, y = test[INDICATOR_COLUMNS].copy(), np.log(test.forward_downside_vol + 1e-6).to_numpy()
    base = r2_score(y, forest.predict(x))
    rng = np.random.default_rng(protocol.random_state)

    def drop(cols):
        losses = []
        for _ in range(PERMUTATION_REPEATS):
            xp = x.copy()
            perm = rng.permutation(len(xp))
            for c in cols:   # grouped: the same permutation for every column, as one block
                xp[c] = xp[c].to_numpy()[perm]
            losses.append(base - r2_score(y, forest.predict(xp)))
        return {"mean_r2_drop": float(np.mean(losses)), "sd": float(np.std(losses, ddof=1))}

    importance = {c: drop([c]) for c in INDICATOR_COLUMNS}
    dimension_importance = {d: drop(cols) for d, cols in INDICATORS.items()}
    partial = {}
    for dim, cols in INDICATORS.items():
        partial[dim] = {}
        for c in cols:
            grid = np.unique(np.quantile(x[c], np.linspace(0.1, 0.9, 9)))
            curve = []
            for v in grid:
                xv = x.copy()
                xv[c] = v
                curve.append({"value": float(v), "predicted_downside_vol": float(np.exp(forest.predict(xv)).mean())})
            partial[dim][c] = curve
    out["forest"] = {"status": "run", "split_date": split.isoformat(), "train_rows": int(len(train)),
                     "test_rows": int(len(test)), "out_of_sample_r2": float(base),
                     "permutation_importance": importance, "dimension_importance": dimension_importance,
                     "partial_dependence": partial}
    return out


def explain_ieacs(ieacs_frame, features, protocol):
    if protocol.model_target != "downside_vol":
        return {"status": "not_run", "reason": "model_target is not downside_vol"}
    holdout = pd.Timestamp(protocol.holdout_start)
    end = pd.Timestamp(protocol.study_end)
    if holdout >= end:
        # ML_RISK_SPEC.md: option B is run once, in the final run (a development protocol has no test period)
        return {"status": "not_run", "reason": "final run only: the protocol has no test period"}
    rows = ieacs_frame.merge(features[["date", "symbol", "forward_downside_vol", "label_end"]], on=["date", "symbol"], how="left")
    rows = rows[(rows.date >= pd.Timestamp(protocol.study_start)) & (rows.date <= end)]
    test = rows[rows.date >= holdout]
    if test.empty:
        # ML_RISK_SPEC.md: option B is run once, in the final run, with both periods reported
        return {"status": "not_run", "reason": "final run only: no sessions after holdout_start"}
    dev = rows[rows.date < holdout].copy()
    # development-period labels must have matured inside the development period
    dev.loc[dev.label_end >= holdout, "forward_downside_vol"] = np.nan
    return {"status": "run", "note": "associational, not causal; does not change IEACS or its weights",
            "development": _period(dev, protocol, "development"), "test": _period(test, protocol, "test")}
