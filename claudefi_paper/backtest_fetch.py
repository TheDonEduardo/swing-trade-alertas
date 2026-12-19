"""Descarga ~5000 velas de 1h y 4h de Hyperliquid por símbolo a candles.json."""
import json, time, requests, sys
URL='https://api.hyperliquid.xyz/info'
syms=sys.argv[1].split(',')
end=int(time.time()*1000)
out={}
for s in syms:
    for iv,ms in (('1h',3600e3),('4h',14400e3)):
        rows=[]; start=end-int(5000*ms)
        t=start
        while t<end:
            r=requests.post(URL,json={'type':'candleSnapshot','req':{'coin':s,'interval':iv,'startTime':t,'endTime':end}},timeout=30)
            d=r.json()
            if not isinstance(d,list) or not d: break
            rows+= [(c['t'],float(c['c']),float(c['h']),float(c['l'])) for c in d]
            nt=d[-1]['t']+1
            if nt<=t: break
            t=nt; time.sleep(0.3)
        dd={}
        for x in rows: dd[x[0]]=x
        out[f'{s}_{iv}']=sorted(dd.values())
        print(s,iv,len(out[f'{s}_{iv}']),flush=True)
json.dump(out,open('candles.json','w'))
