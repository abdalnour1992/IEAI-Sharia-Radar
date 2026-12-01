"""Audit İş Yatırım corporate-action factors against the official bulletin flag
(OZSERMAYE HALI / CORPORATE ACTION), and list quote gaps and no-trade episodes.

Usage: python audit_corporate_actions.py PANELDIR CA_FLAGS.csv SEGMENTS.csv OUTDIR
  CA_FLAGS.csv from extract_ca_flag.py. Writes:
  corporate_action_audit.csv      every İş event and every flagged day, with the match status
  corporate_action_audit_summary.json
  no_trade_episodes.csv           consecutive no-trade bulletin rows (excl. the Feb-2023 closure)
"""
import json, sys, pathlib
import pandas as pd

PANEL, FLAGS, SEG, OUT = map(pathlib.Path, sys.argv[1:5]); OUT.mkdir(parents=True, exist_ok=True)
d = pd.read_csv(PANEL / "daily_checks.csv.gz", parse_dates=["date"])
c = pd.read_csv(FLAGS, parse_dates=["date"], dtype={"corporate_action_flag": str})
m = d.merge(c[["date", "code", "corporate_action_flag"]], on=["date", "code"], how="left")
m["flag"] = m.corporate_action_flag.notna()
nxt = m.groupby("symbol").flag.shift(1).fillna(False).astype(bool) & m.groupby("symbol").event.shift(1).fillna(False).astype(bool)

def status(r, repeat):
    if r.event and r.flag: return "matched"
    if r.event: return "isy_event_without_flag"
    if r.isy_factor_rejected: return "isy_factor_rejected_no_flag"
    if repeat: return "flag_repeated_day_after_event"
    if r.f < 1 and "06" in r.corporate_action_flag: return "small_dividend_applied_below_threshold"
    if r.corporate_action_flag in ("04", "05"): return "value_neutral_capital_reduction_or_merger"
    if pd.isna(r.raw_ret): return "first_row_in_window"
    return "flag_without_isy_factor"

a = m[m.event | m.flag | m.isy_factor_rejected].copy()
a["status"] = [status(r, nxt.loc[i]) for i, r in a.iterrows()]
a[["symbol", "date", "code", "corporate_action_flag", "raw_ret", "isy_f_original", "f", "adj_ret",
   "breach", "event", "isy_factor_rejected", "manual_factor", "status"]].round(6).to_csv(
    OUT / "corporate_action_audit.csv", index=False)
summary = {"isy_events": int(m.event.sum()), "official_flags_on_panel_rows": int(m.flag.sum()),
           "status_counts": a.status.value_counts().to_dict(),
           "flag_codes_inferred": {"01": "rights issue (bedelli)", "03": "bonus issue (bedelsiz)",
                                   "06": "cash dividend", "04": "capital reduction (e.g. cancelled treasury shares)",
                                   "05": "merger (absorption)", "99": "other (POLHO 2025 partial demerger)"}}
(OUT / "corporate_action_audit_summary.json").write_text(json.dumps(summary, indent=1))

# no-trade episodes
nt = pd.read_csv(PANEL / "no_trade_days.csv", parse_dates=["date"])
nt = nt[~nt.date.between("2023-02-08", "2023-02-14")].sort_values(["symbol", "date"])
cal = sorted(set(d.date))
pos = {t: i for i, t in enumerate(cal)}
nt["k"] = nt.date.map(lambda t: pos.get(t, -10**6))
nt["grp"] = (nt.groupby("symbol").k.diff() != 1).cumsum()
ep = nt.groupby(["symbol", "grp"]).agg(start=("date", "min"), end=("date", "max"), rows=("date", "size"),
                                       market=("market", "last")).reset_index().drop(columns="grp")
ep.to_csv(OUT / "no_trade_episodes.csv", index=False)
print(json.dumps(summary, indent=1)); print("no-trade episodes:", len(ep), "max rows:", int(ep.rows.max()))
