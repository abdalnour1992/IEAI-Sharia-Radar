"""Sharia activity filter (TKBB Standard No.1 §1.1) and the per-session Sharia status shown to users.

Status precedence for each (date, symbol):
  1. non_compliant  activity prohibited by §1.1 (interest-based finance, alcohol, tobacco, gambling, ...)
  2. non_compliant  not on the official TKBB screening outcome that day (eligibility attestations)
  3. warning        officially compliant, but the debt monitor sees a breach before the next official review
  4. compliant
non_compliant stocks are removed from the IEACS ranking and from every portfolio; warning stocks are
removed only from the AEWS-monitored strategy. The activity screen is a second, explainable check: a
conflict with the official list (official says compliant, activity says prohibited) is reported.
"""
import re
import pandas as pd

# §1.1 prohibited activities -> (category, Arabic reason, English reason)
CATEGORIES = {
    "interest_finance": ("تمويل ربوي (مصارف وتأمين وتأجير وتمويل ووساطة تقليدية)", "interest-based finance"),
    "alcohol": ("إنتاج المشروبات الكحولية أو تجارتها", "alcoholic drinks"),
    "tobacco": ("إنتاج التبغ أو تجارته", "tobacco"),
    "gambling": ("القمار وما في حكمه", "gambling"),
    "review_conglomerate": ("مجموعة تملك نشاطاً محظوراً جوهرياً (مصرف تقليدي أو خمور أو وساطة)", "group with a material prohibited subsidiary"),
    "review_hospitality": ("فندقة أو ترفيه: يُحكم عليه بالقائمة الرسمية", "hospitality/entertainment: decided by the official list"),
}
PROHIBITED_SUBSECTORS = {"BANKALAR", "SİGORTA ŞİRKETLERİ", "FİNANSAL KİRALAMA VE FAKTORİNG ŞİRKETLERİ",
                         "ARACI KURUMLAR", "FİNANSMAN ŞİRKETLERİ"}
# interest-free by charter: participation bank, participation savings-finance company
PARTICIPATION_FINANCE = {"ALBRK", "KTLEV"}
TITLE_RULES = [
    (r"\bBİRA|ŞARAP|İÇKİ|RAKI\b", "alcohol"),
    (r"TÜTÜN|SİGARA", "tobacco"),
    (r"ŞANS OYUN|BAHİS|KUMAR", "gambling"),
    (r"KATILIM|TEKAFÜL|FAİZSİZ", "participation"),
]
# Groups whose material subsidiary is prohibited (publicly known structure); the official list decides,
# this only explains a red status.
CONGLOMERATES = {"KCHOL": "Yapı Kredi Bankası (conventional bank)", "SAHOL": "Akbank (conventional bank)",
                 "AGHOL": "Anadolu Efes (brewery)", "GLYHO": "Global Menkul Değerler (conventional brokerage)"}


def classify_activity(symbol, sub_sector="", main_sector="", title=""):
    """Return (activity_status, category) with activity_status in {prohibited, review, permissible}."""
    title = (title or "").upper()
    if symbol in PARTICIPATION_FINANCE:
        return "permissible", "participation_finance"
    for pattern, cat in TITLE_RULES:
        if re.search(pattern, title):
            if cat == "participation":
                return "permissible", "participation_finance"
            return "prohibited", cat
    if sub_sector in PROHIBITED_SUBSECTORS:
        return "prohibited", "interest_finance"
    if symbol in CONGLOMERATES:
        return "review", "review_conglomerate"
    if main_sector == "OTELLER VE LOKANTALAR":
        return "review", "review_hospitality"
    return "permissible", ""


def activity_screen(sectors):
    """sectors: symbol, main_sector, sub_sector, kap_title (sectors.csv). One row per symbol."""
    rows = []
    for _, r in sectors.iterrows():
        status, cat = classify_activity(r.symbol, r.get("sub_sector", "") if pd.notna(r.get("sub_sector", "")) else "",
                                        r.get("main_sector", "") or "", r.get("kap_title", "") if pd.notna(r.get("kap_title", "")) else "")
        ar, en = CATEGORIES.get(cat, ("", ""))
        if cat == "review_conglomerate":
            en = f"{en}: {CONGLOMERATES[r.symbol]}"
        rows.append({"symbol": r.symbol, "activity_status": status, "activity_category": cat,
                     "activity_reason_ar": ar, "activity_reason_en": en})
    return pd.DataFrame(rows)


def sharia_status(panel, activity, debt=None):
    """panel: date, symbol, eligible (official TKBB outcome). debt: date, symbol, debt_breach, debt_reason.
    Returns panel + sharia_status, sharia_reason_ar/en, activity columns, and conflicts flag."""
    p = panel[["date", "symbol", "eligible"]].merge(activity, on="symbol", how="left")
    p["activity_status"] = p.activity_status.fillna("permissible")
    if debt is not None and len(debt):
        p = p.merge(debt[["date", "symbol", "debt_breach", "debt_reason"]], on=["date", "symbol"], how="left")
    else:
        p["debt_breach"], p["debt_reason"] = False, ""
    p["debt_breach"] = p.debt_breach.fillna(False).astype(bool)
    prohibited = p.activity_status == "prohibited"
    official = p.eligible.fillna(False).astype(bool)
    p["sharia_status"] = "compliant"
    p.loc[official & p.debt_breach, "sharia_status"] = "warning"
    p.loc[~official | prohibited, "sharia_status"] = "non_compliant"
    p["sharia_reason_ar"] = ""
    p["sharia_reason_en"] = ""
    p.loc[prohibited, "sharia_reason_ar"] = "نشاط محظور: " + p.activity_reason_ar
    p.loc[prohibited, "sharia_reason_en"] = "prohibited activity: " + p.activity_reason_en
    other = ~prohibited & ~official
    note_ar = p.activity_reason_ar.fillna("")
    note_en = p.activity_reason_en.fillna("")
    p.loc[other, "sharia_reason_ar"] = "لم يجتز الفحص الرسمي وفق معيار TKBB" + note_ar[other].map(lambda s: f" — {s}" if s else "")
    p.loc[other, "sharia_reason_en"] = "not on the official TKBB screening outcome" + note_en[other].map(lambda s: f" — {s}" if s else "")
    warn = p.sharia_status == "warning"
    p.loc[warn, "sharia_reason_ar"] = "تحذير مديونية قبل المراجعة الرسمية: " + p.loc[warn, "debt_reason"].fillna("")
    p.loc[warn, "sharia_reason_en"] = "debt early warning: " + p.loc[warn, "debt_reason"].fillna("")
    p["official_activity_conflict"] = official & prohibited
    return p


# ---------------------------------------------------------------- display (Streamlit lab)
STATUS_LABEL = {"ar": {"compliant": "متوافق", "warning": "تحذير مديونية", "non_compliant": "غير متوافق"},
                "en": {"compliant": "Compliant", "warning": "Debt warning", "non_compliant": "Non-compliant"},
                "tr": {"compliant": "Uygun", "warning": "Borç uyarısı", "non_compliant": "Uygun değil"}}
COLUMNS = {"ar": ["السهم", "الحالة الشرعية", "السبب", "درجة IEACS", "نسبة الدين المرصودة", "نسبة الأصول بفائدة"],
           "en": ["Stock", "Sharia status", "Reason", "IEACS", "Monitored debt ratio", "Interest-bearing assets ratio"],
           "tr": ["Hisse", "Şer'i durum", "Gerekçe", "IEACS", "İzlenen borç oranı", "Faizli varlık oranı"]}
COLORS = {"non_compliant": "background-color: #fbebeb; color: #b42318; font-weight: 600",   # red
          "warning": "background-color: #f9eeda; color: #8a5a00",                           # amber
          "compliant": "background-color: #e5f4e4; color: #1e6b2a"}                         # green


def status_view(sharia, date, language="ar", scores=None, monitor=None):
    """One row per stock on `date`, ordered compliant -> warning -> non-compliant, localised."""
    d = sharia[sharia.date == pd.Timestamp(date)].copy()
    if scores is not None and "IEACS" in scores:
        d = d.merge(scores[["date", "symbol", "IEACS"]], on=["date", "symbol"], how="left")
    else:
        d["IEACS"] = float("nan")
    if monitor is not None and len(monitor):
        d = d.merge(monitor[["date", "symbol", "debt_ratio", "assets_ratio"]], on=["date", "symbol"], how="left")
    else:
        d["debt_ratio"], d["assets_ratio"] = float("nan"), float("nan")
    order = {"compliant": 0, "warning": 1, "non_compliant": 2}
    d = d.sort_values(["sharia_status", "IEACS"], key=lambda c: c.map(order) if c.name == "sharia_status" else -c.fillna(-1))
    reason = d.sharia_reason_ar if language == "ar" else d.sharia_reason_en
    view = pd.DataFrame({"symbol": d.symbol.values, "status": d.sharia_status.values,
                         "label": d.sharia_status.map(STATUS_LABEL[language]).values, "reason": reason.values,
                         "IEACS": d.IEACS.round(1).values, "debt": (100 * d.debt_ratio).round(1).values,
                         "assets": (100 * d.assets_ratio).round(1).values})
    return view


def styled(view, language="ar"):
    """Red for non-compliant, amber for debt warnings, green for compliant (Pandas Styler)."""
    shown = view.drop(columns=["status"])
    shown.columns = COLUMNS[language]
    colors = view.status.map(COLORS).tolist()
    return shown.style.apply(lambda row: [colors[row.name]] * len(row), axis=1)
