# main.py - V152 - SOBRE V151
# Bybit tercera columna DEMO: espejea la compra, NO decide la entrada
# Senal igual: 3 verdes OKX+BIN, GORDITA o ENJAMBRE, TRAILING 0.05 desde +0.33%
import ccxt,time,requests,concurrent.futures,gc
from collections import deque
META=0.33;TRAILING=0.05;COMISION=0.20;STOP=-1.5;MAXP=5;CAP=1000.0
NIV=100;BLOQ=10;PRED_MIN=1.0;LATIDO_CADA_SEG=180
MEMES=['PEPE/USDT','BONK/USDT','FLOKI/USDT','SHIB/USDT','WIF/USDT','DOGE/USDT']
SEMI=['JUP/USDT','OP/USDT','APT/USDT','RENDER/USDT','NEAR/USDT','STX/USDT','SOL/USDT','ATOM/USDT','FIL/USDT','ARB/USDT','ALGO/USDT','TIA/USDT','DOT/USDT','FET/USDT','BTC/USDT']
ex=ccxt.okx({'enableRateLimit':True,'timeout':10000})
try:ex.load_markets()
except Exception as e:print(f"[WARN] load_markets: {e}",flush=True)
MONEDAS=[s for s in MEMES+SEMI if s in ex.markets]
LADOS=['OKX','BINANCE','BYBIT']
bal={l:CAP for l in LADOS};pos={l:{} for l in LADOS}
ventas={l:[0,0.0] for l in LADOS};acum={l:[0.0,0.0] for l in LADOS}
hist={s:deque(maxlen=1000) for s in MONEDAS};ultimo={s:0.0 for s in MONEDAS};ticks={s:0 for s in MONEDAS}
post_venta={};cache_radio={};ultima_radio={};cache_conf={};ultima_conf={}
ult_libros=0.0;ult_bin=0.0;tick_bin={};ult_byb=0.0;tick_byb={};ult_latido=0.0;diag='sin ronda todavia';seq=0
H={"User-Agent":"Mozilla/5.0","Accept":"application/json"}
def pct(a,b):return (a-b)/b*100 if b else 0.0
def log(m):
    global seq
    if not any(x in m for x in ("COMPRÉ","VENDÍ","LATIDO")):return
    seq+=1;print(f"[#{seq:04d}] {m}",flush=True)
def pedir(url,params,bases):
    for base in bases:
        try:
            r=requests.get(base+url,params=params,timeout=4,headers=H);t=(r.text or '').strip()
            if not t.startswith(('{','[')):continue
            d=r.json()
            if isinstance(d,dict) and (d.get('error') or ('retCode' in d and str(d['retCode'])!='0')):continue
            return d
        except Exception:continue
    return None
def libro_okx(sym):
    d=pedir("/api/v5/market/books",{"instId":sym.replace('/','-'),"sz":str(NIV)},["https://www.okx.com"])
    if not isinstance(d,dict) or not d.get('data'):return sym,None
    b=d['data'][0].get('bids',[])[:NIV];a=d['data'][0].get('asks',[])[:NIV]
    return sym,{'c':sum(float(x[0])*float(x[1]) for x in b),'v':sum(float(x[0])*float(x[1]) for x in a),'asks':a,'bids':b}
def libro_bin(sym):
    d=pedir("/api/v3/depth",{"symbol":sym.replace('/',''),"limit":NIV},["https://data-api.binance.vision"])
    if not isinstance(d,dict) or not d.get('bids') or not d.get('asks'):return sym,None
    b=d['bids'][:NIV];a=d['asks'][:NIV]
    return sym,{'c':sum(float(x[0])*float(x[1]) for x in b),'v':sum(float(x[0])*float(x[1]) for x in a),'asks':a,'bids':b}
def libro_byb(sym):
    d=pedir("/v5/market/orderbook",{"category":"spot","symbol":sym.replace('/',''),"limit":NIV},["https://api.bybit.com"])
    if not isinstance(d,dict) or not d.get('result'):return sym,None
    b=d['result'].get('b',[])[:NIV];a=d['result'].get('a',[])[:NIV]
    if not b or not a:return sym,None
    return sym,{'c':sum(float(x[0])*float(x[1]) for x in b),'v':sum(float(x[0])*float(x[1]) for x in a),'asks':a,'bids':b}
def libros_todos(fn):
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as p:return dict(p.map(fn,MONEDAS))
def bloques(d):
    if not d:return []
    r=[]
    for i in range(0,NIV,BLOQ):
        c=sum(float(x[0])*float(x[1]) for x in d['bids'][i:i+BLOQ])
        v=sum(float(x[0])*float(x[1]) for x in d['asks'][i:i+BLOQ])
        r.append((c-v)/(c+v)*100 if c+v>0 else 0.0)
    return r
def verdes(b):
    n=0
    for p in b[:3]:
        if p<=0:break
        n+=1
    return n
def prediccion(precio,d):
    if not d or not d['asks'] or precio<=0 or d['c']<=d['v']:return 0.0
    exceso=d['c']-d['v'];ac=0.0;obj=float(d['asks'][-1][0])
    for a in sorted(d['asks'],key=lambda x:float(x[0])):
        if float(a[0])<precio:continue
        ac+=float(a[0])*float(a[1])
        if ac>=exceso:obj=float(a[0]);break
    return pct(obj,precio)
def tramo(a,b):
    c=pct(b,a);return 'SUBE' if c>0.05 else ('BAJA' if c<-0.05 else 'IGUAL')
def radio(sym,precio,ahora):
    c=cache_radio.get(sym)
    if c and ahora-c[0]<30:return c[1]
    d=pedir("/api/v5/market/candles",{"instId":sym.replace('/','-'),"bar":"1m","limit":"11"},["https://www.okx.com","https://aws.okx.com"])
    r='SIN_DATOS'
    if isinstance(d,dict) and len(d.get('data') or [])>=11:
        v=d['data'];r=f"{tramo(float(v[10][4]),float(v[5][4]))}-{tramo(float(v[5][4]),precio)}"
    cache_radio[sym]=(ahora,r);return r
def confirmacion(sym,precio,tickers,ahora,umbral_pct=0.05):
    t=tickers.get(sym) or {};vol=t.get('quoteVolume') or 0
    if not vol:return False,'SIN_VOL'
    corte=post_venta.get(sym,0);c=cache_conf.get(sym)
    if c and ahora-c[0]<3 and c[6]==corte:
        mayor,px,suma_c,suma_v,n_c=c[1],c[2],c[3],c[4],c[5]
    else:
        d=pedir("/api/v5/market/trades",{"instId":sym.replace('/','-'),"limit":50},["https://www.okx.com","https://aws.okx.com"])
        mayor=px=suma_c=suma_v=0.0;n_c=0
        if isinstance(d,dict):
            for tr in d.get('data',[]):
                if int(tr.get('ts',0))<=corte:continue
                p=float(tr.get('px',0));m=p*float(tr.get('sz',0))
                if str(tr.get('side','')).lower()=='buy':
                    suma_c+=m;n_c+=1
                    if m>mayor:mayor,px=m,p
                else:suma_v+=m
        cache_conf[sym]=(ahora,mayor,px,suma_c,suma_v,n_c,corte)
    piso=min(hist[sym]) if hist[sym] else precio
    firme=px>0 and px>=precio and px>=ultimo[sym]
    empuje=ticks[sym]>=1 or precio>piso
    g_pct=mayor/vol*100;e_pct=suma_c/vol*100
    total=suma_c+suma_v;prop_c=suma_c/total*100 if total else 0.0
    es_gordita=g_pct>=umbral_pct
    es_enjambre=n_c>=10 and prop_c>=60 and e_pct>=umbral_pct
    etiqueta=f"G {g_pct:.3f}% E {e_pct:.3f}% ({n_c} compras {prop_c:.0f}%)"
    ultima_conf[sym]=etiqueta
    if firme and empuje and es_gordita:return True,'GORDITA '+etiqueta
    if firme and empuje and es_enjambre:return True,'ENJAMBRE '+etiqueta
    return False,etiqueta
def precios_bin(ahora,forzar=False):
    global ult_bin,tick_bin
    if forzar or ahora-ult_bin>=1:
        sims='["'+'","'.join(s.replace('/','') for s in MONEDAS)+'"]'
        d=pedir("/api/v3/ticker/price",{"symbols":sims},["https://data-api.binance.vision"])
        if isinstance(d,list):
            mapa={x['symbol']:float(x['price']) for x in d}
            tick_bin={s:mapa.get(s.replace('/','')) for s in MONEDAS};ult_bin=ahora
    return tick_bin
def precios_byb(ahora,forzar=False):
    global ult_byb,tick_byb
    if forzar or ahora-ult_byb>=1:
        d=pedir("/v5/market/tickers",{"category":"spot"},["https://api.bybit.com"])
        if isinstance(d,dict) and d.get('result'):
            mapa={x['symbol']:float(x['lastPrice']) for x in d['result'].get('list',[])}
            tick_byb={s:mapa.get(s.replace('/','')) for s in MONEDAS};ult_byb=ahora
    return tick_byb
def cartera(lado,precios):
    return bal[lado]+sum(p['amount']*(precios.get(s) or p['entry']) for s,p in pos[lado].items())
def comprar(lado,sym,precio,precios,conf=''):
    if sym in pos[lado] or len(pos[lado])>=MAXP or not precio:return False
    monto=min(cartera(lado,precios)/MAXP*0.98,bal[lado]*0.98)
    if monto<0.5:return False
    amount=monto/precio
    if lado=='OKX':
        try:amount=float(ex.amount_to_precision(sym,amount))
        except Exception:return False
        monto=amount*precio
    if monto<0.5:return False
    bal[lado]-=monto;pos[lado][sym]={'entry':precio,'amount':amount,'pico':precio,'trailing':False}
    extra=f" - RADIO {ultima_radio.get(sym,'SIN_DATOS')} - CONF {conf}" if lado=='OKX' else ''
    log(f"🚀🧪 COMPRÉ {lado} VIRTUAL {sym} @ {precio} amt {amount} invertido ${monto:.2f} - USDT restante ${bal[lado]:.2f} [{len(pos[lado])}/{MAXP}]{extra} - DEMO, NO REAL")
    return True
def vender(lado,sym,precio,forzar=False):
    p=pos[lado].get(sym)
    if not p or not precio:return False
    bruta=pct(precio,p['entry'])
    if not forzar and bruta<META:return False
    entrada=p['amount']*p['entry'];venta=p['amount']*precio
    com=(entrada+venta)*(COMISION/2/100);neta=bruta-COMISION;neta_usdt=venta-entrada-com
    bal[lado]+=venta-com;ventas[lado][0]+=1;ventas[lado][1]+=neta_usdt
    acum[lado][0 if neta>=0 else 1]+=neta
    log(f"💰🧪 VENDÍ {lado} VIRTUAL {sym} @ {precio} | pico {pct(p['pico'],p['entry']):+.2f}% | bruta {bruta:+.2f}% menos comisiones {COMISION:.2f}% = {neta:+.2f}% neto ({neta_usdt:+.2f} USDT, comision -{com:.2f}) | Total ${bal[lado]:.2f} | VENTA #{ventas[lado][0]} | Acum %+: {acum[lado][0]:+.2f}% | Acum %-: {acum[lado][1]:+.2f}% | Ganancia acumulada {ventas[lado][1]:+.2f} USDT")
    del pos[lado][sym]
    if lado=='OKX':
        post_venta[sym]=int(time.time()*1000);hist[sym].clear();hist[sym].append(precio)
    return True
def evaluar(lado,precios):
    for sym,p in list(pos[lado].items()):
        precio=precios.get(sym)
        if not precio:continue
        p['pico']=max(p['pico'],precio);c=pct(precio,p['entry'])
        if c<=STOP:vender(lado,sym,precio,True)
        elif c>=META:
            p['trailing']=True
            if pct(precio,p['pico'])<=-TRAILING:
                vender(lado,sym,precio,True)
        elif p.get('trailing'):
            p['trailing']=False;p['pico']=precio
print("Bot arrancado V152 - OKX+BINANCE DECIDEN, BYBIT ESPEJEA EN DEMO - TRAILING 0.05 DESDE +0.33% - LATIDO 3MIN - $1000/5 CADA UNO - STOP -1.5%",flush=True)
contador=0
while True:
    try:
        ahora=time.time();tickers=ex.fetch_tickers(MONEDAS)
        precios={s:(tickers.get(s) or {}).get('last') for s in MONEDAS}
        for s,p in precios.items():
            if not p:continue
            hist[s].append(p);ticks[s]=ticks[s]+1 if ultimo[s] and p>ultimo[s] else 0;ultimo[s]=p
        pb=precios_bin(ahora);py=precios_byb(ahora)
        evaluar('OKX',precios);evaluar('BINANCE',pb);evaluar('BYBIT',py)
        if ahora-ult_libros>=10 and len(pos['OKX'])<MAXP:
            ult_libros=ahora;lo=libros_todos(libro_okx);lb=libros_todos(libro_bin);ly=libros_todos(libro_byb);cands=[]
            for sym in MONEDAS:
                if sym in pos['OKX'] or not precios[sym]:continue
                po=prediccion(precios[sym],lo.get(sym))
                pred=min(po,prediccion(pb.get(sym) or precios[sym],lb.get(sym))) if lb.get(sym) else po
                vo=verdes(bloques(lo.get(sym)));vb=verdes(bloques(lb.get(sym)));vy=verdes(bloques(ly.get(sym)))
                cands.append((pred,sym,vo,vb,vy))
                if pred<=PRED_MIN or vo<3 or (lb.get(sym) and vb<3):continue
                r=radio(sym,precios[sym],ahora);ultima_radio[sym]=r
                if r=='BAJA-BAJA':
                    if pred<=2.0:continue
                    ok,conf=confirmacion(sym,precios[sym],tickers,ahora,0.10)
                else:ok,conf=confirmacion(sym,precios[sym],tickers,ahora)
                if not ok:continue
                if comprar('OKX',sym,precios[sym],precios,conf):
                    comprar('BINANCE',sym,precios_bin(time.time(),True).get(sym),tick_bin)
                    comprar('BYBIT',sym,precios_byb(time.time(),True).get(sym),tick_byb);break
            cands.sort(reverse=True)
            diag=' | '.join(f"{s} pred {p:+.2f}% verdes OKX {vo}/3 BIN {vb}/3 BYB {vy}/3 {ultima_conf.get(s,'')}" for p,s,vo,vb,vy in cands[:3]) or 'sin candidatos'
            del lo,lb,ly;gc.collect()
        contador+=1
        if ahora-ult_latido>=LATIDO_CADA_SEG:
            ult_latido=ahora;pb=precios_bin(ahora,True);py=precios_byb(ahora,True)
            def abiertas(lado,pr):
                return ' | '.join(f"{'🔴' if pct(pr.get(s) or p['entry'],p['entry'])<0 else '🟢'} {s} @{p['entry']} ({pct(pr.get(s) or p['entry'],p['entry']):+.2f}%{' T' if p.get('trailing') else ''})" for s,p in pos[lado].items()) or 'ninguna'
            def resumen(lado,pr):
                return f"{lado} {len(pos[lado])}/{MAXP} USDT ${bal[lado]:.2f} VENTAS {ventas[lado][0]} Acum%+ {acum[lado][0]:+.2f}% Acum%- {acum[lado][1]:+.2f}% Ganancia {ventas[lado][1]:+.2f} ABIERTAS: {abiertas(lado,pr)}"
            log(f"💓 LATIDO DEMO - {resumen('OKX',precios)} || {resumen('BINANCE',pb)} || {resumen('BYBIT',py)} || DIAG: {diag} - V152")
    except Exception as e:print(f"[ERR loop]: {e}",flush=True)
    time.sleep(0.5) 