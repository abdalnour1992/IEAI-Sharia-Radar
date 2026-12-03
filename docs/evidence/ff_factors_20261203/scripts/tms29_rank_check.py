"""TMS 29 check: ratio of KAFİF total assets (as published) to İş Yatırım total assets for the same period.
A ratio that is identical across firms in a period means İş restated that period with one common factor,
so cross-sectional ranks (all a Fama-French sort uses) equal those of the published values.
Usage: python tms29_rank_check.py kafif.csv statements_q.csv OUT.csv"""
import sys, pandas as pd
k, s = pd.read_csv(sys.argv[1]), pd.read_csv(sys.argv[2])
m = k.merge(s, on=["symbol", "period_end"], suffixes=("_kafif", "_isy"))
m = m[(m.total_assets_kafif > 0) & (m.total_assets_isy > 0)]
m["ratio"] = m.total_assets_kafif / m.total_assets_isy
m["dev"] = m.ratio / m.groupby("period_end").ratio.transform("median") - 1
q = m.groupby("period_end").agg(firms=("ratio", "size"), p10=("ratio", lambda x: x.quantile(.1)),
                                median=("ratio", "median"), p90=("ratio", lambda x: x.quantile(.9)),
                                share_within_1pct=("dev", lambda x: (x.abs() <= .01).mean()))
q[q.firms >= 15].round(4).to_csv(sys.argv[3])
print(q[q.firms >= 15].round(3).to_string())
