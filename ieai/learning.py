"""Date-grouped, purged walk-forward learning with a frozen final holdout."""
from dataclasses import dataclass
from hashlib import sha256
import json
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from .features import FEATURES as RAW_FEATURES, model_features


class TrainingUnavailable(ValueError):
    pass


def logit(values):
    p = np.clip(values, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p)).reshape(-1, 1)


def calibration_design(raw, sectors=None, levels=None):
    """Calibrator inputs: the forest's logit, plus one indicator per sector when calibrating by sector
    (a sector unseen in the calibration window gets no indicator: the pooled intercept)."""
    x = logit(raw)
    if levels is None:
        return x
    dummies = np.column_stack([(np.asarray(sectors) == level).astype(float) for level in levels]) if levels else np.empty((len(x), 0))
    return np.hstack([x, dummies])


@dataclass
class RiskModel:
    forest: object
    calibrator: object
    audit: dict
    columns: list
    sector_levels: list = None      # None: pooled calibration; a list: calibration by sector (v1.1)

    def predict(self, features):
        raw = self.forest.predict_proba(features[self.columns])[:, 1]
        sectors = features["sector"].to_numpy() if self.sector_levels is not None else None
        return self.calibrator.predict_proba(calibration_design(raw, sectors, self.sector_levels))[:, 1]


def fit_at(panel, decision_date, protocol):
    date = pd.Timestamp(decision_date)
    FEATURES = model_features(protocol)
    finite = np.isfinite(panel[FEATURES]).all(axis=1)
    history = panel[finite & panel.eligible & panel.target_event.notna()
                    & (panel.date >= pd.Timestamp(protocol.study_start))
                    & (panel.date < date) & (panel.label_end < date)].copy()
    history = history.sort_values(["date", "symbol"])
    dates = sorted(history.date.unique())
    if len(dates) < protocol.minimum_training_dates + protocol.calibration_dates + protocol.horizon:
        raise TrainingUnavailable("Insufficient matured, date-grouped history")
    calibration_start = pd.Timestamp(dates[-protocol.calibration_dates])
    # Labels in training must mature before the calibration decision window starts.
    training = history[history.label_end < calibration_start]
    calibration = history[history.date >= calibration_start]
    if len(training) < protocol.minimum_training_rows or training.date.nunique() < protocol.minimum_training_dates:
        raise TrainingUnavailable("Insufficient training rows after purging")
    if training.target_event.nunique() != 2 or calibration.target_event.nunique() != 2:
        raise TrainingUnavailable("Both event classes are required in training and calibration")
    forest = RandomForestClassifier(
        n_estimators=protocol.trees, max_depth=protocol.max_depth,
        min_samples_leaf=protocol.min_samples_leaf, random_state=protocol.random_state,
        n_jobs=1,
    )
    forest.fit(training[FEATURES], training.target_event.astype(int))
    raw = forest.predict_proba(calibration[FEATURES])[:, 1]
    calibrator = LogisticRegression(random_state=protocol.random_state, C=1.0)
    # By sector (v1.1, researcher decision 03.12.2026): within-sector ranking of the inputs removes the
    # sectors' different loss rates from the forest, so the calibrator restores them, learnt from the
    # calibration window only (D4 remedy for the Brier part of F1).
    levels = sorted(calibration.sector.dropna().unique()) if protocol.calibration == "sector" else None
    sectors = calibration.sector.to_numpy() if levels is not None else None
    calibrator.fit(calibration_design(raw, sectors, levels), calibration.target_event.astype(int))
    fingerprint = sha256((training[["date", "symbol", *FEATURES, "target_event"]].to_csv(index=False)
                          + calibration[["date", "symbol", *FEATURES, "target_event"]].to_csv(index=False)
                          + json.dumps(protocol.to_dict(), sort_keys=True)).encode()).hexdigest()
    audit = {
        "decision_date": date.isoformat(), "model_id": fingerprint,
        "training_rows": len(training), "calibration_rows": len(calibration),
        "training_feature_end": training.date.max().isoformat(),
        "training_label_end": training.label_end.max().isoformat(),
        "calibration_start": calibration_start.isoformat(),
        "calibration_label_end": calibration.label_end.max().isoformat(),
        "status": "trained_and_calibrated",
    }
    return RiskModel(forest, calibrator, audit, FEATURES, levels)


@dataclass
class RiskForecaster:
    """Downside-volatility forecaster (docs/ML_RISK_SPEC.md, option A)."""
    forest: object
    audit: dict
    columns: list
    risk_target: float

    def forecast(self, features):
        return np.exp(self.forest.predict(features[self.columns]))


def _cap_weighted_daily(frame, value):
    w = frame.market_cap.where(frame.market_cap > 0)
    ok = w.notna() & np.isfinite(frame[value])
    g = frame[ok].assign(_wv=w[ok] * frame.loc[ok, value], _w=w[ok]).groupby("date")
    return g._wv.sum() / g._w.sum()


def fit_risk_at(panel, decision_date, protocol):
    date = pd.Timestamp(decision_date)
    cols = model_features(protocol)
    finite = np.isfinite(panel[cols]).all(axis=1) & np.isfinite(panel.forward_downside_vol)
    history = panel[finite & panel.eligible & (panel.date >= pd.Timestamp(protocol.study_start))
                    & (panel.date < date) & (panel.label_end < date)].sort_values(["date", "symbol"])
    if history.date.nunique() < protocol.minimum_training_dates or len(history) < protocol.minimum_training_rows:
        raise TrainingUnavailable("Insufficient matured, date-grouped history")
    forest = RandomForestRegressor(n_estimators=protocol.trees, max_depth=protocol.max_depth,
                                   min_samples_leaf=protocol.min_samples_leaf, random_state=protocol.random_state, n_jobs=1)
    forest.fit(history[cols], np.log(history.forward_downside_vol + 1e-6))
    # risk target: median over the training period of the cap-weighted forecast risk of the eligible set
    fitted = history.assign(_f=np.exp(forest.predict(history[cols])))
    target = float(_cap_weighted_daily(fitted, "_f").median())
    fingerprint = sha256((history[["date", "symbol", *cols, "forward_downside_vol"]].to_csv(index=False)
                          + json.dumps(protocol.to_dict(), sort_keys=True)).encode()).hexdigest()
    audit = {"decision_date": date.isoformat(), "model_id": fingerprint, "training_rows": len(history),
             "training_feature_end": history.date.max().isoformat(),
             "training_label_end": history.label_end.max().isoformat(),
             "risk_target": target, "status": "trained_regression"}
    return RiskForecaster(forest, audit, cols, target)


def walk_forward(panel, protocol):
    if protocol.model_target == "downside_vol":
        return walk_forward_risk(panel, protocol)
    return walk_forward_events(panel, protocol)


def walk_forward_risk(panel, protocol):
    """Option A: forecast downside volatility; score = 100 x (1 - cross-sectional percentile of the forecast)."""
    dates = sorted(panel.loc[(panel.date >= pd.Timestamp(protocol.evaluation_start))
                             & (panel.date <= pd.Timestamp(protocol.study_end)), "date"].unique())
    model, audit, out = None, [], []
    last_fit_index = -protocol.refit_sessions
    holdout = pd.Timestamp(protocol.holdout_start)
    for i, value in enumerate(dates):
        date = pd.Timestamp(value)
        if date < holdout and (model is None or i - last_fit_index >= protocol.refit_sessions):
            try:
                model = fit_risk_at(panel, date, protocol)
                last_fit_index = i
                audit.append(model.audit.copy())
            except TrainingUnavailable as exc:
                audit.append({"decision_date": date.isoformat(), "status": "training_unavailable", "reason": str(exc)})
        rows = panel[panel.date == date].copy()
        rows["event_probability"] = np.nan
        rows["predicted_downside_vol"] = np.nan
        rows["risk_target"] = np.nan
        rows["score"] = np.nan
        rows["model_id"] = ""
        rows["holdout"] = date >= holdout
        if model is not None and not (protocol.risk_model == "excluded" and date >= holdout):
            valid = rows.eligible & np.isfinite(rows[model.columns]).all(axis=1)
            if valid.any():
                f = model.forecast(rows.loc[valid])
                rows.loc[valid, "predicted_downside_vol"] = f
                rows.loc[valid, "score"] = 100 * (1 - pd.Series(f, index=rows.index[valid]).rank(pct=True))
                rows.loc[valid, "risk_target"] = model.risk_target
                rows.loc[valid, "model_id"] = model.audit["model_id"]
        out.append(rows)
    if not out:
        raise TrainingUnavailable("No evaluation sessions in the dataset")
    result = pd.concat(out, ignore_index=True)
    if not result.score.notna().any():
        raise TrainingUnavailable("No valid risk model: insufficient matured history")
    return result, pd.DataFrame(audit)


def risk_forecast_metrics(scores, lags=20):
    """Success criterion (ML_RISK_SPEC.md): out-of-sample R2 against the naive forecast (trailing
    downside volatility) on the log scale, and a one-sided Diebold-Mariano test (HAC) on the daily
    cross-sectional mean loss differential."""
    from scipy.stats import t as student_t
    out = []
    for name, rows in scores.groupby("holdout"):
        r = rows[rows.predicted_downside_vol.notna() & np.isfinite(rows.forward_downside_vol)
                 & np.isfinite(rows.downside_volatility) & (rows.downside_volatility > 0)]
        rec = {"sample": "frozen_holdout" if name else "walk_forward", "observations": len(r)}
        if len(r) >= 30:
            actual = np.log(r.forward_downside_vol + 1e-6)
            e_m = np.log(r.predicted_downside_vol + 1e-6) - actual
            e_n = np.log(r.downside_volatility + 1e-6) - actual
            d = (e_m ** 2 - e_n ** 2).groupby(r.date).mean()
            n = len(d)
            u = (d - d.mean()).to_numpy()
            var = u @ u / n
            for lag in range(1, min(lags, n - 1) + 1):
                var += 2 * (1 - lag / (lags + 1)) * (u[lag:] @ u[:-lag]) / n
            tstat = float(d.mean() / np.sqrt(var / n)) if var > 0 else np.nan
            rec.update(r2_oos_vs_naive=float(1 - (e_m ** 2).sum() / (e_n ** 2).sum()),
                       rmse_log_model=float(np.sqrt((e_m ** 2).mean())), rmse_log_naive=float(np.sqrt((e_n ** 2).mean())),
                       dm_mean_loss_differential=float(d.mean()), dm_t=tstat, dm_sessions=n,
                       dm_p_one_sided=float(student_t.cdf(tstat, df=n - 1)) if np.isfinite(tstat) else None)
            rec["success"] = bool(rec["r2_oos_vs_naive"] > 0 and rec["dm_p_one_sided"] is not None and rec["dm_p_one_sided"] < .05)
        out.append(rec)
    return out


def walk_forward_events(panel, protocol):
    dates = sorted(panel.loc[(panel.date >= pd.Timestamp(protocol.evaluation_start))
                             & (panel.date <= pd.Timestamp(protocol.study_end)), "date"].unique())
    model, audit, scores = None, [], []
    last_fit_index = -protocol.refit_sessions
    holdout = pd.Timestamp(protocol.holdout_start)
    for i, value in enumerate(dates):
        date = pd.Timestamp(value)
        if date < holdout and (model is None or i - last_fit_index >= protocol.refit_sessions):
            try:
                model = fit_at(panel, date, protocol)
                last_fit_index = i
                audit.append(model.audit.copy())
            except TrainingUnavailable as exc:
                audit.append({"decision_date": date.isoformat(), "status": "training_unavailable", "reason": str(exc)})
        rows = panel[panel.date == date].copy()
        rows["event_probability"] = np.nan
        rows["score"] = np.nan
        rows["model_id"] = ""
        rows["holdout"] = date >= holdout
        if model is not None:
            valid = rows.eligible & np.isfinite(rows[model.columns]).all(axis=1)
            if valid.any():
                probability = model.predict(rows.loc[valid])
                rows.loc[valid, "event_probability"] = probability
                rows.loc[valid, "score"] = 100 * (1 - probability)
                rows.loc[valid, "model_id"] = model.audit["model_id"]
        scores.append(rows)
    if not scores:
        raise TrainingUnavailable("No evaluation sessions in the dataset")
    result = pd.concat(scores, ignore_index=True)
    if not result.score.notna().any():
        raise TrainingUnavailable("No valid model. Supply sufficient historical observations and both loss-event classes")
    return result, pd.DataFrame(audit)


def forecast_metrics(scores):
    outcomes = []
    for name, rows in scores.groupby("holdout"):
        valid = rows.event_probability.notna() & rows.target_event.notna()
        evaluated = rows[valid]
        record = {"sample": "frozen_holdout" if name else "walk_forward",
                  "observations": len(evaluated), "events": int(evaluated.target_event.sum()),
                  "scored_observations": int(rows.event_probability.notna().sum())}
        if len(evaluated):
            y, p = evaluated.target_event.astype(int), evaluated.event_probability
            record.update(brier_score=float(brier_score_loss(y, p)),
                          log_loss=float(log_loss(y, p, labels=[0, 1])),
                          prevalence=float(y.mean()),
                          roc_auc=float(roc_auc_score(y, p)) if y.nunique() == 2 else None)
        outcomes.append(record)
    return outcomes
