"""H0 — participation advantage (researcher decision 01.12.2026).

Do participation stocks, screened by the ethical rules of Islamic economics, carry lower risk than
conventional stocks without a materially lower risk-adjusted return?

Groups, per session and point in time:
  participation   member of XK100, or member of XU100 attested compliant by the official TKBB outcome
  conventional    member of XU100 and not participation
  overlap / participation_only   sub-groups of participation, reported separately (in both indices / XK100 only)

Three tests:
  1. official total-return indices XK100 vs XU100 (participation vs the whole market)
  2. group portfolios participation vs conventional (same rebalancing, cap and costs as the engine)
  3. monthly stock panel: risk and return on daily participation status, with fixed effects

Decision rule (one-sided, paired circular block bootstrap):
  lower risk      upper bound of (participation - conventional) on the primary risk measure < 0
  non-inferior    lower bound of (participation - conventional) Sharpe ratio > -margin
  H0 supported    both hold
The frozen holdout (protocol.holdout_start onward) is excluded unless explicitly opened.
"""
import numpy as np
import pandas as pd
from .backtest import simulate
from .data import DataError
from .econometrics import fe_ols, hac_ols

GROUPS = ["participation", "conventional", "overlap", "participation_only"]
RISK_MEASURES = ["annual_volatility", "downside_volatility", "max_drawdown", "cvar_95"]
INDEX_PAIR = ("BIST_PARTICIPATION_100", "BIST_100")


# ------------------------------------------------------------------ groups
def membership_groups(memberships, sessions, eligibility=None):
    """memberships: symbol, index (XK100|XU100), effective_from, effective_to (inclusive).
    eligibility: official attestations (symbol, available_at, effective_from, effective_to, eligible).
    Returns one row per (date, symbol) present in either index with the group flags."""
    sessions = pd.DatetimeIndex(sorted(pd.to_datetime(sessions).unique()))
    rows = []
    for r in memberships.itertuples(index=False):
        days = sessions[(sessions >= r.effective_from) & (sessions <= r.effective_to)]
        if len(days):
            rows.append(pd.DataFrame({"date": days, "symbol": r.symbol, "index": r.index}))
    if not rows:
        raise DataError("memberships.csv: no membership falls on a price session")
    flags = (pd.concat(rows).assign(member=True)
             .pivot_table(index=["date", "symbol"], columns="index", values="member", aggfunc="any", fill_value=False)
             .reindex(columns=["XK100", "XU100"], fill_value=False).astype(bool).reset_index())
    flags.columns.name = None
    flags = flags.rename(columns={"XK100": "in_xk100", "XU100": "in_xu100"})
    official = pd.Series(False, index=flags.index)
    if eligibility is not None and len(eligibility):
        e = eligibility[eligibility.eligible]
        for sym, block in flags.groupby("symbol"):
            att = e[e.symbol == sym]
            if att.empty:
                continue
            d = block.date.to_numpy()[:, None]
            ok = ((att.effective_from.to_numpy() <= d) & (att.effective_to.to_numpy() >= d)
                  & (att.available_at.to_numpy() <= d)).any(axis=1)
            official[block.index] = ok
    flags["official_compliant"] = official.to_numpy()
    flags["participation"] = flags.in_xk100 | (flags.in_xu100 & flags.official_compliant)
    flags["conventional"] = flags.in_xu100 & ~flags.participation
    flags["overlap"] = flags.in_xk100 & flags.in_xu100
    flags["participation_only"] = flags.in_xk100 & ~flags.in_xu100
    return flags.sort_values(["date", "symbol"]).reset_index(drop=True)


def group_audit(groups):
    xu_only = groups.in_xu100 & ~groups.in_xk100
    daily = groups.groupby("date")[GROUPS].sum()
    return {"sessions": int(len(daily)), "first_session": daily.index.min(), "last_session": daily.index.max(),
            "stocks_per_session": {g: {"min": int(daily[g].min()), "median": float(daily[g].median()),
                                       "max": int(daily[g].max())} for g in GROUPS},
            "distinct_stocks": {g: int(groups.loc[groups[g], "symbol"].nunique()) for g in GROUPS},
            "xu100_only_days_reclassified_participation": int((xu_only & groups.participation).sum()),
            "xu100_only_days": int(xu_only.sum()),
            "reclassified_symbols": sorted(groups.loc[xu_only & groups.participation, "symbol"].unique())}


# ------------------------------------------------------------------ portfolios
def market_caps(prices, shares):
    """close x shares outstanding usable that day (later of availability and effective dates)."""
    sh = shares.assign(effective_from=shares[["available_at", "effective_from"]].max(axis=1))
    out = []
    for sym, px in prices.groupby("symbol", sort=False):
        s = sh[sh.symbol == sym].sort_values("effective_from")
        s = s.drop_duplicates("effective_from", keep="last").set_index("effective_from").shares_outstanding
        idx = pd.DatetimeIndex(px.date)
        so = s.reindex(idx.union(s.index)).ffill().reindex(idx).to_numpy() if len(s) else np.full(len(px), np.nan)
        out.append(pd.Series(px.close.to_numpy() * so, index=px.index))
    return pd.concat(out).reindex(prices.index)


def group_portfolio(prices, groups, group, protocol, weighting=None, delistings=None, start=None, end=None):
    """Simulate a fully invested portfolio holding the members of `group` (engine execution rules)."""
    weighting = weighting or protocol.h0_weighting
    members = groups.loc[groups[group], ["date", "symbol"]].assign(eligible=True)
    symbols = members.symbol.unique()
    frame = prices[prices.symbol.isin(symbols)][["date", "symbol", "total_return_close", "is_tradable", "market_cap"]]
    frame = frame.merge(members, on=["date", "symbol"], how="left")
    frame["eligible"] = frame.eligible.fillna(False).astype(bool)
    first = members.date.min() if start is None else max(pd.Timestamp(start), members.date.min())
    frame = frame[frame.date >= first]
    if end is not None:
        frame = frame[frame.date <= pd.Timestamp(end)]
    return simulate(frame, protocol, f"h0_{weighting}", delistings)


# ------------------------------------------------------------------ statistics
def risk_return(r, rf, annual=252):
    """r, rf: aligned daily arrays. Risk measures are positive numbers (larger = riskier)."""
    r, rf = np.asarray(r, float), np.asarray(rf, float)
    ex = r - rf
    wealth = np.cumprod(1 + r)
    peak = np.maximum.accumulate(np.r_[1.0, wealth])[1:]
    sd = ex.std(ddof=1)
    down = np.sqrt(np.mean(np.minimum(ex, 0) ** 2))
    tail = np.sort(r)[:max(1, int(np.floor(.05 * len(r))))]
    return {"cagr": float(wealth[-1] ** (annual / len(r)) - 1), "total_return": float(wealth[-1] - 1),
            "annual_volatility": float(sd * np.sqrt(annual)), "downside_volatility": float(down * np.sqrt(annual)),
            "max_drawdown": float((1 - wealth / peak).max()), "cvar_95": float(-tail.mean()),
            "sharpe": float(ex.mean() / sd * np.sqrt(annual)) if sd > 0 else np.nan,
            "sortino": float(ex.mean() / down * np.sqrt(annual)) if down > 0 else np.nan}


def paired_bootstrap(rp, rc, rf, block=20, reps=5000, alpha=.05, seed=20261202, annual=252):
    """Circular block bootstrap of the paired daily series; differences are participation - conventional.
    Returns the point difference and one-sided (1 - alpha) bounds for every statistic."""
    rp, rc, rf = (np.asarray(x, float) for x in (rp, rc, rf))
    n = len(rp)
    if n < 2 * block or not (len(rc) == len(rf) == n):
        raise DataError("Bootstrap needs aligned series at least two blocks long")
    point_p, point_c = risk_return(rp, rf, annual), risk_return(rc, rf, annual)
    keys = list(point_p)
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(reps, int(np.ceil(n / block))))
    draws = np.empty((reps, len(keys)))
    offsets = np.arange(block)
    for i in range(reps):
        idx = ((starts[i][:, None] + offsets) % n).ravel()[:n]
        a, b = risk_return(rp[idx], rf[idx], annual), risk_return(rc[idx], rf[idx], annual)
        draws[i] = [a[k] - b[k] for k in keys]
    lower, upper = np.nanquantile(draws, alpha, axis=0), np.nanquantile(draws, 1 - alpha, axis=0)
    return {"sessions": n, "block": block, "reps": reps, "alpha_one_sided": alpha, "seed": seed,
            "participation": point_p, "conventional": point_c,
            "difference": {k: {"estimate": point_p[k] - point_c[k], "lower": float(lo), "upper": float(up)}
                           for k, lo, up in zip(keys, lower, upper)}}


def h0_decision(boot, primary_risk, margin):
    d = boot["difference"]
    lower_risk = d[primary_risk]["upper"] < 0
    non_inferior = d["sharpe"]["lower"] > -margin
    return {"primary_risk": primary_risk, "margin_sharpe": margin,
            "lower_risk": bool(lower_risk), "non_inferior_sharpe": bool(non_inferior),
            "supported": bool(lower_risk and non_inferior),
            "secondary_risk_lower": {k: bool(d[k]["upper"] < 0) for k in RISK_MEASURES if k != primary_risk}}


def mean_difference(rp, rc):
    """HAC test of the mean daily return difference (participation - conventional)."""
    diff = np.asarray(rp, float) - np.asarray(rc, float)
    return hac_ols(diff, np.ones((len(diff), 1)), ["mean_daily_difference"], lags=20)


# ------------------------------------------------------------------ panel
def monthly_panel(prices, groups, sectors=None, min_sessions=15):
    """One row per stock-month for stocks in participation or conventional on the month's first session."""
    px = prices.sort_values(["symbol", "date"]).copy()
    px["ret"] = px.groupby("symbol").total_return_close.pct_change(fill_method=None)
    px["month"] = px.date.dt.to_period("M")
    first = groups.assign(month=groups.date.dt.to_period("M")).sort_values("date").groupby(["symbol", "month"]).first()
    first = first[first.participation | first.conventional].reset_index()
    status = first[["symbol", "month", "date", "participation", "overlap"]].rename(columns={"date": "status_date"})
    cap = px[["symbol", "date", "market_cap"]].rename(columns={"date": "status_date"})
    status = status.merge(cap, on=["symbol", "status_date"], how="left")

    keys = ["sessions", "volatility", "downside_volatility", "max_drawdown", "log_return", "loss_10pct"]

    def stats(g):
        r = g.ret.dropna().to_numpy()
        if len(r) < min_sessions:
            return pd.Series(np.nan, index=keys)
        w = np.cumprod(1 + r)
        peak = np.maximum.accumulate(np.r_[1.0, w])[1:]
        return pd.Series({"sessions": len(r), "volatility": r.std(ddof=1) * np.sqrt(252),
                          "downside_volatility": np.sqrt(np.mean(np.minimum(r, 0) ** 2)) * np.sqrt(252),
                          "max_drawdown": (1 - w / peak).max(), "log_return": np.log(w[-1]),
                          "loss_10pct": float(w[-1] - 1 <= -.10)})
    sub = px[px.set_index(["symbol", "month"]).index.isin(status.set_index(["symbol", "month"]).index)]
    out = sub.groupby(["symbol", "month"]).apply(stats, include_groups=False)
    panel = status.merge(out.reset_index(), on=["symbol", "month"], how="inner").dropna(subset=["volatility"])
    panel["participation"] = panel.participation.astype(float)
    panel["log_market_cap"] = np.log(panel.market_cap.where(panel.market_cap > 0))
    panel["month"] = panel.month.astype(str)
    if sectors is not None and len(sectors):
        panel = panel.merge(sectors[["symbol", "analysis_sector"]], on="symbol", how="left")
    return panel


def panel_tests(panel):
    outcomes = ["volatility", "downside_volatility", "max_drawdown", "log_return", "loss_10pct"]
    specs = {"month_and_sector_FE": ["month", "analysis_sector"] if "analysis_sector" in panel else ["month"],
             "month_and_stock_FE": ["month", "symbol"]}
    return {spec: {y: fe_ols(panel, y, ["participation", "log_market_cap"], absorb, ["symbol", "month"])
                   for y in outcomes} for spec, absorb in specs.items()}


# ------------------------------------------------------------------ driver
def _periods(protocol, open_holdout):
    holdout = pd.Timestamp(protocol.holdout_start)
    periods = {"pre_holdout": (pd.Timestamp(protocol.study_start), holdout - pd.Timedelta(days=1))}
    if open_holdout:
        periods["holdout"] = (holdout, pd.Timestamp(protocol.study_end))
        periods["full_study"] = (pd.Timestamp(protocol.study_start), pd.Timestamp(protocol.study_end))
    return periods


def run_h0(dataset, protocol, open_holdout=False, progress=None):
    """Runs the three H0 tests. Without open_holdout every input is cut before protocol.holdout_start."""
    def stage(m):
        if progress:
            progress(m)
    memberships = dataset.get("memberships.csv")
    if memberships.empty:
        raise DataError("H0 requires memberships.csv (historical XK100 and XU100 constituents)")
    limit = pd.Timestamp(protocol.study_end if open_holdout else protocol.holdout_start) - pd.Timedelta(
        days=0 if open_holdout else 1)
    prices = dataset.get("prices.csv")
    prices = prices[(prices.date >= pd.Timestamp(protocol.study_start)) & (prices.date <= limit)].copy()
    prices["market_cap"] = market_caps(prices, dataset.get("shares.csv"))
    stage("h0_groups")
    groups = membership_groups(memberships, prices.date, dataset.get("eligibility.csv"))
    # the comparison starts when both groups exist (XK100's first public list: 12.11.2021)
    sizes = groups.groupby("date")[["participation", "conventional"]].sum()
    common = sizes[(sizes > 0).all(axis=1)].index
    if common.empty:
        raise DataError("H0: participation and conventional groups never coexist")
    groups = groups[groups.date >= common.min()].reset_index(drop=True)
    audit = group_audit(groups)
    small = [g for g in ("participation", "conventional") if audit["stocks_per_session"][g]["min"] < protocol.h0_min_group_size]
    rf_source = next((dataset.get(n) for n in ("factors.csv", "factors_ff3.csv", "market_factors.csv")
                      if not dataset.get(n).empty), pd.DataFrame())
    rf = None if rf_source.empty else rf_source.set_index("date").rf
    warnings = [f"Group below h0_min_group_size on some sessions: {small}"] if small else []
    if rf is None:
        warnings.append("No rf series (TLREF): Sharpe and Sortino use a zero cash hurdle")
    stage("h0_group_portfolios")
    delistings = dataset.get("delistings.csv")
    series = {}
    for weighting in ("market_cap", "equal"):
        for group in GROUPS:
            bt = group_portfolio(prices, groups, group, protocol, weighting, delistings)
            series[(weighting, group)] = bt.daily[bt.daily.elapsed_session].set_index("date").net_return
    bench = dataset.get("benchmarks.csv")
    tr = bench[bench.kind == "total_return"] if not bench.empty else bench
    index_returns = {}
    for name in INDEX_PAIR:
        s = tr[tr.benchmark == name].set_index("date").level.sort_index() if not tr.empty else pd.Series(dtype=float)
        index_returns[name] = s.pct_change(fill_method=None).dropna()
    if any(s.empty for s in index_returns.values()):
        warnings.append("Official XK100/XU100 total-return series missing: index comparison not run")
    stage("h0_bootstrap")
    tests = {}
    for period, (a, b) in _periods(protocol, open_holdout).items():
        result = {}
        comparisons = {f"portfolio_{w}": (series[(w, "participation")], series[(w, "conventional")])
                       for w in ("market_cap", "equal")}
        comparisons.update({f"subgroup_{g}_vs_conventional": (series[(protocol.h0_weighting, g)],
                                                             series[(protocol.h0_weighting, "conventional")])
                            for g in ("overlap", "participation_only")})
        if not any(s.empty for s in index_returns.values()):
            comparisons["official_index_xk100_vs_xu100"] = tuple(index_returns[n] for n in INDEX_PAIR)
        for label, (p, c) in comparisons.items():
            both = pd.concat({"p": p, "c": c}, axis=1, join="inner")
            both = both[(both.index >= a) & (both.index <= b)]
            if len(both) < 2 * protocol.h0_bootstrap_block:
                result[label] = {"status": "insufficient_sessions", "sessions": len(both)}
                continue
            hurdle = (pd.Series(protocol.cash_return_daily, index=both.index) if rf is None
                      else rf.reindex(both.index))
            if hurdle.isna().any():
                result[label] = {"status": "incomplete_rf_coverage"}
                continue
            boot = paired_bootstrap(both.p, both.c, hurdle, protocol.h0_bootstrap_block, protocol.h0_bootstrap_reps,
                                    protocol.h0_alpha, annual=protocol.annual_sessions)
            result[label] = {"status": "computed", "first": both.index.min(), "last": both.index.max(),
                             "bootstrap": boot, "mean_difference_hac": mean_difference(both.p, both.c),
                             "decision": h0_decision(boot, protocol.h0_primary_risk, protocol.h0_margin_sharpe)}
        tests[period] = result
    # H0 fits nothing: once its settings are frozen the whole study is its primary sample (proposed)
    primary_period = "full_study" if open_holdout else "pre_holdout"
    primary = tests[primary_period].get(f"portfolio_{protocol.h0_weighting}", {})
    stage("h0_panel")
    panel = monthly_panel(prices, groups, dataset.get("sectors.csv"))
    panel_result = {}
    for period, (a, b) in _periods(protocol, open_holdout).items():
        part = panel[(pd.PeriodIndex(panel.month, freq="M").start_time >= a)
                     & (pd.PeriodIndex(panel.month, freq="M").end_time.normalize() <= b)]
        panel_result[period] = {"stock_months": len(part), "tests": panel_tests(part)}
    report = {"hypothesis": "H0 participation advantage", "holdout_opened": bool(open_holdout),
            "data_end_used": prices.date.max(),
            "settings": {k: getattr(protocol, k) for k in ("h0_weighting", "h0_primary_risk", "h0_margin_sharpe",
                                                            "h0_alpha", "h0_bootstrap_block", "h0_bootstrap_reps",
                                                            "rebalance_sessions", "max_stock_weight",
                                                            "commission_bps", "slippage_bps")},
            "group_audit": audit, "tests": tests,
            "primary_test": {"label": f"{primary_period} / portfolio_{protocol.h0_weighting}",
                             "decision": primary.get("decision")},
            "panel": panel_result, "warnings": warnings,
            "research_claim_status": "SOFTWARE_TEST_ONLY_NOT_EMPIRICAL_EVIDENCE"
            if dataset.manifest["dataset_kind"] == "synthetic" else "EMPIRICAL_RESULTS_REQUIRE_ACADEMIC_REVIEW"}
    returns = pd.DataFrame({f"{w}_{g}": s for (w, g), s in series.items()}).rename_axis("date").reset_index()
    return {"report": report, "returns": returns, "groups": groups, "panel": panel}


def write_h0(result, directory):
    import json
    from hashlib import sha256
    from pathlib import Path
    from .experiment import clean_json
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    files = {"h0_report.json": json.dumps(clean_json(result["report"]), ensure_ascii=False, indent=2,
                                          allow_nan=False).encode(),
             "h0_daily_returns.csv": result["returns"].to_csv(index=False).encode(),
             "h0_groups.csv": result["groups"].to_csv(index=False).encode(),
             "h0_monthly_panel.csv": result["panel"].to_csv(index=False).encode()}
    files["SHA256SUMS.txt"] = "".join(f"{sha256(b).hexdigest()}  {n}\n" for n, b in sorted(files.items())).encode()
    for name, raw in files.items():
        (path / name).write_bytes(raw)
