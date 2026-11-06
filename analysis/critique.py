import pandas as pd, numpy as np, io, requests, yfinance as yf
from datetime import timedelta
import lprs_signals as L

px = yf.download(["^VIX","^VIX3M","SPY","SPXL","VIXY","SVIX"], start="2004-01-01",
                 auto_adjust=True, progress=False)["Close"]
px = px.loc[:px["SPY"].last_valid_index()]

# ---------- 1. like-for-like: fresh cross, with and without the curve ----------
vy = px["VIXY"].dropna(); syn=(1-vy.pct_change().dropna()).cumprod()
sv = px["SVIX"].dropna()
ov = pd.concat([syn.rename("s"),sv.rename("a")],axis=1).dropna()
j = pd.concat([ov["s"].pct_change().rename("s"),ov["a"].pct_change().rename("a")],axis=1).dropna()
sl,ic = np.polyfit(j["s"],j["a"],1)
bl=(1+(ic+sl*syn.pct_change()).dropna()).cumprod(); bl=bl*(sv.iloc[0]/bl.loc[sv.index[0]])
S=pd.concat([bl[bl.index<sv.index[0]],sv]).sort_index()
H=21
X=pd.DataFrame({"fwd":S.shift(-H)/S-1,"vix":px["^VIX"],"v3":px["^VIX3M"]}).dropna()
X["prev"]=X["vix"].shift(1); X["slope"]=X["v3"]/X["vix"]-1; X=X.dropna()

def ep(ix):
    if not len(ix): return 0
    p=np.array([X.index.get_loc(i) for i in ix]); return 1+int((np.diff(np.sort(p))>H).sum())
def cell(m,label):
    f=X[m]["fwd"]
    print(f"  {label:38s} n={len(f):4d} ep={ep(X[m].index):3d} mean {f.mean()*100:+6.1f}% "
          f"worst {f.min()*100:+7.1f}% m/sd {f.mean()/f.std():5.2f}")
cross=(X["vix"]>=25)&(X["prev"]<25); cont=X["slope"]>0
print("1. LIKE-FOR-LIKE on the rule as defined (fresh cross), not 'any day >25'")
cell(cross,                 "fresh cross >25, NO curve gate")
cell(cross & cont,          "fresh cross >25, curve up   [the rule]")
cell(cross & ~cont,         "fresh cross >25, curve inverted")
print("   the page's prose compares -75% (any day, inverted) with -20% (fresh cross, curve up)")
print("   -> two different samples. The honest like-for-like pair is the two rows above.\n")

# ---------- 2. does the Bull gate cancel Rule 1? ----------
r=requests.get("https://raw.githubusercontent.com/whit3rabbit/fear-greed-data/main/fear-greed.csv",timeout=20)
f0=pd.read_csv(io.StringIO(r.text)); dc=next(c for c in f0.columns if "date" in c.lower())
vc=next(c for c in f0.columns if c!=dc and pd.api.types.is_numeric_dtype(f0[c]))
f0[dc]=pd.to_datetime(f0[dc],errors="coerce"); fg=f0.dropna(subset=[dc]).set_index(dc)[vc].sort_index()
spy,vix=px["SPY"].dropna(),px["^VIX"].dropna(); sma=spy.rolling(200).mean()
fri=[d for d in spy.index if d.weekday()==4 and d in vix.index and pd.notna(sma.loc[d]) and len(fg.loc[:d])]
rows=[]
for d in fri:
    h=vix.loc[:d]
    rows.append(dict(d=d, fg=float(fg.loc[:d].iloc[-1]), vix=float(vix.loc[d]),
        v10=float(h.iloc[-11:-1].max()) if len(h)>11 else np.nan,
        spy=float(spy.loc[d]), sma=float(sma.loc[d]), mo=(d+timedelta(days=7)).month))
F=pd.DataFrame(rows).set_index("d")
F["trigger"]=(F.fg<=25)&(F.vix>=20)
F["stab"]=F.vix<F.v10
F["bull"]=F.spy>F.sma
F["seas"]=F.mo.isin([4,11])&((F.fg<=45)|(F.vix>=20))
t=F[F.trigger]
print("2. DOES THE BULL GATE CANCEL RULE 1?")
print(f"   Fridays where Rule 1 (F&G<=25 & VIX>=20) fired : {len(t)}")
print(f"     of those, SPY below its 200-day (bull fails) : {(~t.bull).sum()} = {(~t.bull).mean():.0%}")
print(f"     also blocked by stabilized                   : {(~t.stab).sum()} = {(~t.stab).mean():.0%}")
print(f"     passing BOTH gates (standard branch entry)   : {(t.bull&t.stab).sum()}")
print(f"     rescued by the Apr/Nov branch (needs no bull): {((~t.bull)&t.stab&t.seas).sum()}")
print()

# ---------- 3. is the Apr/Nov relaxation real? ----------
print("3. THE APR/NOV RELAXATION, tested the way the SVIX filters were")
fwd_spy=(spy.shift(-H)/spy-1)
only_seas=F.seas&~F.trigger&F.stab      # entries the relaxation alone creates
base=~F.trigger
for lbl,m in [("entries the Apr/Nov branch alone creates", only_seas),
              ("all other non-trigger Fridays", base&~only_seas)]:
    f=fwd_spy.reindex(F.index[m]).dropna()
    if len(f)<5: print(f"   {lbl:44s} (thin)"); continue
    pos=np.array([spy.index.get_loc(i) for i in f.index])
    g=np.concatenate([[0],np.cumsum(np.diff(pos)>H)])
    e=f.groupby(g).mean()
    print(f"   {lbl:44s} n={len(f):3d} ep={len(e):2d} mean {f.mean()*100:+5.2f}% "
          f"pos {(f>0).mean()*100:3.0f}% worst {f.min()*100:+6.1f}%")
f1=fwd_spy.reindex(F.index[only_seas]).dropna()
print("\n   drop-one-year on the Apr/Nov-only entries (SPY 4wk fwd):")
for y in sorted({d.year for d in f1.index}):
    sub=f1[[d.year!=y for d in f1.index]]
    print(f"     drop {y}: n={len(sub):3d} mean {sub.mean()*100:+5.2f}%")
