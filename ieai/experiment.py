from datetime import datetime, timezone
from io import BytesIO
import importlib.metadata
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import numpy as np
import pandas as pd
from . import __version__
from .backtest import IEACS_STRATEGIES, MODEL_STRATEGIES, MONITOR_STRATEGIES, ROBUSTNESS_STRATEGIES, STRATEGIES, performance, simulate
from .debt_monitor import monitor as debt_monitor
from .sharia_filter import activity_screen, sharia_status
from .ieacs import DIMENSIONS, DIRECTION, fairness_audit, ieacs_scores, leverage_variant, stock_indicators
from .data import DataError
from .econometrics import factor_models, panel_model
from .features import feature_panel, sector_ranks
from .explain import explain_ieacs
from .learning import forecast_metrics, risk_forecast_metrics, walk_forward
from .screening import screening_panel


def clean_json(value):
    if isinstance(value, dict):
        return {str(k): clean_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_json(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    return value


def real_return(daily, cpi, protocol):
    """Total and annualised real (CPI-deflated) return of a NAV series; None without full CPI coverage."""
    d = daily.sort_values("date")
    if len(d) < 2:
        return None
    inflation = pd.merge_asof(d, cpi.sort_values("date"), on="date", direction="backward")
    if inflation.cpi.isna().any():
        return None
    nominal = float(d.nav.iloc[-1] / d.nav.iloc[0])
    price_level = float(inflation.cpi.iloc[-1] / inflation.cpi.iloc[0])
    years = (len(d) - 1) / protocol.annual_sessions
    real = nominal / price_level
    return {"nominal_total_return": nominal - 1, "cpi_change": price_level - 1, "real_total_return": real - 1,
            "real_cagr": real ** (1 / years) - 1 if years > 0 else None,
            "purchasing_power_preserved": bool(real >= 1)}


def ieacs_layer(dataset, features):
    """IEACS dimension scores ranked within the eligible, tradable set of each session."""
    bench = dataset.get("benchmarks.csv")
    market = bench[(bench.benchmark == "BIST_100") & (bench.kind == "total_return")] if not bench.empty else bench
    if market.empty:
        return {"status": "not_computed", "reason": "BIST_100 total-return benchmark missing"}, None
    prices = dataset.get("prices.csv")
    shares = dataset.get("shares.csv")
    # a share count is usable from the later of its availability and effective dates
    shares = shares.assign(effective_from=shares[["available_at", "effective_from"]].max(axis=1))
    indicators = stock_indicators(prices, market.set_index("date").level, shares, dataset.get("free_float.csv"),
                                  dataset.get("market_measures.csv"), dataset.get("disclosures.csv"))
    tradable = prices.loc[prices.is_tradable, ["date", "symbol"]]
    universe = features.loc[features.eligible, ["date", "symbol"]].merge(tradable, on=["date", "symbol"])
    ranked = ieacs_scores(indicators, universe)
    cols = ["date", "symbol", "IEACS", "IEACS_arithmetic"] + DIMENSIONS
    info = {"status": "computed", "ranked_rows": int(len(ranked)),
            "coverage": {c: round(float(ranked[c].notna().mean()), 4) for c in DIMENSIONS + ["IEACS"]} if len(ranked) else {},
            "inputs_present": {n: not dataset.get(n).empty for n in ("free_float.csv", "market_measures.csv", "disclosures.csv")}}
    return info, ranked[cols + list(DIRECTION)]


def fairness_layer(dataset, scores, features, tests, protocol):
    """D4 audit on everything before the frozen holdout (model predictions and the IEACS portfolio)."""
    sectors = dataset.get("sectors.csv")
    audited = "ieacs_static" if protocol.risk_model == "excluded" else "ieacs_adaptive"
    if sectors.empty or audited not in tests:
        return {"status": "not_run", "reason": "sectors.csv or IEACS portfolio unavailable"}
    holdout = pd.Timestamp(protocol.holdout_start)
    sector = sectors.set_index("symbol").analysis_sector
    # F1 on the stocks the model is used for: eligible ones only (v1.1, researcher decision 03.12.2026)
    if protocol.model_target == "downside_vol":
        pre = scores[(scores.date < holdout) & scores.eligible & scores.predicted_downside_vol.notna()
                     & np.isfinite(scores.forward_downside_vol) & (scores.downside_volatility > 0)].copy()
        pre["actual"] = np.log(pre.forward_downside_vol + 1e-6)
        pre["predicted"] = np.log(pre.predicted_downside_vol + 1e-6)
        pre["naive"] = np.log(pre.downside_volatility + 1e-6)
        pre = pre.drop(columns=["target_event"])
    else:
        pre = scores[(scores.date < holdout) & scores.eligible & scores.event_probability.notna() & scores.target_event.notna()].copy()
        pre["probability"] = pre.event_probability
    pre["sector"] = pre.symbol.map(sector)
    pre["size_group"] = pre.groupby("date").market_cap.transform(
        lambda s: pd.qcut(s.rank(method="first"), 3, labels=["small", "mid", "large"]) if s.notna().sum() >= 3 else "all")
    positions = tests[audited].positions
    positions = positions[positions.date < holdout] if len(positions) else pd.DataFrame(columns=["date", "symbol", "weight"])
    universe = features[features.eligible & (features.date < holdout) & features.market_cap.notna()][["date", "symbol", "market_cap"]]
    universe = universe.assign(sector=universe.symbol.map(sector)).dropna(subset=["sector"])
    if pre.empty or positions.empty or universe.empty:
        return {"status": "not_run", "reason": "no pre-holdout predictions or IEACS positions"}
    result = fairness_audit(pre.dropna(subset=["sector"]), positions[["date", "symbol", "weight"]], universe)
    if protocol.risk_model == "excluded":
        # F1 audits a model that is no longer used; F2 and F3 audit the model-free IEACS portfolio
        f1 = next(k for k in result if k.startswith("F1_"))
        result[f1] = {"status": "not_applicable", "reason": "risk model excluded (ML_RISK_SPEC.md)",
                      "pre_holdout_result": result[f1], "pass": None}
        result["passed"] = all(v["pass"] for v in result.values() if isinstance(v, dict) and v.get("pass") is not None)
    return {"status": "run", "period_end_exclusive": holdout, "audited_portfolio": audited, "result": result}


def run_experiment(dataset, protocol, allow_synthetic=False, progress=None):
    if dataset.manifest["dataset_kind"] == "synthetic" and not allow_synthetic:
        raise DataError("Synthetic datasets are disabled for research; explicitly opt in for software tests only")
    dataset.require_research_inputs(protocol.screening_profile)
    def stage(message):
        if progress:
            progress(message)
    stage("point_in_time_screening")
    eligibility = screening_panel(dataset, protocol)
    stage("backward_features_and_separate_forward_labels")
    features = feature_panel(dataset, eligibility, protocol)
    stage("sharia_activity_filter")
    sectors = dataset.get("sectors.csv")
    activity = activity_screen(sectors) if not sectors.empty and "sub_sector" in sectors else pd.DataFrame(
        columns=["symbol", "activity_status", "activity_category", "activity_reason_ar", "activity_reason_en"])
    prohibited = set(activity.loc[activity.activity_status == "prohibited", "symbol"])
    removed_by_activity = int((features.eligible & features.symbol.isin(prohibited)).sum())
    # TKBB §1.1: a prohibited activity is never eligible, whatever any other source says
    features["eligible"] = features.eligible & ~features.symbol.isin(prohibited)
    if protocol.feature_standardization == "sector_rank":
        # Declared D4 remedy (IEACS_SPEC.md): model inputs ranked within sector, not market-wide
        features = sector_ranks(features, sectors)
    if protocol.calibration == "sector":
        features["sector"] = features.symbol.map(sectors.set_index("symbol").analysis_sector) if not sectors.empty else np.nan
    # Labels maturing after the declared study end are not evaluated or used in training.
    outside = features.label_end > pd.Timestamp(protocol.study_end)
    features.loc[outside, ["target_event", "forward_loss", "forward_downside_vol"]] = np.nan
    stage("purged_walk_forward_and_frozen_holdout")
    scores, audits = walk_forward(features, protocol)
    start = scores.loc[scores.score.notna(), "date"].min()
    scores = scores[scores.date >= start].copy()
    stage("ieacs_dimensions")
    ieacs_info, ieacs_frame = ieacs_layer(dataset, features)
    strategies = list(STRATEGIES)
    if ieacs_frame is not None:
        scores = scores.merge(ieacs_frame[["date", "symbol", "IEACS", "IEACS_arithmetic"] + DIMENSIONS],
                              on=["date", "symbol"], how="left")
        strategies += IEACS_STRATEGIES
    stage("debt_monitor")
    monitor_frame = None
    if not dataset.get("kafif.csv").empty or not dataset.get("statements_q.csv").empty:
        shares = dataset.get("shares.csv")
        shares = shares.assign(effective_from=shares[["available_at", "effective_from"]].max(axis=1))
        monitor_frame = debt_monitor(dataset.get("prices.csv")[["date", "symbol", "close"]], shares,
                                     dataset.get("kafif.csv"), dataset.get("statements_q.csv"), dataset.get("debt_events.csv"))
        scores = scores.merge(monitor_frame[["date", "symbol", "debt_breach"]], on=["date", "symbol"], how="left")
        if ieacs_frame is not None:
            strategies += MONITOR_STRATEGIES
            # H4 robustness (researcher decision 03.12.2026): IEACS with a fifth dimension, D5 leverage
            variant = leverage_variant(ieacs_frame, monitor_frame)
            scores = scores.merge(variant, on=["date", "symbol"], how="left")
            strategies += ROBUSTNESS_STRATEGIES
            ieacs_info["h4_leverage_variant"] = {
                "status": "computed", "role": "H4 robustness only; the main IEACS has three scored dimensions",
                "coverage_of_ranked_rows": round(float(variant.IEACS_D5.notna().mean()), 4) if len(variant) else 0.0,
                "first_scored_date": variant.loc[variant.IEACS_D5.notna(), "date"].min()}
    sharia = sharia_status(features[["date", "symbol", "eligible"]], activity, monitor_frame)
    stage("next_session_execution_and_costs")
    delistings = dataset.get("delistings.csv")
    cash_returns = None
    if protocol.cash_return_source == "participation_rate":
        cash = dataset.get("cash_returns.csv")
        if cash.empty:
            raise DataError("cash_return_source=participation_rate requires cash_returns.csv")
        cash_returns = cash.set_index("date").cash_return
    if protocol.risk_model == "excluded":
        strategies = [name for name in strategies if name not in MODEL_STRATEGIES]
    tests = {name: simulate(scores, protocol, name, delistings, cash_returns) for name in strategies}
    grid = "static_eligible"          # every strategy shares the same session grid
    stage("mandatory_fairness_audit")
    fairness = fairness_layer(dataset, scores, features, tests, protocol)
    stage("ieacs_explanation")
    explanation = (explain_ieacs(ieacs_frame, features, protocol) if ieacs_frame is not None
                   else {"status": "not_run", "reason": "IEACS unavailable"})
    factors = dataset.get("factors.csv")
    ff3_factors = dataset.get("factors_ff3.csv")
    market_factors = dataset.get("market_factors.csv")
    cash_reference = factors if not factors.empty else ff3_factors if not ff3_factors.empty else market_factors
    reference = None if cash_reference.empty else cash_reference.set_index("date").rf
    metrics = {}
    for name, test in tests.items():
        metrics[name] = {"full_test": performance(test.daily, protocol, reference),
                         "frozen_holdout": performance(test.daily[test.daily.holdout], protocol, reference)}
    stage("benchmark_and_econometric_evaluation")
    benchmarks, warnings = {}, []
    expected = {"BIST_100", "BIST_PARTICIPATION_100"}
    benchmark_frame = dataset.get("benchmarks.csv")
    for name in expected:
        series = benchmark_frame[benchmark_frame.benchmark == name] if not benchmark_frame.empty else pd.DataFrame()
        if series.empty:
            warnings.append(f"Missing external benchmark: {name}")
            continue
        dates = tests[grid].daily.date
        levels = series.set_index("date").level.reindex(dates)
        if levels.isna().any():
            warnings.append(f"Incomplete external benchmark: {name}; no filling or fabricated comparison")
            continue
        benchmark_returns = levels.pct_change(fill_method=None).fillna(0)
        b = tests[grid].daily[["date", "holdout", "elapsed_session"]].copy()
        b["net_return"] = benchmark_returns.to_numpy()
        b["nav"] = protocol.initial_capital * (1 + b.net_return).cumprod()
        b["index_level"] = b.nav / protocol.initial_capital * 100
        b["cost_try"], b["traded_notional_try"], b["exposure"] = 0.0, 0.0, 1.0
        kind = series.kind.iloc[0]
        benchmarks[name] = b
        metrics[name] = {"kind": kind, "full_test": performance(b, protocol, reference),
                         "frozen_holdout": performance(b[b.holdout], protocol, reference)}
        if kind != "total_return":
            warnings.append(f"{name} is PRICE-only; not a like-for-like total-return benchmark")
    if ieacs_frame is None:
        warnings.append(f"IEACS not computed: {ieacs_info.get('reason')}")
    if fairness.get("status") == "run" and not fairness["result"]["passed"]:
        warnings.append("D4 algorithmic-fairness audit FAILED: the final test must not be opened before the declared remedy (IEACS_SPEC.md D4)")
    if factors.empty:
        warnings.append("No local-market FF5 data: FF5 cannot be reported")
    if ff3_factors.empty:
        warnings.append("No model-specific local-market FF3 data: FF3 cannot be reported")
    if dataset.get("cpi.csv").empty:
        warnings.append("Nominal TRY analysis only: no inflation-adjusted preservation claim")
    real_metrics = None
    cpi = dataset.get("cpi.csv")
    if not cpi.empty:
        # Hifz al-mal in absolute terms is judged on purchasing power (researcher decision 02.12.2026)
        real_metrics = {"convention": "Latest period-end CPI at or before each valuation date; ex-post evaluation only",
                        "series": {}}
        frames = {name: test.daily for name, test in tests.items()}
        frames.update(benchmarks)
        for name, daily in frames.items():
            for period, rows in (("full_test", daily), ("frozen_holdout", daily[daily.holdout])):
                real = real_return(rows[["date", "nav"]], cpi, protocol)
                if real is None:
                    warnings.append(f"Incomplete CPI coverage for {name}; real-return result omitted")
                    continue
                real_metrics["series"].setdefault(name, {})[period] = real
    versions = {}
    for package in ("numpy", "pandas", "scikit-learn", "scipy", "streamlit", "yfinance"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            pass
    is_real = dataset.manifest["dataset_kind"] == "real"
    report = clean_json({
        "engine_version": __version__, "created_at": datetime.now(timezone.utc),
        "dataset_id": dataset.manifest["dataset_id"], "dataset_kind": dataset.manifest["dataset_kind"],
        "audit_status": dataset.manifest["audit_status"], "provenance": dataset.manifest,
        "input_sha256": dataset.hashes, "dependency_versions": versions,
        "protocol": protocol.to_dict(), "actual_test_start": start,
        "actual_test_end": scores.date.max(), "metrics": metrics,
        "forecast_validation": forecast_metrics(scores),
        "risk_forecast_validation": risk_forecast_metrics(scores) if protocol.model_target == "downside_vol" else None,
        "ieacs_explanation": explanation, "real_return": real_metrics,
        "factor_models": factor_models(tests["adaptive_ml" if "adaptive_ml" in tests else "ieacs_static"].daily,
                                       factors, market_factors, ff3_factors),
        "panel_model": panel_model(scores), "ieacs": ieacs_info, "fairness_audit": fairness,
        "sharia_filter": {"rows_removed_by_activity": removed_by_activity, "prohibited_symbols": sorted(prohibited),
                          "status_share": sharia.sharia_status.value_counts(normalize=True).round(4).to_dict(),
                          "official_activity_conflicts": sorted(sharia.loc[sharia.official_activity_conflict, "symbol"].unique()),
                          "debt_monitor": None if monitor_frame is None else {
                              "basis_share": monitor_frame.basis.value_counts(normalize=True).round(4).to_dict(),
                              "breach_share_of_eligible": round(float(sharia.loc[sharia.eligible.fillna(False), "sharia_status"].eq("warning").mean()), 4)}},
        "warnings": warnings,
        "research_claim_status": "EMPIRICAL_RESULTS_REQUIRE_ACADEMIC_REVIEW" if is_real else "SOFTWARE_TEST_ONLY_NOT_EMPIRICAL_EVIDENCE",
        "source_review_note": "Input reviewed status is declared by the supplier, not authenticated by this software",
        "assumptions": ["Daily signals; next observed session CLOSE execution; long-only",
                        "Total-return exposures assume reinvestment; cash return is explicitly configured",
                        "Costs are protocol assumptions, not measured historical spreads",
                        "RF score measures a specified forward-loss event, not religious status or guaranteed safety",
                        "Final holdout model is frozen; no hypothesis is automatically confirmed",
                        "Price conventions and point-in-time source records require independent data review"],
    })
    return {"report": report, "eligibility": eligibility, "features": features,
            "scores": scores, "model_audit": audits, "backtests": tests, "benchmarks": benchmarks,
            "sharia": sharia, "debt_monitor": monitor_frame}


def result_files(result):
    files = {"report.json": json.dumps(result["report"], ensure_ascii=False, indent=2, allow_nan=False).encode()}
    for name in ("eligibility", "features", "scores", "model_audit"):
        files[name + ".csv"] = result[name].to_csv(index=False).encode()
    for name, test in result["backtests"].items():
        for kind in ("daily", "positions", "trades"):
            files[f"{name}_{kind}.csv"] = getattr(test, kind).to_csv(index=False).encode()
    for name, frame in result["benchmarks"].items():
        files[name + ".csv"] = frame.to_csv(index=False).encode()
    for name in ("sharia", "debt_monitor"):
        if result.get(name) is not None:
            files[f"{name}.csv"] = result[name].to_csv(index=False).encode()
    from hashlib import sha256
    sums = "".join(f"{sha256(raw).hexdigest()}  {name}\n" for name, raw in sorted(files.items()))
    files["SHA256SUMS.txt"] = sums.encode()
    return files


def result_zip(result):
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, raw in result_files(result).items():
            archive.writestr(name, raw)
    return output.getvalue()


def write_results(result, directory):
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    for name, raw in result_files(result).items():
        (path / name).write_bytes(raw)
    (path / "experiment.zip").write_bytes(result_zip(result))
