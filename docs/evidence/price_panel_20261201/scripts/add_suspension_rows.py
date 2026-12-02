"""Explicit rows for stock-specific suspensions (engine convention, 02.12.2026).

A held stock whose trading is suspended while the market is open cannot be sold and is valued at its
last official close, as the index does. The engine needs that day as an explicit record:
is_tradable=False, close and total_return_close = last official values, volume and value 0.
Market-wide closures (no stock traded) are not sessions and get no row.
Usage: add_suspension_rows.py PRICES NO_TRADE_DAYS OUT_PRICES OUT_LOG
"""
import sys
import pandas as pd

prices_path, nt_path, out_path, log_path = sys.argv[1:5]
px = pd.read_csv(prices_path, parse_dates=["date"])
nt = pd.read_csv(nt_path, parse_dates=["date"])
sessions = set(px.date.unique())
stock_specific = nt[nt.date.isin(sessions)].copy()
rows = []
for r in stock_specific.itertuples(index=False):
    hist = px[(px.symbol == r.symbol) & (px.date < r.date)]
    future = px[(px.symbol == r.symbol) & (px.date > r.date)]
    if hist.empty or future.empty:          # not listed yet / no longer listed: never invented
        continue
    if ((px.symbol == r.symbol) & (px.date == r.date)).any():
        continue
    last = hist.iloc[-1]
    rows.append({"date": r.date, "symbol": r.symbol, "close": last.close,
                 "total_return_close": last.total_return_close, "volume": 0, "value_traded_try": 0.0,
                 "is_tradable": False, "last_trade_date": last.date.date(), "market": r.market})
added = pd.DataFrame(rows)
out = pd.concat([px, added.drop(columns=["last_trade_date", "market"])], ignore_index=True).sort_values(["date", "symbol"])
out.to_csv(out_path, index=False, date_format="%Y-%m-%d")
added.to_csv(log_path, index=False, date_format="%Y-%m-%d")
closed = sorted(set(nt.date) - sessions)
print(f"no-trade rows {len(nt)}; market-closure dates {len(closed)}; stock-specific rows added {len(added)}")
