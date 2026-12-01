import pdfplumber,re,glob,json,sys,collections
TICK=re.compile(r'^[A-Z][A-Z0-9]{2,5}$'); NUM=re.compile(r'^\d{1,3}$')
cnt=collections.defaultdict(collections.Counter)
for f in glob.glob(sys.argv[1]+'/*.pdf'):
    with pdfplumber.open(f) as pdf:
        for page in pdf.pages:
            ws=sorted(page.extract_words(),key=lambda w:(round(w['top']),w['x0']))
            rows=[]
            for w in ws:
                if rows and abs(rows[-1][0]['top']-w['top'])<3: rows[-1].append(w)
                else: rows.append([w])
            for ln in rows:
                ln.sort(key=lambda w:w['x0'])
                for i in range(len(ln)-1):
                    if NUM.match(ln[i]['text']) and TICK.match(ln[i+1]['text']):
                        nm=[];x=ln[i+1]['x1']
                        for w in ln[i+2:]:
                            if NUM.match(w['text']) or w['x0']-x>25: break
                            nm.append(w['text']); x=w['x1']
                        if nm: cnt[ln[i+1]['text']][' '.join(nm)]+=1
json.dump({t:c.most_common(1)[0][0] for t,c in cnt.items()},open(sys.argv[2],'w'),ensure_ascii=False,indent=0)
print(len(cnt))
