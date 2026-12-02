import json
import unittest
import numpy as np
import pandas as pd
from ieai.config import Protocol
from ieai.data import Dataset, DataError, validate_frame
from ieai.econometrics import fe_ols
from ieai.h0 import membership_groups, paired_bootstrap, h0_decision, run_h0

URL = "https://example.org/SYNTHETIC"


def h0_files(n_part=16, n_conv=16, sessions=520, conv_vol=.03, part_vol=.015, seed=7):
    """Synthetic market: participation stocks (XK100, the first 4 also in XU100) are calmer than
    conventional XU100-only stocks; both drift alike. Never real data."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2021-10-01", periods=sessions)
    market = rng.normal(.0004, .01, sessions)
    prices, shares, members, elig = [], [], [], []
    for i in range(n_part + n_conv):
        sym = f"S{i:02d}"
        part = i < n_part
        r = market + rng.normal(0, part_vol if part else conv_vol, sessions)
        level = 100 * np.cumprod(1 + r)
        prices.append(pd.DataFrame({"date": dates, "symbol": sym, "close": level, "total_return_close": level,
                                    "volume": 1000, "value_traded_try": 1000 * level, "is_tradable": True}))
        shares.append({"symbol": sym, "available_at": "2021-01-01", "effective_from": "2021-01-01",
                       "shares_outstanding": 1e6 * (1 + i % 5), "source_url": URL})
        if part:
            members.append({"symbol": sym, "index": "XK100", "effective_from": "2021-11-12", "effective_to": "2023-12-31", "source_url": URL})
            elig.append({"symbol": sym, "available_at": "2021-11-12", "effective_from": "2021-11-12", "effective_to": "2023-12-31",
                         "eligible": True, "rule_set": "SYNTHETIC", "source_url": URL})
        if not part or i < 4:
            members.append({"symbol": sym, "index": "XU100", "effective_from": "2021-10-01", "effective_to": "2023-12-31", "source_url": URL})
    # S20 is XU100-only but officially compliant from 2022-06-01 -> participation from then on
    elig.append({"symbol": "S20", "available_at": "2022-06-01", "effective_from": "2022-06-01", "effective_to": "2023-12-31",
                 "eligible": True, "rule_set": "SYNTHETIC", "source_url": URL})
    frames = {"prices.csv": pd.concat(prices), "shares.csv": pd.DataFrame(shares),
              "eligibility.csv": pd.DataFrame(elig), "memberships.csv": pd.DataFrame(members),
              "sectors.csv": pd.DataFrame({"symbol": [f"S{i:02d}" for i in range(n_part + n_conv)],
                                           "analysis_sector": [f"SEC{i % 4}" for i in range(n_part + n_conv)], "source_url": URL})}
    manifest = {"dataset_id": "SYNTHETIC-h0", "dataset_kind": "synthetic", "audit_status": "unreviewed", "currency": "TRY",
                "universe": "SYNTHETIC", "price_convention": "SYNTHETIC",
                "sources": [{"file": n, "provider": "SYNTHETIC", "url": URL, "retrieved_at": "2026-12-02"} for n in frames]}
    files = {n: f.to_csv(index=False).encode() for n, f in frames.items()}
    files["manifest.json"] = json.dumps(manifest).encode()
    return files


def h0_protocol(**changes):
    values = dict(study_start="2021-10-01", evaluation_start="2022-07-01", holdout_start="2023-03-01",
                  study_end="2023-10-31", h0_bootstrap_reps=400, h0_bootstrap_block=10, max_stock_weight=.2)
    values.update(changes)
    return Protocol(**values)


class Groups(unittest.TestCase):
    def test_groups_follow_membership_and_official_outcome(self):
        d = Dataset.from_bytes(h0_files())
        g = membership_groups(d.get("memberships.csv"), d.get("prices.csv").date, d.get("eligibility.csv")).set_index(["date", "symbol"])
        before, after = pd.Timestamp("2021-10-04"), pd.Timestamp("2022-06-01")
        self.assertFalse(("S00" in g.loc[before].index) and g.loc[(before, "S00"), "participation"])  # XK100 starts 12.11.2021
        self.assertTrue(g.loc[(before, "S00"), "conventional"])     # before XK100 existed it was an XU100 member only
        self.assertTrue(g.loc[(after, "S00"), "overlap"])
        self.assertTrue(g.loc[(after, "S05"), "participation_only"])
        self.assertTrue(g.loc[(after - pd.Timedelta(days=1), "S20"), "conventional"])
        self.assertTrue(g.loc[(after, "S20"), "participation"])      # official TKBB flag moves it
        self.assertFalse(g.loc[(after, "S20"), "conventional"])
        self.assertFalse((g.participation & g.conventional).any())

    def test_membership_schema_rejects_overlap_and_unknown_index(self):
        m = pd.DataFrame({"symbol": ["A", "A"], "index": ["XK100", "XK100"], "effective_from": ["2022-01-01", "2022-03-01"],
                          "effective_to": ["2022-04-01", "2022-06-01"], "source_url": URL})
        with self.assertRaises(DataError):
            validate_frame("memberships.csv", m)
        with self.assertRaises(DataError):
            validate_frame("memberships.csv", m.iloc[:1].assign(index="XU030"))


class Statistics(unittest.TestCase):
    def test_bootstrap_detects_lower_risk_and_noninferiority(self):
        rng = np.random.default_rng(1)
        common = rng.normal(.0005, .008, 800)
        rp, rc = common + rng.normal(0, .004, 800), common + rng.normal(0, .02, 800)
        boot = paired_bootstrap(rp, rc, np.zeros(800), block=20, reps=500, seed=3)
        self.assertLess(boot["difference"]["annual_volatility"]["upper"], 0)
        dec = h0_decision(boot, "downside_volatility", .15)
        self.assertTrue(dec["lower_risk"])
        again = paired_bootstrap(rp, rc, np.zeros(800), block=20, reps=500, seed=3)
        self.assertEqual(boot["difference"]["sharpe"], again["difference"]["sharpe"])   # reproducible
        # a participation series that loses money every day is never non-inferior
        bad = paired_bootstrap(rp - .004, rc, np.zeros(800), block=20, reps=300, seed=3)
        self.assertFalse(h0_decision(bad, "downside_volatility", .15)["non_inferior_sharpe"])

    def test_fe_ols_recovers_effect_with_two_way_clusters(self):
        rng = np.random.default_rng(2)
        n_s, n_t = 40, 30
        s, t = np.repeat(np.arange(n_s), n_t), np.tile(np.arange(n_t), n_s)
        x = rng.normal(size=n_s * n_t)
        y = -0.5 * x + rng.normal(size=n_s)[s] + rng.normal(size=n_t)[t] + rng.normal(0, .3, n_s * n_t)
        res = fe_ols(pd.DataFrame({"y": y, "x": x, "s": s, "t": t}), "y", ["x"], ["s", "t"], ["s", "t"])
        self.assertEqual(res["status"], "computed")
        c = res["coefficients"][0]
        self.assertLess(c["ci_low"], -.5)
        self.assertGreater(c["ci_high"], -.5)
        self.assertLess(c["p_value"], .001)


class SuspendedHolding(unittest.TestCase):
    def test_suspended_holding_is_kept_and_rest_rebalanced(self):
        from ieai.backtest import simulate
        dates = pd.bdate_range("2024-01-01", periods=12)
        rows = []
        for sym, step in (("A", .01), ("B", -.005), ("C", .002)):
            level = 100 * (1 + step) ** np.arange(12)
            rows.append(pd.DataFrame({"date": dates, "symbol": sym, "total_return_close": level, "is_tradable": True,
                                      "eligible": True, "market_cap": 1.0}))
        frame = pd.concat(rows, ignore_index=True)
        suspended = (frame.symbol == "A") & frame.date.isin(dates[5:8])     # rebalance due on session 6
        frame.loc[suspended, "total_return_close"] = frame.loc[(frame.symbol == "A") & (frame.date == dates[4]),
                                                               "total_return_close"].iloc[0]
        frame.loc[suspended, "is_tradable"] = False
        p = h0_protocol(rebalance_sessions=5, max_stock_weight=.5)
        bt = simulate(frame, p, "h0_equal")
        pos = bt.positions.pivot(index="date", columns="symbol", values="notional_try")
        self.assertAlmostEqual(pos.loc[dates[6], "A"], pos.loc[dates[5], "A"])    # untouched while suspended
        self.assertFalse(((bt.trades.symbol == "A") & bt.trades.date.isin(dates[5:8])).any())
        self.assertTrue(((bt.trades.symbol != "A") & (bt.trades.date == dates[6])).any())  # the rest rebalanced
        self.assertTrue(np.isfinite(bt.daily.nav).all())


class RealReturn(unittest.TestCase):
    def test_real_return_deflates_by_cpi_and_flags_lost_purchasing_power(self):
        from ieai.experiment import real_return
        dates = pd.bdate_range("2022-01-03", periods=253)
        daily = pd.DataFrame({"date": dates, "nav": np.linspace(100, 150, 253)})      # +50% nominal
        cpi = pd.DataFrame({"date": [pd.Timestamp("2021-12-31"), pd.Timestamp("2022-06-30")], "cpi": [100.0, 200.0]})
        r = real_return(daily, cpi, h0_protocol())
        self.assertAlmostEqual(r["nominal_total_return"], .5)
        self.assertAlmostEqual(r["cpi_change"], 1.0)
        self.assertAlmostEqual(r["real_total_return"], -.25)
        self.assertFalse(r["purchasing_power_preserved"])
        self.assertIsNone(real_return(daily, cpi.assign(date=cpi.date + pd.Timedelta(days=400)), h0_protocol()))


class Driver(unittest.TestCase):
    def test_run_h0_pre_holdout_only_by_default(self):
        d = Dataset.from_bytes(h0_files())
        p = h0_protocol()
        out = run_h0(d, p)
        rep = out["report"]
        self.assertFalse(rep["holdout_opened"])
        self.assertLess(rep["data_end_used"], pd.Timestamp(p.holdout_start))
        self.assertLess(out["returns"].date.max(), pd.Timestamp(p.holdout_start))
        self.assertEqual(set(rep["tests"]), {"pre_holdout"})
        primary = rep["tests"]["pre_holdout"]["portfolio_market_cap"]
        self.assertEqual(primary["status"], "computed")
        self.assertTrue(primary["decision"]["lower_risk"])          # calmer participation stocks by construction
        self.assertIn("S20", rep["group_audit"]["reclassified_symbols"])
        self.assertEqual(rep["tests"]["pre_holdout"]["subgroup_overlap_vs_conventional"]["status"], "computed")
        panel = rep["panel"]["pre_holdout"]["tests"]["month_and_sector_FE"]["volatility"]
        self.assertEqual(panel["status"], "computed")
        self.assertLess(panel["coefficients"][0]["estimate"], 0)   # participation -> lower monthly volatility
        self.assertIn("Official XK100/XU100", " ".join(rep["warnings"]))

    def test_open_holdout_adds_periods(self):
        out = run_h0(Dataset.from_bytes(h0_files()), h0_protocol(), open_holdout=True)
        self.assertEqual(set(out["report"]["tests"]), {"pre_holdout", "holdout", "full_study"})
        self.assertTrue(out["report"]["holdout_opened"])

    def test_cli_blocks_synthetic_without_opt_in(self):
        import tempfile
        from pathlib import Path
        from ieai.cli import main
        with tempfile.TemporaryDirectory() as tmp:
            for name, raw in h0_files(sessions=300).items():
                (Path(tmp) / name).write_bytes(raw)
            proto = Path(tmp) / "p.json"
            proto.write_text(json.dumps(h0_protocol().to_dict()))
            self.assertEqual(main(["h0", "--dataset", tmp, "--protocol", str(proto), "--output", tmp + "/o"]), 2)
            self.assertEqual(main(["h0", "--dataset", tmp, "--protocol", str(proto), "--output", tmp + "/o",
                                   "--allow-synthetic"]), 0)
            self.assertTrue((Path(tmp) / "o" / "h0_report.json").exists())


if __name__ == "__main__":
    unittest.main()
