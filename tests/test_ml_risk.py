"""docs/ML_RISK_SPEC.md (v1.1, 03.12.2026): option A, the downside-volatility forecaster used by AEWS,
and option B, the explanatory analysis of the IEACS indicators."""
import unittest
import numpy as np
import pandas as pd
from ieai.config import Protocol
from ieai.features import FEATURES, MARKET_FEATURE, model_features


def proto(**kw):
    v = dict(study_start="2021-10-01", evaluation_start="2022-07-01", holdout_start="2023-03-01", study_end="2023-10-31")
    v.update(kw)
    return Protocol(**v)


class OptionA(unittest.TestCase):
    def test_protocol_option_and_inputs(self):
        with self.assertRaises(ValueError):
            proto(model_target="x")
        # raw inputs plus the market state, never sector ranks
        self.assertEqual(model_features(proto(model_target="downside_vol", feature_standardization="sector_rank")),
                         FEATURES + [MARKET_FEATURE])

    def test_forward_target_is_the_next_horizon_downside_semideviation(self):
        from ieai.features import feature_panel
        dates = pd.bdate_range("2024-01-01", periods=40)
        rng = np.random.default_rng(1)
        level = 100 * np.cumprod(1 + rng.normal(0, .02, 40))
        prices = pd.DataFrame({"date": dates, "symbol": "S", "close": level, "total_return_close": level,
                               "volume": 1, "value_traded_try": 1, "is_tradable": True})
        bench = pd.DataFrame({"date": dates, "benchmark": "BIST_100", "level": level, "kind": "total_return", "currency": "TRY"})

        class D:
            def get(self, name):
                return {"prices.csv": prices, "benchmarks.csv": bench}[name]
        elig = pd.DataFrame({"date": dates, "symbol": "S", "eligible": True, "market_cap": 1.0, "shares_outstanding": 1.0, "reason": ""})
        f = feature_panel(D(), elig, proto(lookback=10, horizon=5, model_target="downside_vol"))
        r = pd.Series(level).pct_change().to_numpy()
        i = 12
        expected = np.sqrt(np.mean(np.minimum(r[i + 1:i + 6], 0) ** 2))
        self.assertAlmostEqual(f.forward_downside_vol.iloc[i], expected)
        self.assertTrue(np.isnan(f.forward_downside_vol.iloc[-1]))            # the future is not complete
        self.assertTrue(f[MARKET_FEATURE].iloc[10:].notna().all())
        self.assertAlmostEqual(f[MARKET_FEATURE].iloc[20], f.downside_volatility.iloc[20])  # same series here

    def test_exposure_is_target_over_forecast_and_never_levered(self):
        from ieai.portfolio import aews_exposure
        cfg = proto(model_target="downside_vol", max_stock_weight=1)
        rows = pd.DataFrame({"predicted_downside_vol": [.02, .04], "risk_target": .015}, index=["A", "B"])
        raw = pd.Series([1.0, 1.0], index=["A", "B"])
        self.assertAlmostEqual(aews_exposure(rows, raw, cfg), .015 / .03)
        rows["risk_target"] = .5
        self.assertEqual(aews_exposure(rows, raw, cfg), 1.0)
        rows["predicted_downside_vol"] = np.nan
        self.assertEqual(aews_exposure(rows, raw, cfg), 0.0)

    def _frame(self, model_noise, naive_noise, seed=0):
        rng = np.random.default_rng(seed)
        dates = np.repeat(pd.bdate_range("2023-01-02", periods=120), 20)
        actual = rng.lognormal(-4, .4, len(dates))
        return pd.DataFrame({"date": dates, "holdout": False, "forward_downside_vol": actual,
                             "predicted_downside_vol": actual * np.exp(rng.normal(0, model_noise, len(dates))),
                             "downside_volatility": actual * np.exp(rng.normal(0, naive_noise, len(dates)))})

    def test_success_needs_positive_r2_and_significant_dm(self):
        from ieai.learning import risk_forecast_metrics
        good = risk_forecast_metrics(self._frame(.1, .5))[0]
        self.assertGreater(good["r2_oos_vs_naive"], 0)
        self.assertLess(good["dm_p_one_sided"], .05)
        self.assertTrue(good["success"])
        bad = risk_forecast_metrics(self._frame(.5, .1))[0]
        self.assertFalse(bad["success"])

    def test_f1_regression_detects_a_group_with_biased_forecasts(self):
        from ieai.ieacs import f1_regression_heterogeneity
        rng = np.random.default_rng(3)
        dates = np.repeat(pd.bdate_range("2023-01-02", periods=100), 12)
        n = len(dates)
        a = rng.normal(-4, .4, n)
        rows = pd.DataFrame({"date": dates, "actual": a, "predicted": a + rng.normal(0, .2, n),
                             "naive": a + rng.normal(0, .4, n), "sector": np.tile(list("ABC") * 4, 100),
                             "size_group": np.tile(["small", "mid", "large"] * 4, 100)})
        fair = f1_regression_heterogeneity(rows, reps=100)
        biased = rows.copy()
        biased.loc[biased.sector == "A", "predicted"] += .3
        unfair = f1_regression_heterogeneity(biased, reps=100)
        self.assertTrue(fair["pass"])
        self.assertFalse(unfair["pass"])
        self.assertLess(unfair["tests"]["sector"]["bias"]["p_value"], .05)


def engine_files():
    from tests.fixtures import fixture_files
    files = fixture_files()
    prices = pd.read_csv(pd.io.common.BytesIO(files["prices.csv"]), parse_dates=["date"])
    dates = sorted(prices.date.unique())
    rng = np.random.default_rng(5)
    level = 100 * np.cumprod(1 + rng.normal(0, .01, len(dates)))
    extra = {
        "benchmarks.csv": pd.DataFrame({"date": dates, "benchmark": "BIST_100", "level": level,
                                        "kind": "total_return", "currency": "TRY"}),
        "free_float.csv": prices[["date", "symbol"]].assign(free_float_ratio=.3),
        "market_measures.csv": prices[["date", "symbol"]].assign(gross_settlement=False, single_price=False, watchlist=False),
        "sectors.csv": pd.DataFrame({"symbol": sorted(prices.symbol.unique())}).assign(
            analysis_sector=lambda d: np.where(d.index % 2, "A", "B"), source_url="https://example.org/SYNTHETIC"),
    }
    for name, frame in extra.items():
        files[name] = frame.to_csv(index=False).encode()
    return files


def run_engine(**changes):
    from ieai.data import Dataset
    from ieai.experiment import run_experiment
    from tests.fixtures import fixture_protocol
    return run_experiment(Dataset.from_bytes(engine_files()), fixture_protocol(model_target="downside_vol", **changes),
                          allow_synthetic=True)


class OptionBTiming(unittest.TestCase):
    def test_option_b_runs_only_with_a_test_period(self):
        from ieai.explain import explain_ieacs
        out = explain_ieacs(pd.DataFrame(), pd.DataFrame(),
                            proto(model_target="downside_vol", holdout_start="2023-10-31", study_end="2023-10-31"))
        self.assertEqual(out["status"], "not_run")


class OptionAInEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run_engine()

    def test_risk_model_scores_sets_exposure_and_is_audited(self):
        scores = self.result["scores"]
        scored = scores[scores.score.notna()]
        self.assertFalse(scored.empty)
        self.assertTrue((scored.predicted_downside_vol > 0).all())
        self.assertTrue(scored.risk_target.notna().all())
        report = self.result["report"]
        self.assertTrue(report["risk_forecast_validation"])
        self.assertEqual(report["fairness_audit"]["status"], "run")
        self.assertIn("F1_skill_bias", report["fairness_audit"]["result"])
        self.assertEqual(report["ieacs_explanation"]["status"], "run")
        self.assertIn("spearman_ieacs_vs_next_downside_vol", report["ieacs_explanation"]["test"])
        daily = self.result["backtests"]["ieacs_adaptive"].daily
        requested = daily.requested_exposure.dropna()
        self.assertFalse(requested.empty)
        self.assertTrue((requested <= 1 + 1e-12).all() and (requested >= 0).all())


class ExcludedModelInEngine(unittest.TestCase):
    """Pre-registered failure rule: no holdout predictions, no AEWS portfolios, IEACS tested model-free."""

    def test_excluded_model_runs_only_model_free_portfolios(self):
        result = run_engine(risk_model="excluded")
        self.assertNotIn("ieacs_adaptive", result["backtests"])
        self.assertNotIn("adaptive_ml", result["backtests"])
        self.assertIn("ieacs_static", result["backtests"])
        holdout = result["scores"][result["scores"].holdout]
        self.assertTrue(holdout.predicted_downside_vol.isna().all())
        audit = result["report"]["fairness_audit"]
        self.assertEqual(audit["audited_portfolio"], "ieacs_static")
        self.assertEqual(audit["result"]["F1_skill_bias"]["status"], "not_applicable")


if __name__ == "__main__":
    unittest.main()
