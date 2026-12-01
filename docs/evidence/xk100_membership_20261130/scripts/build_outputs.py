import json,csv,re,glob,os,hashlib,sys
S=sys.argv[1]; OUT=sys.argv[2]
d=json.load(open(f'{S}/work/changes.json')); EX=json.load(open(f'{S}/work/extraordinary.json'))
P={ # key: (announced, effective, url)
'participation_changes_20220425':('2022-04-25','2022-05-01','https://www.borsaistanbul.com/files/katilimendeksi_DuyuruEki_tr.pdf'),
'participation_changes_20220927':('2022-09-27','2022-10-01','https://www.borsaistanbul.com/files/bist-katilim-endeksleri-donemsel-degisiklikler.pdf'),
'participation_changes_20230426':('2023-04-26','2023-05-01','https://www.borsaistanbul.com/files/bist-katilimendeksleri-01052023-30092023-donemi-degisiklikleri.pdf'),
'participation_changes_20230927':('2023-09-27','2023-10-01','https://www.kap.org.tr/tr/Bildirim/1197692'),
'participation_changes_20240626':('2024-06-26','2024-07-01','https://www.kap.org.tr/tr/Bildirim/1302173'),
'participation_changes_20241127':('2024-11-27','2024-12-01','https://www.kap.org.tr/tr/Bildirim/1360880'),
'participation_changes_20250425':('2025-04-25','2025-05-01','https://www.kap.org.tr/tr/Bildirim/1429792'),
'participation_changes_20250926':('2025-09-26','2025-10-01','https://www.kap.org.tr/tr/Bildirim/1493516'),
'participation_changes_20260427':('2026-04-27','2026-05-01','https://www.borsaistanbul.com/files/bist-katilim-endeksleri-donemsel-degisiklikleri-01052026%E2%80%9330092026.pdf'),
'participation_changes_20260929':('2026-09-29','2026-10-01','https://www.borsaistanbul.com/files/2026-2-katilim-endeksleri-donemsel-degisiklikler.pdf')}
sha={k:hashlib.sha256(open(f'{S}/raw/periodic/{k}.pdf','rb').read()).hexdigest() for k in P}
# names from layout text
names={k:v for k,v in json.load(open(f'{S}/work/names.json')).items()}
names.update({'OZBAL':'OZBAL CELIK BORU'})
for f in glob.glob(f'{S}/raw/periodic/*.txt'):
    for ln in open(f,encoding='utf-8'):
        for m in re.finditer(r'(?:^|\s)\d{1,3}\s+([A-Z][A-Z0-9]{2,5})\s+([A-ZÇĞİÖŞÜ0-9][^\d]*?)(?=\s{2,}\d{1,3}\s|\s{2,}$|$)',ln.rstrip()):
            n=re.sub(r'\s+',' ',m.group(2)).strip()
            if len(n)>2 and not re.search(r'\d',n): names.setdefault(m.group(1),n)
for l in open(f'{S}/raw/current_all.csv',encoding='utf-8',errors='replace'):
    p=l.split(';')
    if len(p)>2 and '.E' in p[0]: names.setdefault(p[0].split('.')[0],p[1])
def g(k,kind): return [r['ticker'] for r in d[k] if r['index']=='XK100' and r['kind']==kind]
# ledger
led=[]
for k,(ann,eff,url) in P.items():
    for kind,act in (('add','ADD'),('remove','REMOVE'),('reserve','RESERVE')):
        for t in g(k,kind): led.append([eff,ann,'periodic',act,t,names.get(t,''),k,url,sha[k]])
for e in EX:
    for t in e['out']: led.append([e['date'],'','extraordinary_'+e['type'],'REMOVE' if e['type']=='replacement' else 'TICKER_OLD',t,names.get(t,''),'',e['source'],''])
    for t in e['in']: led.append([e['date'],'','extraordinary_'+e['type'],'ADD' if e['type']=='replacement' else 'TICKER_NEW',t,names.get(t,''),'',e['source'],''])
led.sort()
with open(f'{OUT}/xk100_change_ledger.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f); w.writerow(['effective_date','announced_date','event_type','action','ticker','name','source_id','source','sha256']); w.writerows(led)
# membership intervals by replaying
k0='participation_changes_20220425'
S0=(set(g(k0,'member'))-set(g(k0,'add')))|set(g(k0,'remove'))
for e in EX:
    if e['date']<'2022-05-01': S0=(S0-set(e['in']))|set(e['out'])
opening=sorted(S0)
ev=[(P[k][1],'P',k) for k in P]+[(e['date'],'X',e) for e in EX]; ev.sort(key=lambda x:(x[0],x[1]=='P'))
cur=set(S0); start={t:'2021-11-12' for t in cur}; src_in={t:'reconstructed_opening' for t in cur}; iv=[]
for date,t,x in ev:
    if t=='X': out,inn,src=set(x['out']),set(x['in']),x['source']
    else: out,inn,src=set(g(x,'remove')),set(g(x,'add')),x
    for o in out:
        iv.append([o,names.get(o,''),start.pop(o),date,src_in.pop(o),src if t=='P' else x['type']+': '+src]); cur.discard(o)
    for i in inn: start[i]=date; src_in[i]=(src if t=='P' else x['type']+': '+src); cur.add(i)
    if t=='P' and g(x,'member'): assert cur==set(g(x,'member')),date
for tk in sorted(cur): iv.append([tk,names.get(tk,''),start[tk],'',src_in[tk],'still member on 2026-11-30'])
iv.sort(key=lambda r:(r[0],r[2]))
with open(f'{OUT}/xk100_membership_intervals.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f); w.writerow(['ticker','name','member_from (inclusive)','member_until (exclusive; blank=still member)','entry_source','exit_source']); w.writerows(iv)
with open(f'{OUT}/xk100_opening_list_reconstructed.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f); w.writerow(['no','ticker','name','status']); 
    for i,t in enumerate(opening,1): w.writerow([i,t,names.get(t,''),'reconstructed (not an official published list)'])
# checks
def members_on(day): return sorted(r[0] for r in iv if r[2]<=day and (r[3]=='' or day<r[3]))
for day in ['2021-11-12','2022-05-01','2022-10-01','2023-05-01','2025-12-31','2026-11-30']: print(day,len(members_on(day)))
print('intervals',len(iv),'unique tickers',len({r[0] for r in iv}),'ledger rows',len(led),'names missing',[t for t in {r[0] for r in iv} if not names.get(t)])
