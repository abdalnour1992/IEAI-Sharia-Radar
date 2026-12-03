import unittest
import numpy as np
import pandas as pd
from ieai.sharia_filter import classify_activity, activity_screen, sharia_status, status_view, styled
from ieai.debt_monitor import monitor


class ActivityFilter(unittest.TestCase):
    def test_prohibited_activities_from_tkbb_section_1_1(self):
        self.assertEqual(classify_activity("GARAN", "BANKALAR", "MALİ KURULUŞLAR", "TÜRKİYE GARANTİ BANKASI A.Ş."),
                         ("prohibited", "interest_finance"))
        self.assertEqual(classify_activity("AEFES", "GIDA, İÇECEK VE TÜTÜN", "İMALAT", "ANADOLU EFES BİRACILIK VE MALT SANAYİİ A.Ş."),
                         ("prohibited", "alcohol"))
        self.assertEqual(classify_activity("XTUT", "GIDA, İÇECEK VE TÜTÜN", "İMALAT", "ÖRNEK TÜTÜN SANAYİ A.Ş."), ("prohibited", "tobacco"))
        # participation finance is interest-free by charter, even inside the 'banks' sub-sector
        self.assertEqual(classify_activity("ALBRK", "BANKALAR", "MALİ KURULUŞLAR", "ALBARAKA TÜRK KATILIM BANKASI A.Ş.")[0], "permissible")
        self.assertEqual(classify_activity("XKAT", "SİGORTA ŞİRKETLERİ", "MALİ KURULUŞLAR", "ÖRNEK KATILIM SİGORTA A.Ş.")[0], "permissible")
        self.assertEqual(classify_activity("KCHOL", "HOLDİNGLER VE YATIRIM ŞİRKETLERİ", "MALİ KURULUŞLAR", "KOÇ HOLDİNG A.Ş."),
                         ("review", "review_conglomerate"))
        self.assertEqual(classify_activity("ASELS", "METAL EŞYA", "İMALAT", "ASELSAN A.Ş.")[0], "permissible")

    def test_status_precedence_red_amber_green(self):
        act = activity_screen(pd.DataFrame({"symbol": ["BANK", "GOOD", "DEBT", "OFF"],
                                            "sub_sector": ["BANKALAR", "X", "X", "X"], "main_sector": "M",
                                            "kap_title": ["A BANKASI A.Ş.", "B A.Ş.", "C A.Ş.", "D A.Ş."]}))
        d = pd.Timestamp("2024-01-02")
        panel = pd.DataFrame({"date": d, "symbol": ["BANK", "GOOD", "DEBT", "OFF"], "eligible": [True, True, True, False]})
        debt = pd.DataFrame({"date": d, "symbol": ["DEBT"], "debt_breach": [True], "debt_reason": ["debt 40.0% > 36.3%"]})
        s = sharia_status(panel, act, debt).set_index("symbol")
        self.assertEqual(s.loc["BANK", "sharia_status"], "non_compliant")       # activity beats any other source
        self.assertTrue(s.loc["BANK", "official_activity_conflict"])
        self.assertEqual(s.loc["OFF", "sharia_status"], "non_compliant")
        self.assertEqual(s.loc["DEBT", "sharia_status"], "warning")
        self.assertEqual(s.loc["GOOD", "sharia_status"], "compliant")
        view = status_view(s.reset_index(), d, "ar")
        self.assertEqual(list(view.status), ["compliant", "warning", "non_compliant", "non_compliant"])
        html = styled(view, "ar").to_html()
        self.assertIn("#fbebeb", html)          # non-compliant rows are red
        self.assertIn("#f9eeda", html)          # debt warnings amber
        self.assertIn("غير متوافق", html)


class DebtMonitor(unittest.TestCase):
    def setUp(self):
        self.dates = pd.bdate_range("2024-01-01", periods=120)
        self.prices = pd.DataFrame({"date": self.dates, "symbol": "A", "close": 10.0})
        self.shares = pd.DataFrame({"symbol": ["A"], "effective_from": [self.dates[0]], "shares_outstanding": [100.0]})  # MV 1,000

    def test_kafif_ratio_uses_larger_of_assets_and_market_value_and_is_point_in_time(self):
        kafif = pd.DataFrame({"symbol": ["A"], "available_at": [self.dates[10]], "period_end": [pd.Timestamp("2023-12-31")],
                              "total_assets": [800.0], "noncompliant_debts": [350.0], "noncompliant_assets": [10.0],
                              "noncompliant_income_pct": [1.0]})
        m = monitor(self.prices, self.shares, kafif).set_index("date")
        self.assertTrue(np.isnan(m.loc[self.dates[9], "debt_ratio"]))          # not yet published
        self.assertAlmostEqual(m.loc[self.dates[10], "debt_ratio"], .35)       # 350 / max(800, 1000)
        self.assertTrue(m.loc[self.dates[10], "debt_watch"])                  # inside the 33%-36.3% band
        self.assertFalse(m.loc[self.dates[10], "debt_breach"])

    def test_conventional_bond_in_tolerance_band_or_ratio_above_limit_breaches(self):
        kafif = pd.DataFrame({"symbol": ["A"], "available_at": [self.dates[5]], "period_end": [pd.Timestamp("2023-12-31")],
                              "total_assets": [800.0], "noncompliant_debts": [350.0], "noncompliant_assets": [10.0],
                              "noncompliant_income_pct": [1.0]})
        events = pd.DataFrame({"symbol": ["A", "A", "A"], "available_at": [self.dates[20], self.dates[30], self.dates[30]],
                               "instrument": ["sukuk", "conventional_bond", "conventional_bond"]})  # two bonds the same day
        m = monitor(self.prices, self.shares, kafif, events=events).set_index("date")
        self.assertFalse(m.loc[self.dates[25], "debt_breach"])                 # sukuk is compliant financing
        self.assertTrue(m.loc[self.dates[30], "debt_breach"])
        self.assertIn("conventional bond", m.loc[self.dates[30], "debt_reason"])
        falling = self.prices.assign(close=np.where(self.prices.date >= self.dates[60], 5.0, 10.0))
        m2 = monitor(falling, self.shares, kafif.assign(noncompliant_debts=300.0)).set_index("date")
        self.assertFalse(m2.loc[self.dates[59], "debt_breach"])                # 300/1000
        self.assertTrue(m2.loc[self.dates[60], "debt_breach"])                 # 300/max(800,500) = 37.5%

    def test_quarterly_update_keeps_declared_noncompliant_share(self):
        kafif = pd.DataFrame({"symbol": ["A"], "available_at": [self.dates[5]], "period_end": [pd.Timestamp("2023-12-31")],
                              "total_assets": [1000.0], "noncompliant_debts": [100.0], "noncompliant_assets": [10.0],
                              "noncompliant_income_pct": [1.0]})
        stmts = pd.DataFrame({"symbol": "A", "available_at": [self.dates[5], self.dates[50]],
                              "period_end": [pd.Timestamp("2023-12-31"), pd.Timestamp("2024-03-31")],
                              "total_assets": [1000.0, 1000.0], "gross_borrowings": [400.0, 800.0],
                              "cash_and_investments": [20.0, 20.0]})
        m = monitor(self.prices, self.shares, kafif, stmts).set_index("date")
        self.assertAlmostEqual(m.loc[self.dates[40], "debt_ratio"], .10)       # KAFİF: 100 / 1000
        self.assertEqual(m.loc[self.dates[50], "basis"], "kafif_share_x_latest_quarter")
        self.assertAlmostEqual(m.loc[self.dates[50], "debt_ratio"], .20)       # 800 x (100/400) / 1000


class LeverageVariant(unittest.TestCase):
    def test_lower_debt_ranks_higher_and_missing_ratio_is_not_scored(self):
        from ieai.ieacs import leverage_variant
        d = pd.Timestamp("2024-01-02")
        ranked = pd.DataFrame({"date": d, "symbol": ["A", "B", "C"], "D1_gharar": 50.0, "D2_speculation": 50.0,
                               "D3_stability": 50.0})
        mon = pd.DataFrame({"date": d, "symbol": ["A", "B"], "debt_ratio": [.05, .30]})
        v = leverage_variant(ranked, mon).set_index("symbol")
        self.assertGreater(v.at["A", "D5_leverage"], v.at["B", "D5_leverage"])
        self.assertGreater(v.at["A", "IEACS_D5"], v.at["B", "IEACS_D5"])
        self.assertTrue(np.isnan(v.at["C", "IEACS_D5"]))                       # nothing imputed
        self.assertAlmostEqual(v.at["A", "IEACS_D5"], (50 ** 3 * 100) ** .25)


if __name__ == "__main__":
    unittest.main()


class SharíaInEngine(unittest.TestCase):
    def test_engine_runs_monitored_strategy_and_returns_sharia_status(self):
        from ieai.data import Dataset
        from ieai.experiment import run_experiment
        from tests.fixtures import fixture_files, fixture_protocol
        files = fixture_files()
        prices = pd.read_csv(pd.io.common.BytesIO(files["prices.csv"]), parse_dates=["date"])
        dates = sorted(prices.date.unique()); syms = sorted(prices.symbol.unique())
        rng = np.random.default_rng(5)
        extra = {
            "benchmarks.csv": pd.DataFrame({"date": dates, "benchmark": "BIST_100", "level": 100 * np.cumprod(1 + rng.normal(0, .01, len(dates))),
                                            "kind": "total_return", "currency": "TRY"}),
            "free_float.csv": prices[["date", "symbol"]].assign(free_float_ratio=.3),
            "sectors.csv": pd.DataFrame({"symbol": syms, "analysis_sector": "A", "main_sector": "İMALAT",
                                         "sub_sector": ["BANKALAR"] + ["X"] * (len(syms) - 1),
                                         "kap_title": [f"{s} A.Ş." for s in syms], "source_url": "https://example.org/SYNTHETIC"}),
            "kafif.csv": pd.DataFrame({"symbol": syms, "available_at": "2022-03-31", "period_end": "2021-12-31", "total_assets": 1e8,
                                       "noncompliant_debts": [1e8] + [1e6] * (len(syms) - 1), "noncompliant_assets": 1e6,
                                       "noncompliant_income_pct": 1.0, "source_url": "https://example.org/SYNTHETIC"}),
        }
        for name, frame in extra.items():
            files[name] = frame.to_csv(index=False).encode()
        result = run_experiment(Dataset.from_bytes(files), fixture_protocol(), allow_synthetic=True)
        self.assertIn("ieacs_monitored", result["backtests"])
        self.assertIn("ieacs_leverage_h4", result["backtests"])                 # H4 robustness variant
        self.assertIn("ieacs_static_monitored", result["backtests"])            # model-free variants (v1.1)
        self.assertIn("ieacs_static_leverage_h4", result["backtests"])
        self.assertAlmostEqual(result["backtests"]["ieacs_static_monitored"].daily.exposure.iloc[-1], 1.0, places=6)
        self.assertEqual(result["report"]["ieacs"]["h4_leverage_variant"]["status"], "computed")
        sf = result["report"]["sharia_filter"]
        self.assertEqual(sf["prohibited_symbols"], [syms[0]])                 # the 'bank' is never eligible
        self.assertFalse(result["features"][result["features"].symbol == syms[0]].eligible.any())
        self.assertIn("non_compliant", set(result["sharia"].sharia_status))
        self.assertIsNotNone(sf["debt_monitor"])
