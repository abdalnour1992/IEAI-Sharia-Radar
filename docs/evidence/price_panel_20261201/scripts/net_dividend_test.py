"""Rebuild member total returns with cash dividends net of Turkish withholding tax
(10%, 15% from 22.12.2024) on bulletin-flagged dividend days (flag contains 06).
Usage: python net_dividend_test.py AUDIT_MERGED.csv.gz PANELDIR OUTPANEL"""
import sys, shutil, pathlib
import numpy as np, pandas as pd
A, P, O = sys.argv[1], pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3]); O.mkdir(exist_ok=True)
m = pd.read_csv(A, parse_dates=["date"], low_memory=False).sort_values(["symbol", "date"])
flag = m.corporate_action_flag.astype(str)
div = flag.str.contains("6") & (m.f < 1) & ~m.manual_factor.astype(bool)
w = np.where(m.date >= pd.Timestamp("2024-12-22"), 0.15, 0.10)
m["f_net"] = np.where(div, 1 - (1 - m.f) * (1 - w), m.f)
m["g"] = np.where(m.raw_ret.isna(), 1.0, (1 + m.raw_ret) / m.f_net)
m["tr_net"] = m.groupby("symbol").g.cumprod() * m.groupby("symbol").close.transform("first")
p = pd.read_csv(P / "prices.csv", parse_dates=["date"]).merge(m[["symbol", "date", "tr_net"]], on=["symbol", "date"])
p.assign(total_return_close=p.tr_net.round(8)).drop(columns="tr_net").to_csv(O / "prices.csv", index=False)
shutil.copy(P / "free_float.csv", O / "free_float.csv")
print("dividend events treated as net:", int(div.sum()))
