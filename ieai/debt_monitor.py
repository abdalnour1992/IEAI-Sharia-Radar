"""Debt monitor: an early warning between official TKBB reviews (researcher decision 01.12.2026, option A).

Daily, per stock, point in time:
  non-compliant debt and assets  latest KAFİF form (company-declared inputs of the official screen);
                                 between forms, quarterly statements update the LEVEL of gross borrowings
                                 and of cash + financial investments, keeping the non-compliant SHARE
                                 declared in the last form; before the first form, statements alone
                                 (an upper bound: participation finance and leases are not separable).
  denominator                    max(total assets, market value of the day)  (TKBB Standard No.1 §3.1)
  non-compliant income           latest KAFİF form
Breach (acts in AEWS): any ratio above its tolerance limit (33% -> 36.3%, 5% -> 5.5%), or a ratio
inside the tolerance band followed by a conventional bond issuance after the latest statement.
Watch (shown, no action): a ratio inside the tolerance band.
The monitor never overrides the official list; it only removes a stock from the AEWS-monitored portfolio
earlier than the next official review.
"""
import numpy as np
import pandas as pd

THRESHOLD = {"debt": .33, "assets": .33, "income": .05}
TOLERANCE = 0.10


def _asof(frame, sessions, cols):
    """Latest row usable at each session (available_at <= session), one symbol."""
    if frame is None or frame.empty:
        return pd.DataFrame(index=sessions, columns=cols, dtype=float)
    f = frame.sort_values(["available_at", "period_end"])
    rows, latest = [], pd.Timestamp.min
    for _, r in f.iterrows():                       # a late old report never overrides a newer period
        if r.period_end >= latest:
            rows.append(r); latest = r.period_end
    f = pd.DataFrame(rows).drop_duplicates("available_at", keep="last").set_index("available_at")
    return f[cols].reindex(f.index.union(sessions)).ffill().reindex(sessions)


def monitor(prices, shares, kafif=None, statements=None, events=None):
    """prices: date, symbol, close; shares: symbol, effective_from, shares_outstanding
    kafif: symbol, available_at, period_end, total_assets, noncompliant_debts, noncompliant_assets, noncompliant_income_pct
    statements: symbol, available_at, period_end, total_assets, gross_borrowings, cash_and_investments
    events: symbol, available_at, instrument   (instrument: conventional_bond | sukuk | other)"""
    # absent optional inputs arrive as empty frames without columns
    kafif = kafif if kafif is not None and len(kafif) else None
    statements = statements if statements is not None and len(statements) else None
    events = events if events is not None and len(events) else None
    out = []
    for sym, px in prices.groupby("symbol", sort=True):
        px = px.set_index("date").sort_index()
        s = px.index
        sh = shares[shares.symbol == sym].sort_values("effective_from").set_index("effective_from").shares_outstanding
        sh = sh[~sh.index.duplicated(keep="last")]
        mv = px.close * sh.reindex(s.union(sh.index)).ffill().reindex(s)
        k = _asof(kafif[kafif.symbol == sym] if kafif is not None else None, s,
                  ["period_end", "total_assets", "noncompliant_debts", "noncompliant_assets", "noncompliant_income_pct"])
        q = _asof(statements[statements.symbol == sym] if statements is not None else None, s,
                  ["period_end", "total_assets", "gross_borrowings", "cash_and_investments"])
        # KAFİF shares of gross borrowings / cash+investments at the form's period (from the same-period statement)
        st = statements[statements.symbol == sym] if statements is not None else pd.DataFrame()
        k_pe = pd.to_datetime(k.period_end)
        q_at_k = st.set_index("period_end")[["gross_borrowings", "cash_and_investments"]] if len(st) else pd.DataFrame()
        gb_k = k_pe.map(q_at_k.gross_borrowings) if len(q_at_k) else pd.Series(np.nan, index=s)
        ci_k = k_pe.map(q_at_k.cash_and_investments) if len(q_at_k) else pd.Series(np.nan, index=s)
        newer_q = pd.to_datetime(q.period_end) > k_pe
        debt_share = (k.noncompliant_debts / gb_k).where(gb_k > 0).clip(0, 1)
        asset_share = (k.noncompliant_assets / ci_k).where(ci_k > 0).clip(0, 1)
        basis = pd.Series("none", index=s)
        nc_debt = pd.Series(np.nan, index=s); nc_assets = pd.Series(np.nan, index=s); ta = pd.Series(np.nan, index=s)
        has_k = k.noncompliant_debts.notna()
        nc_debt[has_k], nc_assets[has_k], ta[has_k], basis[has_k] = k.noncompliant_debts, k.noncompliant_assets, k.total_assets, "kafif"
        upd = has_k & newer_q & debt_share.notna() & asset_share.notna()
        nc_debt[upd] = q.gross_borrowings[upd] * debt_share[upd]
        nc_assets[upd] = q.cash_and_investments[upd] * asset_share[upd]
        ta[upd] = q.total_assets[upd]; basis[upd] = "kafif_share_x_latest_quarter"
        approx = ~has_k & q.gross_borrowings.notna()
        nc_debt[approx], nc_assets[approx], ta[approx] = q.gross_borrowings[approx], q.cash_and_investments[approx], q.total_assets[approx]
        basis[approx] = "statements_upper_bound"
        denom = pd.concat([ta, mv], axis=1).max(axis=1)
        ratio = pd.DataFrame({"debt": nc_debt / denom, "assets": nc_assets / denom,
                              "income": k.noncompliant_income_pct / 100})
        limit = {c: THRESHOLD[c] * (1 + TOLERANCE) for c in THRESHOLD}
        above = pd.DataFrame({c: ratio[c] > limit[c] for c in ratio})
        band = pd.DataFrame({c: (ratio[c] > THRESHOLD[c]) & (ratio[c] <= limit[c]) for c in ratio})
        conv = pd.Series(False, index=s)
        if events is not None and len(events):
            ev = events[(events.symbol == sym) & (events.instrument == "conventional_bond")].available_at.drop_duplicates().sort_values()
            if len(ev):
                last_ev = pd.Series(ev.values, index=ev.values).reindex(s.union(ev.values)).ffill().reindex(s)
                last_stmt = pd.concat([pd.to_datetime(k.period_end), pd.to_datetime(q.period_end)], axis=1).max(axis=1)
                conv = last_ev.notna() & (last_ev > last_stmt)
        breach = above.any(axis=1) | (band.any(axis=1) & conv)
        reason = []
        for i in range(len(s)):
            parts = [f"{c} {ratio[c].iloc[i]:.1%} > {limit[c]:.1%}" for c in ratio if above[c].iloc[i]]
            if not parts and band.iloc[i].any() and conv.iloc[i]:
                parts = [f"{c} {ratio[c].iloc[i]:.1%} in tolerance band + conventional bond issued" for c in ratio if band[c].iloc[i]]
            reason.append("; ".join(parts))
        out.append(pd.DataFrame({"date": s, "symbol": sym, "debt_ratio": ratio.debt.values, "assets_ratio": ratio.assets.values,
                                 "income_ratio": ratio.income.values, "basis": basis.values,
                                 "debt_watch": band.any(axis=1).values, "debt_breach": breach.values,
                                 "debt_reason": reason}))
    return pd.concat(out, ignore_index=True)
