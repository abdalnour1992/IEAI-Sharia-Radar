import json,csv,sys,hashlib,re
S,OUT=sys.argv[1],sys.argv[2]
d=json.load(open(f'{S}/work/xu100_changes.json')); EX=json.load(open(f'{S}/work/xu_extra.json'))
opening=json.load(open(f'{S}/work/xu_opening.json'))  # in force before 2021-10-01
EFF={'14213':'2021-10-01','12771':'2022-01-01','14347':'2022-04-01','14401':'2022-07-01','12960':'2022-10-01','14476':'2023-01-01','14516':'2023-04-01','14545':'2023-07-01','13125':'2023-10-01','14627':'2024-01-01','13200':'2024-04-01','14682':'2024-07-01','14707':'2024-10-01','13287':'2025-01-01','14784':'2025-04-01','15121':'2025-07-01','15220':'2025-10-01','15293':'2026-01-01','15392':'2026-04-01','15483':'2026-07-01','15598':'2026-10-01'}
M={'Ocak':1,'Şubat':2,'Mart':3,'Nisan':4,'Mayıs':5,'Haziran':6,'Temmuz':7,'Ağustos':8,'Eylül':9,'Ekim':10,'Kasım':11,'Aralık':12}
ann={};url={}
for r in csv.DictReader(open(f'{S}/raw/duyurular/all.csv',encoding='utf-8')):
    if r['id'] in EFF:
        dd,mo,y=r['date'].split(); ann[r['id']]=f"{y}-{M[mo]:02d}-{int(dd):02d}"; url[r['id']]=r['url']
sha={k:hashlib.sha256(open(f'{S}/raw/xu100/n_{k}.html','rb').read()).hexdigest() for k in EFF}
names={}
for k in sorted(d,key=int):
    for r in d[k]: names.setdefault(r['ticker'],r['name'])
for l in open(f'{S}/raw/current_all.csv',encoding='utf-8',errors='replace'):
    p=l.split(';')
    if len(p)>2 and '.E' in p[0]: names.setdefault(p[0].split('.')[0],p[1])
def g(k,kind): return sorted(r['ticker'] for r in d[k] if r['index']=='XU100' and r['kind']==kind)
led=[]
for k,eff in EFF.items():
    for kind,act in (('add','ADD'),('remove','REMOVE'),('reserve','RESERVE')):
        for t in g(k,kind): led.append([eff,ann[k],'periodic',act,t,names.get(t,''),'BIST duyuru '+k,url[k],'page-html sha256 '+sha[k]])
for e in EX:
    for t in e['out']: led.append([e['date'],'','extraordinary_'+e['type'],'REMOVE' if e['type']=='replacement' else 'TICKER_OLD',t,names.get(t,''),'',e['source'],''])
    for t in e['in']: led.append([e['date'],'','extraordinary_'+e['type'],'ADD' if e['type']=='replacement' else 'TICKER_NEW',t,names.get(t,''),'',e['source'],''])
led.sort()
opening=sorted((set(opening)-set(g('14213','remove')))|set(g('14213','add')))  # in force from 2021-10-01
assert len(opening)==100
with open(f'{OUT}/xu100_change_ledger.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f); w.writerow(['effective_date','announced_date','event_type','action','ticker','name','source_id','source','integrity']); w.writerows(led)
# forward replay from composition in force on 2021-10-01 (after Q4-2021 changes)
cur=set(opening); start={t:'2021-10-01' for t in cur}; src={t:'reconstructed (in force 2021-10-01)' for t in cur}; iv=[]
ev=[(EFF[k],'P',k) for k in EFF if k!='14213']+[(e['date'],'X',e) for e in EX]; ev.sort(key=lambda x:(x[0],x[1]=='P'))
for date,t,x in ev:
    if t=='X': out,inn,s=set(x['out']),set(x['in']),x['type']+': '+x['source']
    else: out,inn,s=set(g(x,'remove')),set(g(x,'add')),'BIST duyuru '+x
    assert out<=cur and not (inn&cur),(date,out-cur,inn&cur)
    for o in out: iv.append([o,names.get(o,''),start.pop(o),date,src.pop(o),s]); cur.discard(o)
    for i in inn: cur.add(i); start[i]=date; src[i]=s
    assert len(cur)==100,date
anchor=set(l.split(';')[0].split('.')[0] for l in open(f'{S}/raw/current_all.csv',encoding='utf-8',errors='replace') if ';XU100;' in l)
assert cur==anchor
for t in sorted(cur): iv.append([t,names.get(t,''),start[t],'',src[t],'still member on 2026-11-30'])
iv.sort(key=lambda r:(r[0],r[2]))
with open(f'{OUT}/xu100_membership_intervals.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f); w.writerow(['ticker','name','member_from (inclusive)','member_until (exclusive; blank=still member)','entry_source','exit_source']); w.writerows(iv)
with open(f'{OUT}/xu100_composition_20211001_reconstructed.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f); w.writerow(['no','ticker','name','status'])
    for i,t in enumerate(sorted(opening),1): w.writerow([i,t,names.get(t,''),'reconstructed (not an official published list)'])
print('intervals',len(iv),'tickers',len({r[0] for r in iv}),'ledger',len(led),'no-name',[t for t in {r[0] for r in iv} if not names.get(t)])
