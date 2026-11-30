import json,sys
d=json.load(open(sys.argv[1])); cur_file=sys.argv[2]
EX=json.load(open(sys.argv[3])) if len(sys.argv)>3 else []
def g(k,kind): return [r['ticker'] for r in d[k] if r['index']=='XK100' and r['kind']==kind]
eff={'participation_changes_20220425':'2022-05-01','participation_changes_20220927':'2022-10-01','participation_changes_20230426':'2023-05-01','participation_changes_20230927':'2023-10-01','participation_changes_20240626':'2024-07-01','participation_changes_20241127':'2024-12-01','participation_changes_20250425':'2025-05-01','participation_changes_20250926':'2025-10-01','participation_changes_20260427':'2026-05-01','participation_changes_20260929':'2026-10-01'}
ev=[(eff[k],'P',k) for k in eff]+[(e['date'],'X',e) for e in EX]
ev.sort(key=lambda x:(x[0],x[1]=='P'))
# start: back-calc from May2022 full list, then undo Jan2022 extraordinary events
k0='participation_changes_20220425'
S=(set(g(k0,'member'))-set(g(k0,'add')))|set(g(k0,'remove'))
for e in EX:
    if e['date']<'2022-05-01': S=(S-set(e['in']))|set(e['out'])
opening=set(S); print('opening size',len(opening))
for date,t,x in ev:
    if t=='X':
        bad=[o for o in x['out'] if o not in S]+[i for i in x['in'] if i in S]
        S=(S-set(x['out']))|set(x['in']); print(date,'EXTRA out',x['out'],'in',x['in'],'size',len(S),'WARN' if bad else '',bad)
    else:
        a=set(g(x,'add')); r=set(g(x,'remove')); full=set(g(x,'member'))
        if date=='2022-05-01':
            S=full; continue
        print(date,'PERIODIC +',len(a),'-',len(r),' removes not held:',sorted(r-S),' adds already held:',sorted(a&S))
        S=(S-r)|a
        if full: print('   vs official full: missing',sorted(full-S),'extra',sorted(S-full)); S=full
        print('   size',len(S))
cur=set(l.split(';')[0].split('.')[0] for l in open(cur_file,encoding='utf-8',errors='replace') if ';XK100;' in l)
print('\nAnchor 30.11.2026 vs chain: missing',sorted(cur-S),' extra',sorted(S-cur))
json.dump(sorted(opening),open(sys.argv[4] if len(sys.argv)>4 else '/dev/null','w'))
