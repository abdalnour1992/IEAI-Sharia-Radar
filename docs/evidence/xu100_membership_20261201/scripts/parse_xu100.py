import re,html,json,sys,glob,os
from bs4 import BeautifulSoup
TICK=re.compile(r'^[A-Z][A-Z0-9]{2,5}$')
def body(path):
    t=open(path,encoding='utf-8').read()
    i=t.find('<h1'); t=t[i:]
    for _ in range(3): t=html.unescape(t)  # unescape (possibly double-escaped) table html
    return BeautifulSoup(t,'lxml')
def parse(path):
    soup=body(path); out=[]; sec=None
    for el in soup.find_all(['tr','strong','b','p']):
        if el.name in ('strong','b','p'):
            tx=re.sub(r'\s+',' ',el.get_text(' ',strip=True)).upper()
            m=re.fullmatch(r'BIST (100|50|30|500|SÜRDÜRÜLEBİLİRLİK 25|SÜRDÜRÜLEBİLİRLİK|LİKİT BANKA|BANKA DIŞI LİKİT 10) ENDEKSİ',tx)
            if m: sec=m.group(1)
            continue
        tr=el
        cells=[re.sub(r'\s+',' ',td.get_text(' ',strip=True)) for td in tr.find_all(['td','th'])]
        joined=' '.join(cells).upper()
        ne=[c for c in cells if c]
        if len(ne)==1:
            m=re.fullmatch(r'BIST (100|50|30|500|SÜRDÜRÜLEBİLİRLİK 25|SÜRDÜRÜLEBİLİRLİK|LİKİT BANKA|BANKA DIŞI LİKİT 10) ENDEKSİ',ne[0].upper())
            if m: sec=m.group(1); continue
        if 'ALINACAK' in joined or 'ÇIKARILACAK' in joined: 
            continue
        if sec is None: continue
        # groups of (no,ticker,name)
        for gi,kind in enumerate(['add','remove','reserve']):
            g=cells[gi*3:gi*3+3]
            if len(g)>=2 and re.fullmatch(r'\d{1,3}',g[0] or '') and TICK.match(g[1] or ''):
                out.append({'index':'XU'+sec if sec.isdigit() else sec,'kind':kind,'no':int(g[0]),'ticker':g[1],'name':g[2] if len(g)>2 else ''})
    return out
res={}
for f in sorted(glob.glob(sys.argv[1]+'/n_*.html')):
    res[os.path.basename(f)[2:-5]]=parse(f)
json.dump(res,open(sys.argv[2],'w'),ensure_ascii=False,indent=0)
from collections import Counter
for k,v in res.items():
    c=Counter(r['kind'] for r in v if r['index']=='XU100')
    print(k,dict(c))
