"""v1.1 decisions (03.12.2026): market-relative loss event, sector-ranked model inputs (declared D4
remedy), F1 on eligible stocks, F2 against the cap-weighted universe, cash at the participation rate."""
import unittest
import numpy as np
import pandas as pd
from ieai.config import Protocol
from ieai.features import FEATURES, model_features, sector_ranks


def proto(**kw):
    v = dict(study_start="2021-10-01", evaluation_start="2022-07-01", holdout_start="2023-03-01", study_end="2023-10-31")
    v.update(kw)
    return Protocol(**v)


class V11(unittest.TestCase):
    def test_protocol_rejects_unknown_options(self):
        for k in ("event_definition", "feature_standardization", "cash_return_source"):
            with self.assertRaises(ValueError):
                proto(**{k: "x"})
        self.assertEqual(model_features(proto()), FEATURES)
        self.assertTrue(all(c.endswith("_sector_rank") for c in model_features(proto(feature_standardization="sector_rank"))))

    def test_sector_ranks_within_sector_and_small_sectors_market_wide(self):
        d = pd.Timestamp("2024-01-02")
        syms = [f"A{i}" for i in range(5)] + ["B0", "B1"]
        panel = pd.DataFrame({"date": d, "symbol": syms, "eligible": [True] * 6 + [False]})
        for c in FEATURES:
            panel[c] = [1, 2, 3, 4, 5, 100, 200]
        sectors = pd.DataFrame({"symbol": syms, "analysis_sector": ["A"] * 5 + ["B"] * 2})
        r = sector_ranks(panel, sectors).set_index("symbol")
        self.assertAlmostEqual(r.at["A4", "amihud_sector_rank"], 1.0)        # top of its own sector of 5
        self.assertAlmostEqual(r.at["B0", "amihud_sector_rank"], 1.0)        # B has 1 eligible -> market-wide, highest
        self.assertTrue(np.isnan(r.at["B1", "amihud_sector_rank"]))           # ineligible: no rank
        self.assertEqual(r.at["B0", "amihud"], 100)                           # raw column kept

    def test_market_relative_event_ignores_a_market_wide_fall(self):
        from ieai.data import Dataset
        from ieai.features import feature_panel
        dates = pd.bdate_range("2024-01-01", periods=30)
        level = np.r_[np.full(5, 100.0), np.full(25, 80.0)]           # stock and market both fall 20%
        prices = pd.DataFrame({"date": dates, "symbol": "S", "close": level, "total_return_close": level,
                               "volume": 1, "value_traded_try": 1, "is_tradable": True})
        bench = pd.DataFrame({"date": dates, "benchmark": "BIST_100", "level": level, "kind": "total_return", "currency": "TRY"})

        class D:
            def get(self, name):
                return {"prices.csv": prices, "benchmarks.csv": bench}[name]
        elig = pd.DataFrame({"date": dates, "symbol": "S", "eligible": True, "market_cap": 1.0, "shares_outstanding": 1.0, "reason": ""})
        absolute = feature_panel(D(), elig, proto(lookback=10, horizon=5))
        relative = feature_panel(D(), elig, proto(lookback=10, horizon=5, event_definition="market_relative"))
        self.assertEqual(absolute.target_event.iloc[2], 1.0)
        self.assertEqual(relative.target_event.iloc[2], 0.0)

    def test_cash_earns_the_supplied_rate_and_a_gap_stops_the_run(self):
        from ieai.backtest import simulate
        from ieai.data import DataError
        dates = pd.bdate_range("2024-01-01", periods=10)
        frame = pd.DataFrame({"date": dates, "symbol": "A", "total_return_close": 100.0, "is_tradable": True,
                              "eligible": False, "market_cap": 1.0, **{c: np.nan for c in FEATURES}})
        rate = pd.Series(.001, index=dates)
        bt = simulate(frame, proto(rebalance_sessions=5), "static_eligible", None, rate)
        self.assertAlmostEqual(bt.daily.nav.iloc[-1] / bt.daily.nav.iloc[0], 1.001 ** 9, places=9)
        with self.assertRaises(DataError):
            simulate(frame, proto(rebalance_sessions=5), "static_eligible", None, rate.drop(dates[4]))

    def test_f2_reference_is_cap_weighted(self):
        from ieai.ieacs import fairness_audit
        d = pd.Timestamp("2024-01-02")
        uni = pd.DataFrame({"date": d, "symbol": list("ABCD"), "sector": "X", "market_cap": [1e9, 1e8, 1e7, 1e6]})
        w = uni.market_cap / uni.market_cap.sum()
        port = pd.DataFrame({"date": d, "symbol": list("ABCD"), "weight": w})
        rows = pd.DataFrame({"target_event": [0, 1] * 300, "probability": .5, "sector": "X", "size_group": "all"})
        out = fairness_audit(rows, port, uni)
        self.assertAlmostEqual(out["F2_size_tilt_sd"]["value"], 0.0, places=9)   # cap-weighted portfolio = no tilt
        self.assertTrue(out["F2_size_tilt_sd"]["pass"])

    def test_f1_fails_only_when_accuracy_really_differs(self):
        from ieai.ieacs import f1_heterogeneity
        rng = np.random.default_rng(7)
        dates = np.repeat(pd.bdate_range("2023-01-02", periods=200), 20)
        n = len(dates)
        y = rng.integers(0, 2, n)
        sector = np.where(np.arange(n) % 2, "A", "B")
        noise = rng.random(n)
        same = pd.DataFrame({"date": dates, "target_event": y, "probability": .3 * y + .7 * noise,
                             "sector": sector, "size_group": "all"})
        self.assertTrue(f1_heterogeneity(same)["pass"])
        diff = same.assign(probability=np.where(sector == "A", .6 * y + .4 * noise, noise))   # B is pure noise
        out = f1_heterogeneity(diff)
        self.assertFalse(out["pass"])
        self.assertLess(out["tests"]["sector"]["auc"]["p_value"], .05)

    def test_sector_calibration_restores_sector_loss_rates(self):
        from sklearn.linear_model import LogisticRegression
        from ieai.learning import calibration_design
        rng = np.random.default_rng(3)
        n = 6000
        sector = np.where(np.arange(n) % 2, "LOW", "HIGH")
        y = (rng.random(n) < np.where(sector == "HIGH", .4, .15)).astype(int)
        raw = np.full(n, .3) + rng.normal(0, .01, n)                 # the forest says the same for everyone
        levels = sorted(set(sector))
        cal = LogisticRegression(C=1.0).fit(calibration_design(raw, sector, levels), y)
        p = cal.predict_proba(calibration_design(raw, sector, levels))[:, 1]
        self.assertAlmostEqual(p[sector == "HIGH"].mean(), .4, delta=.03)
        self.assertAlmostEqual(p[sector == "LOW"].mean(), .15, delta=.03)
        with self.assertRaises(ValueError):
            proto(calibration="x")


if __name__ == "__main__":
    unittest.main()
