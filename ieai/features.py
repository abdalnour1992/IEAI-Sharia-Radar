"""Backward-looking risk inputs, and separately stored forward event labels."""
import numpy as np
import pandas as pd

FEATURES = ["max_drawdown", "downside_volatility", "amihud", "abnormal_turnover"]
SECTOR_RANK_MIN_GROUP = 5   # a sector with fewer eligible stocks that day is ranked market-wide


MARKET_FEATURE = "market_downside_volatility"


def model_features(protocol):
    """Columns the risk model uses. downside_vol (ML_RISK_SPEC.md): the four raw inputs plus the
    market's downside volatility. loss_event: raw inputs, or their within-sector ranks."""
    if protocol.model_target == "downside_vol":
        return FEATURES + [MARKET_FEATURE]
    return [f"{c}_sector_rank" for c in FEATURES] if protocol.feature_standardization == "sector_rank" else FEATURES


def sector_ranks(panel, sectors):
    """Percentile rank (0-1] of each model input within its KAP analysis sector on each session,
    among eligible stocks with a finite value. Raw columns are kept for the panel model and the
    rules-based comparison. A sector with fewer than SECTOR_RANK_MIN_GROUP such stocks that day is
    ranked against all eligible stocks instead; ineligible rows get no rank."""
    out = panel.copy()
    sector = out.symbol.map(sectors.set_index("symbol").analysis_sector) if len(sectors) else pd.Series(index=out.index, dtype=object)
    out["_sector"] = sector.fillna("UNCLASSIFIED")
    for col in FEATURES:
        ok = out.eligible & np.isfinite(out[col])
        v = out[col].where(ok)
        size = ok.groupby([out.date, out._sector]).transform("sum")
        within = v.groupby([out.date, out._sector]).rank(method="average", pct=True)
        market = v.groupby(out.date).rank(method="average", pct=True)
        out[f"{col}_sector_rank"] = within.where(size >= SECTOR_RANK_MIN_GROUP, market).where(ok)
    return out.drop(columns="_sector")


def _drawdown(values):
    peaks = np.maximum.accumulate(values)
    return float(np.max(1 - values / peaks))


def _market_level(dataset, sessions):
    bench = dataset.get("benchmarks.csv")
    market = bench[(bench.benchmark == "BIST_100") & (bench.kind == "total_return")] if not bench.empty else bench
    if market.empty:
        from .data import DataError
        raise DataError("event_definition=market_relative requires the BIST_100 total-return benchmark")
    return market.set_index("date").level.reindex(sessions).to_numpy()


def feature_panel(dataset, eligibility, protocol):
    prices = dataset.get("prices.csv")
    sessions = pd.DatetimeIndex(sorted(prices.date.unique()))
    # market_relative: the loss is measured on the stock's wealth relative to XU100 total return, so a
    # market-wide fall is not a stock-specific loss event (researcher decision 03.12.2026, v1.1).
    market = _market_level(dataset, sessions) if protocol.event_definition == "market_relative" else None
    market_dsv = None
    if protocol.model_target == "downside_vol":
        m = pd.Series(_market_level(dataset, sessions), index=sessions).pct_change(fill_method=None)
        market_dsv = np.sqrt((np.minimum(m - protocol.downside_target_daily, 0) ** 2)
                             .rolling(protocol.lookback, min_periods=protocol.lookback).mean())
    output = []
    for symbol, frame in prices.groupby("symbol", sort=True):
        frame = frame.set_index("date").reindex(sessions)
        frame["symbol"] = symbol
        facts = eligibility[eligibility.symbol == symbol].set_index("date").reindex(sessions)
        returns = frame.total_return_close.pct_change(fill_method=None)
        downside = np.minimum(returns - protocol.downside_target_daily, 0) ** 2
        frame["downside_volatility"] = np.sqrt(downside.rolling(protocol.lookback, min_periods=protocol.lookback).mean())
        frame["max_drawdown"] = frame.total_return_close.rolling(protocol.lookback, min_periods=protocol.lookback).apply(_drawdown, raw=True)
        valid_value = frame.value_traded_try.where(frame.value_traded_try > 0)
        frame["amihud"] = (returns.abs() / valid_value).rolling(protocol.lookback, min_periods=protocol.lookback).mean()
        turnover = frame.volume / facts.shares_outstanding
        frame["abnormal_turnover"] = turnover - turnover.shift(1).rolling(protocol.lookback, min_periods=protocol.lookback).mean()
        if market_dsv is not None:
            frame[MARKET_FEATURE] = market_dsv.to_numpy()
        frame["eligible"] = facts.eligible.fillna(False).astype(bool)
        frame["market_cap"] = facts.market_cap
        frame["eligibility_reason"] = facts.reason
        frame["target_event"] = np.nan
        frame["forward_loss"] = np.nan
        frame["label_end"] = pd.NaT
        frame["forward_downside_vol"] = np.nan
        if market_dsv is not None:
            # target (ML_RISK_SPEC.md): realised downside semi-deviation of the next `horizon` daily returns
            sq = (np.minimum(returns - protocol.downside_target_daily, 0) ** 2).to_numpy()
            ok = np.isfinite(sq)
            fwd = pd.Series(np.where(ok, sq, 0.0)).rolling(protocol.horizon).sum().shift(-protocol.horizon).to_numpy()
            cnt = pd.Series(ok.astype(float)).rolling(protocol.horizon).sum().shift(-protocol.horizon).to_numpy()
            frame["forward_downside_vol"] = np.where(cnt == protocol.horizon, np.sqrt(fwd / protocol.horizon), np.nan)
        wealth = frame.total_return_close.to_numpy()
        if market is not None:
            wealth = wealth / market
        for i in range(len(frame) - protocol.horizon):
            future = wealth[i + 1:i + 1 + protocol.horizon]
            if np.isfinite(wealth[i]) and np.isfinite(future).all():
                # Loss relative to decision-date wealth, not future peak-to-trough MDD.
                loss = max(0.0, float(1 - future.min() / wealth[i]))
                frame.iloc[i, frame.columns.get_loc("forward_loss")] = loss
                frame.iloc[i, frame.columns.get_loc("target_event")] = float(loss >= protocol.loss_threshold)
                frame.iloc[i, frame.columns.get_loc("label_end")] = sessions[i + protocol.horizon]
        frame.index.name = "date"
        output.append(frame.reset_index())
    result = pd.concat(output, ignore_index=True)
    result["label_end"] = pd.to_datetime(result.label_end)
    # No imputation of absent quotes, shares, eligibility or zero-volume liquidity.
    return result.sort_values(["date", "symbol"]).reset_index(drop=True)
