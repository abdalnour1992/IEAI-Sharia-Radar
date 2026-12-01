import unittest
import numpy as np
import pandas as pd
from ieai.ieacs import stock_indicators, ieacs_scores, fairness_audit, DIRECTION, DIMENSIONS


def synthetic(n=320, symbols=("CALM", "WILD", "MID"), seed=7):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2022-01-03", periods=n)
    market = pd.Series(100 * np.cumprod(1 + rng.normal(0, .01, n)), index=dates)
    rows, shares, ff, meas = [], [], [], []
    vol = {"CALM": .008, "MID": .02, "WILD": .045}
    for s in symbols:
        r = rng.normal(0, vol[s], n) + (1.5 if s == "WILD" else .5) * market.pct_change().fillna(0).to_numpy()
        w = 100 * np.cumprod(1 + r)
        v = rng.integers(1000, 5000, n) * (8 if s == "WILD" else 1)
        rows.append(pd.DataFrame({"date": dates, "symbol": s, "total_return_close": w, "volume": v,
                                  "value_traded_try": v * w * (50 if s == "CALM" else 1)}))
        shares.append({"symbol": s, "effective_from": dates[0], "shares_outstanding": 1e6})
        ff.append(pd.DataFrame({"date": dates, "symbol": s, "free_float_ratio": {"CALM": .6, "MID": .4, "WILD": .1}[s]}))
        flag = (s == "WILD")
        meas.append(pd.DataFrame({"date": dates, "symbol": s, "gross_settlement": flag, "single_price": False, "watchlist": False}))
    return (pd.concat(rows, ignore_index=True), market, pd.DataFrame(shares),
            pd.concat(ff, ignore_index=True), pd.concat(meas, ignore_index=True))


class IEACSIndicators(unittest.TestCase):
    def setUp(self):
        self.prices, self.market, self.shares, self.ff, self.meas = synthetic()

    def build(self, prices=None, market=None):
        return stock_indicators(self.prices if prices is None else prices, self.market if market is None else market,
                                self.shares, self.ff, self.meas)

    def test_no_future_information(self):
        base = self.build()
        cut = sorted(self.prices.date.unique())[280]
        future = self.prices.copy()
        later = future.date > cut
        future.loc[later, "total_return_close"] *= np.linspace(0.3, 3.0, later.sum())
        future.loc[later, "volume"] *= 9
        m = self.market.copy(); m[m.index > cut] *= 2
        moved = self.build(future, m)
        cols = list(DIRECTION)
        a = base[base.date <= cut].set_index(["date", "symbol"])[cols]
        b = moved[moved.date <= cut].set_index(["date", "symbol"])[cols]
        pd.testing.assert_frame_equal(a, b)

    def test_incomplete_windows_are_not_scored(self):
        p = self.build()
        first = p[p.date == sorted(p.date.unique())[30]]
        self.assertTrue(first[["G1_idio_vol", "S3_limit_hits", "M2_amihud", "S1_official_measures"]].isna().all().all())
        early = p[p.date == sorted(p.date.unique())[100]]
        self.assertTrue(early.G1_idio_vol.notna().all() and early.G2_expected_shortfall.isna().all())

    def test_gap_in_quotes_is_not_filled(self):
        gap = self.prices.copy()
        d = sorted(gap.date.unique())[200]
        gap = gap[~((gap.symbol == "MID") & (gap.date == d))]
        p = self.build(gap)
        after = p[(p.symbol == "MID") & (p.date > d)].head(60)
        self.assertTrue(after.G1_idio_vol.isna().all())

    def test_directions_rank_risky_speculative_stock_lowest(self):
        s = ieacs_scores(self.build())
        last = s[s.date == s.date.max()].set_index("symbol")
        self.assertTrue(last[DIMENSIONS].notna().all().all())
        self.assertEqual(last.IEACS.idxmin(), "WILD")
        self.assertEqual(last.IEACS.idxmax(), "CALM")
        self.assertGreater(last.loc["CALM", "D2_speculation"], last.loc["WILD", "D2_speculation"])

    def test_dimension_needs_two_indicators_and_composite_all_dimensions(self):
        p = self.build()
        p.loc[p.symbol == "MID", ["S1_official_measures", "S2_abnormal_turnover"]] = np.nan
        s = ieacs_scores(p)
        mid = s[(s.symbol == "MID") & (s.date == s.date.max())].iloc[0]
        self.assertTrue(np.isnan(mid.D2_speculation) and np.isnan(mid.IEACS))
        self.assertTrue(np.isfinite(mid.D1_gharar))

    def test_geometric_mean_is_non_compensatory(self):
        rows = pd.DataFrame({"date": pd.Timestamp("2024-01-02"), "symbol": ["A", "B"]})
        s = rows.assign(D1_gharar=[90., 63.3], D2_speculation=[90., 63.3], D3_stability=[10., 63.3])
        geo = np.exp(np.log(s[DIMENSIONS]).mean(axis=1))
        self.assertLess(geo.iloc[0], geo.iloc[1])                       # 43 < 63: weakness not offset
        self.assertAlmostEqual(s[DIMENSIONS].mean(axis=1).iloc[0], 63.33, places=2)

    def test_universe_restricts_ranking(self):
        p = self.build()
        d = p.date.max()
        uni = pd.DataFrame({"date": [d, d], "symbol": ["CALM", "WILD"]})
        s = ieacs_scores(p, uni)
        self.assertEqual(set(s.symbol), {"CALM", "WILD"})
        self.assertEqual(s.rank_M3_free_float.max(), 100)


class FairnessAudit(unittest.TestCase):
    def test_thresholds_pass_and_fail(self):
        rng = np.random.default_rng(3)
        n = 400
        y = rng.integers(0, 2, n)
        rows = pd.DataFrame({"target_event": y, "probability": y * .6 + rng.random(n) * .4,
                             "sector": np.where(np.arange(n) % 2, "A", "B"), "size_group": np.where(np.arange(n) % 3, "big", "small")})
        d = pd.Timestamp("2024-01-02")
        uni = pd.DataFrame({"date": d, "symbol": list("WXYZ"), "sector": ["A", "A", "B", "B"], "market_cap": [100., 200., 300., 400.]})
        balanced = pd.DataFrame({"date": d, "symbol": list("WXYZ"), "weight": [.1, .2, .3, .4]})
        res = fairness_audit(rows, balanced, uni, min_class_rows=20)
        self.assertTrue(res["F1_auc_gap"]["pass"] and res["F3_sector_tilt_pp"]["pass"])
        strict = fairness_audit(rows, balanced, uni, min_class_rows=10_000)
        self.assertEqual(len(strict["F1_auc_gap"]["groups_too_small"]), 4)
        tilted = pd.DataFrame({"date": d, "symbol": ["W", "X"], "weight": [.5, .5]})
        res = fairness_audit(rows, tilted, uni, min_class_rows=20)
        self.assertFalse(res["F3_sector_tilt_pp"]["pass"])
        self.assertFalse(res["passed"])


if __name__ == "__main__":
    unittest.main()


class IEACSInEngine(unittest.TestCase):
    """End-to-end on the synthetic fixture: IEACS strategies and the D4 audit run inside the engine."""

    @classmethod
    def setUpClass(cls):
        from ieai.data import Dataset
        from ieai.experiment import run_experiment
        from tests.fixtures import fixture_files, fixture_protocol
        files = fixture_files()
        prices = pd.read_csv(pd.io.common.BytesIO(files["prices.csv"]), parse_dates=["date"])
        dates = sorted(prices.date.unique())
        rng = np.random.default_rng(5)
        level = 100 * np.cumprod(1 + rng.normal(0, .01, len(dates)))
        extra = {
            "benchmarks.csv": pd.DataFrame({"date": dates, "benchmark": "BIST_100", "level": level,
                                            "kind": "total_return", "currency": "TRY"}),
            "free_float.csv": prices[["date", "symbol"]].assign(free_float_ratio=.3),
            "market_measures.csv": prices[["date", "symbol"]].assign(
                gross_settlement=prices.symbol.eq("TEST01"), single_price=False, watchlist=False),
            "sectors.csv": pd.DataFrame({"symbol": sorted(prices.symbol.unique())}).assign(
                analysis_sector=lambda d: np.where(d.index % 2, "A", "B"), source_url="https://example.org/SYNTHETIC"),
        }
        for name, frame in extra.items():
            files[name] = frame.to_csv(index=False).encode()
        cls.result = run_experiment(Dataset.from_bytes(files), fixture_protocol(), allow_synthetic=True)

    def test_ieacs_strategies_and_audit_run(self):
        report = self.result["report"]
        self.assertEqual(report["ieacs"]["status"], "computed")
        self.assertIn("ieacs_static", self.result["backtests"])
        self.assertIn("ieacs_adaptive", report["metrics"])
        self.assertEqual(report["fairness_audit"]["status"], "run")
        self.assertIn("F3_sector_tilt_pp", report["fairness_audit"]["result"])

    def test_ieacs_tilts_weights_and_aews_sets_exposure(self):
        from ieai.portfolio import target_weights
        from tests.fixtures import fixture_protocol
        cfg = fixture_protocol(max_stock_weight=1)
        rows = pd.DataFrame({"symbol": ["A", "B"], "eligible": True, "is_tradable": True, "market_cap": 1.0,
                             "IEACS": [80.0, 20.0], "score": [60.0, 40.0],
                             **{f: .01 for f in __import__("ieai.features", fromlist=["FEATURES"]).FEATURES}})
        static, _ = target_weights(rows, "ieacs_static", cfg)
        self.assertAlmostEqual(static["A"], .8); self.assertAlmostEqual(static.sum(), 1.0)
        adaptive, info = target_weights(rows, "ieacs_adaptive", cfg)
        self.assertAlmostEqual(info["requested_exposure"], .5)
        self.assertAlmostEqual(adaptive.sum(), .5); self.assertAlmostEqual(adaptive["A"] / adaptive["B"], 4.0)
