"""Parse the as-published annual statement items from a KAP financial-report page.

The page renders the XBRL statements as rows: element id (e.g. ifrs-full_Assets|role), Turkish label,
English label, optional footnote reference, current-period value, prior-period value. Rows are read by
XBRL element, never by searching across rows, and scaled by the page's "Sunum Para Birimi"
(TL, 1.000 TL or 1.000.000 TL) to full TL."""
import re, sys, json

NUM = re.compile(r"^\(?-?\d[\d\.]*(,\d+)?\)?$")
ELEMENTS = {
    "total_assets": "ifrs-full_Assets",
    "equity_parent": "ifrs-full_EquityAttributableToOwnersOfParent",
    "revenue": "ifrs-full_Revenue",
    "gross_profit": "ifrs-full_GrossProfit",
    "general_admin": "ifrs-full_AdministrativeExpense",
    "marketing": "kap-fr_MarketingExpense",
    "research": "ifrs-full_ResearchAndDevelopmentExpense",
    "finance_costs": "ifrs-full_FinanceCosts",
    # debt-monitor items (statements_q): gross borrowings and cash + financial investments
    "current_borrowings": "kap-fr_CurrentBorowings",            # element name is misspelled in the KAP taxonomy
    "current_portion_noncurrent_borrowings": "kap-fr_CurrentPortionOfNoncurrentBorrowings",
    "noncurrent_borrowings": "ifrs-full_LongtermBorrowings",
    "cash": "ifrs-full_CashAndCashEquivalents",
    "current_financial_investments": "kap-fr_CurrentFinancialInvestments",
    "noncurrent_financial_investments": "kap-fr_NoncurrentFinancialInvestments",
}
UNITS = {"TL": 1.0, "1.000 TL": 1e3, "1.000.000 TL": 1e6}


def tokens(path):
    t = open(path, encoding="utf-8", errors="ignore").read()
    t = t.replace("\\u003c", "<").replace("\\u003e", ">").replace('\\"', '"').replace("\\u0026", "&")
    t = t.replace("\\r\\n", "\n").replace("\\n", "\n")
    return [x.strip() for x in re.sub(r"<[^>]+>", "\n", t).split("\n") if x.strip()]


def num(s):
    neg = s.startswith("(") or s.startswith("-")
    v = float(s.strip("()-").replace(".", "").replace(",", "."))
    return -v if neg else v


def parse(path):
    tk = tokens(path)
    units = {tk[i + 1] for i, x in enumerate(tk[:-1]) if x == "Sunum Para Birimi" and tk[i + 1] in UNITS}
    out = {"unit": "|".join(sorted(units)) or None}
    if len(units) != 1:
        out["error"] = "unit_not_unique"; return out
    scale = UNITS[units.pop()]
    starts = [i for i, x in enumerate(tk) if "|http" in x or x.endswith("|")]
    for a, b in zip(starts, starts[1:] + [len(tk)]):
        element = tk[a].split("|")[0]
        field = next((f for f, e in ELEMENTS.items() if e == element), None)
        if field is None or field in out:
            continue
        nums = [num(x) for x in tk[a + 3:b] if NUM.match(x)]
        if len(nums) >= 2:                       # a leading numeric footnote reference is dropped
            out[field], out[field + "_prior"] = nums[-2] * scale, nums[-1] * scale
    return out


if __name__ == "__main__":
    print(json.dumps(parse(sys.argv[1]), indent=1))
