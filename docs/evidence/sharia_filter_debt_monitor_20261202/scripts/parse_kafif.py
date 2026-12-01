"""Parse KAP 'Katılım Finansı İlkeleri Bilgi Formu' (KAFİF) PDFs: the company-submitted inputs of the
official TKBB/BIST participation screen.
Extracts the summary block: period, consolidation, activity/privilege answers, non-compliant income ratio (%),
non-compliant assets amount (4E-4F), non-compliant debts amount (5H-5I), and totals where printed.
Usage: python parse_kafif.py PDFDIR OUT.csv"""
import re, sys, glob, pathlib
import pandas as pd
from pypdf import PdfReader

def num(s):
    s = s.strip().replace(".", "").replace(",", ".")
    try: return float(s)
    except ValueError: return None

def parse(path):
    text = "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
    flat = re.sub(r"[ \t]+", " ", text)
    out = {"disclosure_index": int(pathlib.Path(path).stem)}
    m = re.search(r"yayınlanma tarihi ve saati:\s*([\d.]+ [\d:]+)", flat); out["published_at"] = m.group(1) if m else None
    m = re.search(r"Finansal Tablo Yılı / Dönemi\s*(\d{4})\s*/\s*([^\n]+)", flat)
    out["fs_year"], out["fs_period"] = (int(m.group(1)), m.group(2).strip()) if m else (None, None)
    m = re.search(r"Finansal Tablo Niteliği\s*([^\n]+)", flat); out["consolidation"] = m.group(1).strip() if m else None
    m = re.search(r"Sunum Para Birimi\s*([^\n]+)", flat); out["currency"] = m.group(1).strip() if m else None
    m = re.search(r"faaliyet alanları arasında Katılım Finans\w* İlkelerine uygun\s*olmayan faaliyet yer alıyor mu\?\s*(EVET|HAYIR)", flat, re.S)
    out["noncompliant_activity_in_articles"] = m.group(1) if m else None
    m = re.search(r"2\) Şirket esas sözleşmesinde Katılım Finans İlkelerine uygun olmayan imtiyaz bulunuyor mu\?\s*(EVET|HAYIR)", flat, re.S)
    out["noncompliant_privilege"] = m.group(1) if m else None
    m = re.search(r"Uygun Olmayan Gelirlerinin Oranı \(%\).*?\*\s*100\s*(-?[\d.,]+)", flat, re.S)
    out["noncompliant_income_pct"] = num(m.group(1)) if m else None
    # form since 2024: ratios printed directly (denominator: total assets), plus two further questions
    m = re.search(r"Uygun Olmayan Varlıklarının Oranı \(%\).*?\*\s*100\s*(-?[\d.,]+)", flat, re.S)
    out["noncompliant_assets_pct_of_ta"] = num(m.group(1)) if m else None
    m = re.search(r"Uygun Olmayan Borçlarının Oranı \(%\).*?\*\s*100\s*(-?[\d.,]+)", flat, re.S)
    out["noncompliant_debts_pct_of_ta"] = num(m.group(1)) if m else None
    m = re.search(r"Standart madde 1\.5 ve Rehber madde 1\.D'de tanımlanan eylemleri desteklediğine ilişkin bir açıklama ve/veya karar bulunuyor mu\?\s*(EVET|HAYIR)", flat, re.S)
    out["supports_section_1_5_actions"] = m.group(1) if m else None
    m = re.search(r"doğrudan Katılım Finansı İlkelerine aykırı kabul edilen faaliyetleri ve/veya geliri bulunuyor mu\?\s*(EVET|HAYIR)", flat, re.S)
    out["direct_noncompliant_activity"] = m.group(1) if m else None
    m = re.search(r"Uygun Olmayan Varlıklarının Tutarı \(4E-4F\)\s*(-?[\d.,]+)", flat)
    out["noncompliant_assets"] = num(m.group(1)) if m else None
    m = re.search(r"Uygun Olmayan Borçlarının Tutarı \(5H-5I\)\s*(-?[\d.,]+)", flat)
    out["noncompliant_debts"] = num(m.group(1)) if m else None
    for key, pat in [("total_assets", r"Toplam Varlıklar\s+(-?[\d.,]+)"),
                     ("gross_borrowings_h_total", r"5\) Katılım Finans İlkelerine Uygun Olmayan Borçlar \(H-I\).*?TOPLAM\s+(-?[\d.,]+)"),
                     ("lease_liabilities", r"1\) Kiralama işlemlerinden borçlar.*?\)\s+(-?[\d.,]+)"),
                     ("participation_bank_loans", r"Katılım bankalarından alınmış krediler\s+(-?[\d.,]+)"),
                     ("sukuk_issued", r"Kira sertifikası, sukuk vb\. faizsiz finansal araçlarda yapılmış ihraçlar\s+(-?[\d.,]+)"),
                     ("interest_free_deposits_and_sukuk", r"4\) Katılım esaslı yatırım araçlarındaki.*?tutarlar\s+(-?[\d.,]+)")]:
        m = re.search(pat, flat, re.S)
        out[key] = num(m.group(1)) if m else None
    m = re.search(r"\n\s*([A-ZÇĞİÖŞÜ0-9 .,&'-]+(?:A\.Ş\.|T\.A\.Ş\.|A\.O\.|T\.A\.O\.))\s*\n\s*KATILIM FİNANS", text)
    out["company"] = m.group(1).strip() if m else None
    return out

if __name__ == "__main__":
    rows = [parse(f) for f in sorted(glob.glob(f"{sys.argv[1]}/*.pdf"))]
    pd.DataFrame(rows).to_csv(sys.argv[2], index=False)
    df = pd.DataFrame(rows)
    print(len(df), "forms;", df[["noncompliant_income_pct", "noncompliant_assets", "noncompliant_debts"]].notna().mean().round(3).to_dict())
