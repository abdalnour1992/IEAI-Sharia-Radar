import json,sys,re
d=json.load(open(sys.argv[1])); EX=json.load(open(sys.argv[3])) if len(sys.argv)>3 else []
EFF={'14213':'2021-10-01','12771':'2022-01-01','14347':'2022-04-01','14401':'2022-07-01','12960':'2022-10-01','14476':'2023-01-01','14516':'2023-04-01','14545':'2023-07-01','13125':'2023-10-01','14627':'2024-01-01','13200':'2024-04-01','14682':'2024-07-01','14707':'2024-10-01','13287':'2025-01-01','14784':'2025-04-01','15121':'2025-07-01','15220':'2025-10-01','15293':'2026-01-01','15392':'2026-04-01','15483':'2026-07-01','15598':'2026-10-01'}
def g(k,kind): return set(r['ticker'] for r in d[k] if r['index']=='XU100' and r['kind']==kind)
cur=set(l.split(';')[0].split('.')[0] for l in open(sys.argv[2],encoding='utf-8',errors='replace') if ';XU100;' in l)
print('anchor size',len(cur))
ev=[(EFF[k],'P',k) for k in EFF]+[(e['date'],'X',e) for e in EX]
ev.sort(key=lambda x:(x[0],x[1]=='P'),reverse=True)
S=set(cur); issues=0
for date,t,x in ev:
    if t=='X':
        bad=[i for i in x['in'] if i not in S]+[o for o in x['out'] if o in S]
        S=(S-set(x['in']))|set(x['out']); print(date,'X undo',x['out'],'->',x['in'],'BAD' if bad else '',bad)
    else:
        a,r=g(x,'add'),g(x,'remove')
        na=sorted(a-S); rr=sorted(r&S)
        if na or rr: issues+=1; print(date,x,'adds not held after:',na,' removes still held after:',rr)
        S=(S-a)|r
print('composition on 2021-10-01 size',len(S),'issues',issues)
json.dump(sorted(S),open(sys.argv[4],'w'))
