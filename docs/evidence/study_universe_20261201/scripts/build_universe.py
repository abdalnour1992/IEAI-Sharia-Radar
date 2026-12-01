import csv,sys,json,datetime as dt,collections
xk,xu,cur_all,out=sys.argv[1:5]
START,END=dt.date(2021,10,1),dt.date(2026,12,31)
WARM,HORIZON=dt.timedelta(days=380),dt.timedelta(days=31)  # ~252 sessions warm-up (longest IEACS window), ~20 sessions forward label
# rename chains: old -> (new, date)
REN={'PEHOL':('TEHOL','2025-08-01'),'EFORC':('EFOR','2025-11-03'),'KOZAA':('TRMET','2025-11-24'),'KOZAL':('TRALT','2025-11-24'),'IPEKE':('TRENJ','2025-11-24'),
     # found in the official daily bulletins (price-source pilot, 01.12.2026); all after the security left its index
     'TIRE':('MNDTR','2022-11-01'),'ITTFH':('LRSHO','2023-11-01'),'KERVT':('BESLR','2025-06-02')}
new2old={v[0]:k for k,v in REN.items()}
def sec_id(t): return new2old.get(t,t)  # identify security by its ticker at study start
D=lambda s:dt.date.fromisoformat(s)
iv=collections.defaultdict(list)  # sec -> list of (index, from, until)
names={}
for path,idx in ((xk,'XK100'),(xu,'XU100')):
    for r in csv.DictReader(open(path,encoding='utf-8-sig')):
        f=D(r['member_from (inclusive)']); u=D(r['member_until (exclusive; blank=still member)']) if r['member_until (exclusive; blank=still member)'] else None
        s=sec_id(r['ticker']); names.setdefault(s,r['name'])
        iv[s].append((idx,f,u,r['ticker']))
traded=set(l.split(';')[0].split('.')[0] for l in open(cur_all,encoding='utf-8',errors='replace') if ';XUTUM;' in l)
rows=[]; segs=[]
for s,lst in iv.items():
    days={'XK100':0,'XU100':0}; first=None; last=None; tickers=set()
    for idx,f,u,t in lst:
        a=max(f,START); b=min((u-dt.timedelta(days=1)) if u else END,END)
        if a>b: continue
        days[idx]+=(b-a).days+1; tickers.add(t)
        first=a if first is None or a<first else first; last=b if last is None or b>last else last
        segs.append([s,idx,t,a.isoformat(),b.isoformat()])
    if first is None: continue
    # overlap days: calendar days in both
    def mem(idx,day): return any(i==idx and f<=day and (u is None or day<u) for i,f,u,_ in lst)
    both=sum(1 for k in range((last-first).days+1) if mem('XK100',first+dt.timedelta(k)) and mem('XU100',first+dt.timedelta(k)))
    grp='both_indices_at_some_time' if both else ('XK100_only' if days['XU100']==0 else ('XU100_only' if days['XK100']==0 else 'both_indices_never_simultaneously'))
    cur_t=REN[s][0] if s in REN else s
    rows.append([s,cur_t if cur_t!=s else '',REN[s][1] if s in REN else '',names[s],days['XK100'],days['XU100'],both,grp,first.isoformat(),last.isoformat(),
                 max(first-WARM,dt.date(2020,9,1)).isoformat(),min(last+HORIZON,dt.date(2027,2,15)).isoformat(),'yes' if cur_t in traded else 'NO — not in BIST Tüm (delisted, suspended or Watchlist Market): verify'])
rows.sort(key=lambda r:r[0])
H=['security_id (ticker at study start)','current_ticker (if renamed)','rename_effective','name','days_in_XK100','days_in_XU100','days_in_both','overlap_group','first_member_day_in_study','last_member_day_in_study','price_needed_from','price_needed_to','trading_today (XUTUM 30.11.2026)']
with open(f'{out}/study_universe.csv','w',newline='',encoding='utf-8-sig') as f: w=csv.writer(f); w.writerow(H); w.writerows(rows)
with open(f'{out}/study_membership_segments.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f); w.writerow(['security_id','index','ticker_in_segment','from (inclusive)','to (inclusive)']); w.writerows(sorted(segs))
c=collections.Counter(r[7] for r in rows)
print('securities',len(rows),dict(c)); print('not trading today',[r[0] for r in rows if r[12].startswith('NO')])
print('renamed',[(r[0],r[1]) for r in rows if r[1]])
