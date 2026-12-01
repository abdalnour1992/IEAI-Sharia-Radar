"""Compute IEACS indicators and scores on the study panel; write descriptive evidence only
(coverage, distributions, correlations). No returns or performance are evaluated here.
Usage: python run_ieacs.py PANELDIR SEGMENTS.csv XU100_TR.json OUTDIR EVIDENCEDIR REPLDIR

Sessions missing from the official XU100 TR series (24.04.2023) are filled with the member-based
replicated return for that session only (replicate_index.py; median daily error ~3 bps), so one
missing benchmark day does not void 63/252-session windows for every stock. Logged in the summary."""
import json, sys, pathlib
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))
from ieai.ieacs import stock_indicators, ieacs_scores, DIRECTION, DIMENSIONS

P, SEG, IDX, OUT, EV, REPL = map(pathlib.Path, sys.argv[1:7]); OUT.mkdir(parents=True, exist_ok=True); EV.mkdir(parents=True, exist_ok=True)
prices = pd.read_csv(P / "prices.csv", parse_dates=["date"])
shares = pd.read_csv(P / "shares.csv", parse_dates=["effective_from"])
ff = pd.read_csv(P / "free_float.csv", parse_dates=["date"])
meas = pd.read_csv(P / "market_measures.csv", parse_dates=["date"])
disc = pd.read_csv(P / "disclosures.csv", parse_dates=["period_end", "available_at"]) if (P / "disclosures.csv").exists() else None
d = pd.DataFrame(json.loads(IDX.read_text())["data"])
market = d.assign(date=pd.to_datetime(d.hisTs).dt.normalize()).set_index("date").clval.sort_index()
patched = []
miss = pd.read_csv(REPL / "XU100_sessions_missing_official.csv", parse_dates=["date"])
for _, r in miss.iterrows():
    prev = market[market.index < r.date]
    if len(prev):
        market.loc[r.date] = prev.iloc[-1] * (1 + r.rep_uncapped)
        patched.append({"date": str(r.date.date()), "replicated_return": round(float(r.rep_uncapped), 6)})
market = market.sort_index()

ind = stock_indicators(prices, market, shares, ff, meas, disc)
seg = pd.read_csv(SEG, encoding="utf-8-sig", parse_dates=["from (inclusive)", "to (inclusive)"])
seg.columns = ["symbol", "index", "ticker", "from", "to"]
dates = pd.DatetimeIndex(sorted(prices.date.unique()))
mem = []
for _, r in seg.iterrows():
    dd = dates[(dates >= r["from"]) & (dates <= r["to"])]
    mem.append(pd.DataFrame({"date": dd, "symbol": r.symbol, "index": r["index"]}))
mem = pd.concat(mem)
grp = mem.groupby(["date", "symbol"])["index"].agg(lambda s: "both" if s.nunique() == 2 else ("participation" if s.iloc[0] == "XK100" else "conventional")).rename("group").reset_index()
traded = prices[["date", "symbol"]]
universe = grp.merge(traded, on=["date", "symbol"])          # members with a quote that day
sc = ieacs_scores(ind, universe).merge(grp, on=["date", "symbol"], how="left")
sc.to_csv(OUT / "ieacs_scores.csv.gz", index=False)

study = sc[sc.date >= "2021-11-12"]
cov = study.groupby("date").agg(members=("symbol", "size"), scored=("IEACS", lambda s: s.notna().sum()))
cov["share"] = cov.scored / cov.members
ind_cov = {c: round(float(study[c].notna().mean()), 4) for c in list(DIRECTION) + DIMENSIONS + ["IEACS"]}
desc = study[list(DIRECTION)].describe(percentiles=[.05, .5, .95]).T.round(6)
desc.to_csv(EV / "indicator_distribution.csv")
corr_ind = study[list(DIRECTION)].corr(method="spearman").round(3); corr_ind.to_csv(EV / "indicator_spearman.csv")
corr_dim = study[DIMENSIONS + ["IEACS"]].corr(method="spearman").round(3); corr_dim.to_csv(EV / "dimension_spearman.csv")
by_group = study.groupby("group")[DIMENSIONS + ["IEACS"]].mean().round(2); by_group.to_csv(EV / "scores_by_group.csv")
cov.reset_index().to_csv(EV / "daily_coverage.csv", index=False)
stab = (study.pivot(index="date", columns="symbol", values="IEACS"))
monthly = stab.resample("ME").last()
persist = [monthly.iloc[i].corr(monthly.iloc[i + 1], method="spearman") for i in range(len(monthly) - 1)]
summary = {"benchmark_sessions_patched": patched, "rows_scored_universe": int(len(study)), "dates": int(study.date.nunique()),
           "indicator_coverage": ind_cov,
           "daily_scored_share": {"min": round(float(cov.share.min()), 3), "median": round(float(cov.share.median()), 3),
                                  "from_2022_11_min": round(float(cov.loc["2022-11-01":, "share"].min()), 3)},
           "monthly_rank_persistence_spearman_median": round(float(np.nanmedian(persist)), 3),
           "scores_by_group_mean": by_group.to_dict(orient="index")}
(EV / "ieacs_run_summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
print(json.dumps(summary, indent=1, ensure_ascii=False)); print(corr_dim); print(corr_ind)
