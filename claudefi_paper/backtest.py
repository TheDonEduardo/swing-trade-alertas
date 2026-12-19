"""Backtest de las reglas del agente perps sobre velas de Hyperliquid (candles.json de backtest_fetch.py)."""
import json, sys
C=json.load(open('candles.json'))
def ema_series(xs,p):
    k=2/(p+1); out=[]; e=None
    for i,x in enumerate(xs):
        if i<p-1: out.append(None); continue
        if e is None: e=sum(xs[i-p+1:i+1])/p
        else: e=(x-e)*k+e
        out.append(e)
    return out
def rsi_series(xs,p=14):
    out=[None]*len(xs); g=l=0
    for i in range(1,len(xs)):
        d=xs[i]-xs[i-1]
        if i<=p:
            g+=max(d,0); l+=max(-d,0)
            if i==p: g/=p; l/=p; out[i]=100-100/(1+g/l) if l else 100
        else:
            g=(g*(p-1)+max(d,0))/p; l=(l*(p-1)+max(-d,0))/p
            out[i]=100-100/(1+g/l) if l else 100
    return out
# BTC regime from 4h
b4=C['BTC_4h']; bc=[x[1] for x in b4]; e20=ema_series(bc,20); e50=ema_series(bc,50)
reg={}
for i,x in enumerate(b4):
    if e50[i] is None: continue
    close_time=x[0]+4*3600e3
    r='neutral'
    if bc[i]<e20[i]<e50[i]: r='bear'
    elif bc[i]>e20[i]>e50[i]: r='bull'
    reg[close_time]=r
regt=sorted(reg)
import bisect
def regime_at(t):
    j=bisect.bisect_right(regt,t)-1
    return reg[regt[j]] if j>=0 else None
FEE=0.00065  # por lado sobre nocional (taker 0.045% + slippage 0.02%)
def run(sym,lev=3,sl=25,tp=50,use_regime=True,entry='pullback',flip_exit=True,neutral_ok=False,cycle=2,start_ts=None):
    c=C[f'{sym}_1h']; ts=[x[0] for x in c]; cl=[x[1] for x in c]; hi=[x[2] for x in c]; lo=[x[3] for x in c]
    E20=ema_series(cl,20); E50=ema_series(cl,50); R=rsi_series(cl)
    trades=[]; pos=None
    for i in range(60,len(c)):
        if start_ts and ts[i]<start_ts: continue
        if pos:
            side,entry_p,oi=pos
            slp=entry_p*(1-side*sl/100/lev); tpp=entry_p*(1+side*tp/100/lev)
            hit=None
            if sl and ((side==1 and lo[i]<=slp) or (side==-1 and hi[i]>=slp)): hit=slp
            elif tp and ((side==1 and hi[i]>=tpp) or (side==-1 and lo[i]<=tpp)): hit=tpp
            if hit is None and flip_exit and i%cycle==0:
                tr='up' if cl[i]>E20[i]>E50[i] else 'down' if cl[i]<E20[i]<E50[i] else 'range'
                if (side==1 and tr=='down') or (side==-1 and tr=='up'): hit=cl[i]
            if hit is not None:
                ret=lev*(side*(hit-entry_p)/entry_p - 2*FEE)*100
                trades.append((ts[i],ret,side)); pos=None
            continue
        if i%cycle: continue
        tr='up' if cl[i]>E20[i]>E50[i] else 'down' if cl[i]<E20[i]<E50[i] else 'range'
        rg=regime_at(ts[i]+3600e3) if use_regime else None
        r=R[i]
        long_ok = tr=='up' and (not use_regime or rg=='bull' or (neutral_ok and rg=='neutral'))
        short_ok= tr=='down' and (not use_regime or rg=='bear' or (neutral_ok and rg=='neutral'))
        if entry=='pullback':
            long_ok = long_ok and 35<=r<=55; short_ok = short_ok and 45<=r<=65
        elif entry=='any':
            long_ok = long_ok and r<75; short_ok = short_ok and r>25
        if long_ok: pos=(1,cl[i],i)
        elif short_ok: pos=(-1,cl[i],i)
    return trades
SYMS=['BTC','ETH','SOL','HYPE','XRP','DOGE','AAVE','ENA','SUI','LINK','AVAX','BNB']
def summary(name,**kw):
    allt=[]
    for s in SYMS: allt+= [(t,r,sd,s) for t,r,sd in run(s,**kw)]
    allt.sort()
    n=len(allt); w=[x[1] for x in allt if x[1]>0]; L=[x[1] for x in allt if x[1]<=0]
    pf=sum(w)/-sum(L) if L else 0
    # € con margen de 5 € por operación
    eq=0; peak=0; dd=0
    for x in allt:
        eq+=5*x[1]/100; peak=max(peak,eq); dd=min(dd,eq-peak)
    longs=sum(1 for x in allt if x[2]==1)
    print(f"{name:38s} ops {n:4d} (L{longs}/S{n-longs}) aciertos {len(w)/n*100 if n else 0:4.0f}% PF {pf:4.2f} media {sum(x[1] for x in allt)/max(n,1):+5.1f}%/margen  P&L {eq:+6.2f}€  caída máx {dd:6.2f}€")
summary('A actual (régimen+pullback SL25 TP50)')
summary('B igual con stop -10% (lo que hace el agente)', sl=10)
summary('C sin filtro de régimen', use_regime=False)
summary('D régimen, entrada sin esperar pullback', entry='any')
summary('E régimen neutral permitido', neutral_ok=True)
summary('F sin salida por cambio de tendencia', flip_exit=False)
summary('G sin TP, solo SL25 + cambio tendencia', tp=0)
summary('H régimen+any, sin TP, SL25', entry='any', tp=0)
summary('I régimen+any, sin TP, SL40', entry='any', tp=0, sl=40)
summary('J régimen+any+neutral, sin TP, SL25', entry='any', tp=0, neutral_ok=True)
c=C['BTC_1h']; print('BTC buy&hold periodo:', f"{(c[-1][1]/c[60][1]-1)*100:+.1f}%", 'desde', __import__('datetime').datetime.fromtimestamp(c[60][0]/1000, __import__('datetime').timezone.utc).date())
print('\n--- Mitad 1 vs mitad 2 (comprobar que no es casualidad) ---')
mid=C['BTC_1h'][len(C['BTC_1h'])//2][0]
import builtins
for name,kw in [('A actual',{}),('C sin régimen',dict(use_regime=False)),('D any',dict(entry='any')),('H any sin TP',dict(entry='any',tp=0)),('E neutral ok',dict(neutral_ok=True))]:
    for half in (1,2):
        allt=[]
        for s in SYMS:
            for t,r,sd in run(s,**kw):
                if (half==1 and t<mid) or (half==2 and t>=mid): allt.append(r)
        w=[x for x in allt if x>0]; L=[x for x in allt if x<=0]
        print(f"{name:14s} mitad {half}: ops {len(allt):4d} aciertos {len(w)/max(len(allt),1)*100:3.0f}% PF {sum(w)/-sum(L) if L else 0:4.2f} P&L {sum(allt)*5/100:+6.2f}€")
for half,(a,b) in ((1,(60,len(C['BTC_1h'])//2)),(2,(len(C['BTC_1h'])//2,len(C['BTC_1h'])-1))):
    c=C['BTC_1h']; print(f'BTC mitad {half}: {(c[b][1]/c[a][1]-1)*100:+.1f}%')
