import pdfplumber, re, sys, json, glob, os
TICK=re.compile(r'^[A-Z][A-Z0-9]{2,5}$')
NUM=re.compile(r'^\d{1,3}$')
SEC=re.compile(r'BIST (KATILIM|PARTICIPATION) (TÜM|ALL SHARES|100|50|30|SÜRDÜRÜLEBİLİRLİK|SUSTAINABILITY|TEMETTÜ|DIVIDEND)|BIST SÜRDÜRÜLEBİLİRLİK KATILIM|DÖNEMİ BIST KATILIM (TÜM|100|50|30) ENDEKSİNDE|STOCKS IN BIST PARTICIPATION')
def lines(words):
    rows=[]
    for w in sorted(words,key=lambda w:(round(w['top']),w['x0'])):
        if rows and abs(rows[-1][0]['top']-w['top'])<3: rows[-1].append(w)
        else: rows.append([w])
    return [sorted(r,key=lambda w:w['x0']) for r in rows]
def parse(path):
    out=[]; sec=None
    with pdfplumber.open(path) as pdf:
        for pno,page in enumerate(pdf.pages,1):
            ls=lines(page.extract_words(keep_blank_chars=False,use_text_flow=False))
            cols=None
            for ln in ls:
                text=' '.join(w['text'] for w in ln)
                m=SEC.search(text)
                if m:
                    t=text
                    full='ENDEKSİNDE YER ALACAK' in t or 'STOCKS IN' in t
                    idx='XK100' if re.search(r'\b100\b',t) else ('XKTUM' if re.search('TÜM|ALL SHARES',t) else ('XK050' if re.search(r'\b50\b',t) else ('XK030' if re.search(r'\b30\b',t) else 'OTHER')))
                    sec={'index':idx,'full':full}; cols=None; continue
                if sec is None: continue
                # column headers
                hdr=[]
                for i,w in enumerate(ln):
                    u=w['text'].upper()
                    if u in('ALINACAK','INCLUDED') : hdr.append(('add',w))
                    elif u in('ÇIKARILACAK','EXCLUDED'): hdr.append(('remove',w))
                    elif u in('YEDEK','SUBSTITUTE','RESERVE'): hdr.append(('reserve',w))
                if hdr and not sec['full']:
                    c=[]
                    for kind,w in hdr:
                        x=w['x0']
                        if w['text'].upper() in('INCLUDED','EXCLUDED'):
                            prev=[v for v in ln if v['text'].upper()=='STOCKS' and v['x0']<x]
                            if prev: x=max(prev,key=lambda v:v['x0'])['x0']
                        if w['text'].upper()=='SUBSTITUTE': pass
                        c.append((x,kind))
                    cols=sorted(c); continue
                for i,w in enumerate(ln[:-1]):
                    if NUM.match(w['text']) and TICK.match(ln[i+1]['text']) and ln[i+1]['x0']-w['x1']<60:
                        if sec['full']: kind='member'
                        elif cols:
                            cand=[k for x,k in cols if x<=w['x0']+25]
                            kind=cand[-1] if cand else cols[0][1]
                        else: kind='?'
                        out.append({'index':sec['index'],'kind':kind,'no':int(w['text']),'ticker':ln[i+1]['text'],'page':pno})
    return out
res={}
for f in sorted(glob.glob(sys.argv[1]+'/*.pdf')):
    res[os.path.basename(f)[:-4]]=parse(f)
json.dump(res,open(sys.argv[2],'w'),indent=0)
for k,v in res.items():
    from collections import Counter
    c=Counter((r['index'],r['kind']) for r in v if r['index']=='XK100')
    print(k,dict(c))
