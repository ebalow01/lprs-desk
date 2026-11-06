import pandas as pd, numpy as np, io, requests, yfinance as yf
px = yf.download(["^VIX","VIXY","SVXY","SVIX","SPY","SPXL"], start="2004-01-01",
                 auto_adjust=True, progress=False)["Close"]

print("B. CAN THE PRE-2022 PROXY EVEN REPRESENT THE TAIL IT IS STANDING IN FOR?")
vy = px["VIXY"].dropna()
syn_r = -vy.pct_change()                      # a perfect -1x daily reset
real = px["SVXY"].dropna().pct_change()
j = pd.concat([syn_r.rename("proxy"), real.rename("svxy")], axis=1).dropna()
print(f"   worst single day, perfect -1x VIXY proxy : {j['proxy'].min()*100:+7.1f}%  on {j['proxy'].idxmin().date()}")
print(f"   worst single day, the real SVXY fund     : {j['svxy'].min()*100:+7.1f}%  on {j['svxy'].idxmin().date()}")
d18 = pd.Timestamp("2018-02-06")
print(f"\n   2018-02-06, the worst day short vol has ever had:")
print(f"     proxy says        {j.loc[d18,'proxy']*100:+7.1f}%")
print(f"     the fund actually {j.loc[d18,'svxy']*100:+7.1f}%")
print(f"     the proxy misses the event by {abs(j.loc[d18,'svxy']-j.loc[d18,'proxy'])*100:.0f} points")
big = j[j["svxy"] <= -0.20]
print(f"\n   every day the real fund lost 20%+ ({len(big)} of them):")
for d,r in big.iterrows():
    print(f"     {d.date()}  fund {r['svxy']*100:+7.1f}%   proxy {r['proxy']*100:+7.1f}%")
print("   -> the proxy is a smooth arithmetic construction. It cannot produce an")
print("      overnight rebalancing failure, so every pre-2022 tail figure is a")
print("      floor on the damage, not an estimate of it.")

print("\nC. VARIANCE DRAG ON SPXL -- the same argument applied to the 3x fund")
w = px[["SPY","SPXL"]].dropna()
for t in ["SPY","SPXL"]:
    r = w[t].pct_change().dropna()
    sd = r.std()*np.sqrt(252); ar = r.mean()*252
    yrs = (w.index[-1]-w.index[0]).days/365.25
    geo = (w[t].iloc[-1]/w[t].iloc[0])**(1/yrs)-1
    print(f"   {t:5s} vol {sd*100:5.1f}%  arith {ar*100:+6.1f}%  drag {-0.5*sd**2*100:+6.1f}%  "
          f"realized {geo*100:+6.1f}%/yr")
rs = w["SPY"].pct_change().dropna(); sd3 = rs.std()*np.sqrt(252)*3
print(f"   a perfect 3x of SPY would carry vol {sd3*100:.1f}% and drag "
      f"{-0.5*sd3**2*100:+.1f}%/yr")
print(f"   breakeven: 3x SPY needs arithmetic return above {0.5*sd3**2*100:.1f}%/yr just to stand still")

print("\nD. HOW GENUINE IS THE FEAR & GREED HISTORY?")
r = requests.get("https://raw.githubusercontent.com/whit3rabbit/fear-greed-data/main/fear-greed.csv", timeout=20)
f = pd.read_csv(io.StringIO(r.text))
dc = next(c for c in f.columns if "date" in c.lower())
vc = next(c for c in f.columns if c != dc and pd.api.types.is_numeric_dtype(f[c]))
f[dc] = pd.to_datetime(f[dc], errors="coerce"); f = f.dropna(subset=[dc]).sort_values(dc)
print(f"   columns     : {list(f.columns)}")
print(f"   range       : {f[dc].iloc[0].date()} -> {f[dc].iloc[-1].date()}  ({len(f)} rows)")
print(f"   distinct values: {f[vc].nunique()}  (a scrape of an integer index should be chunky)")
for lbl, sub in [("2011-2015", f[f[dc].dt.year<=2015]), ("2016-2020", f[(f[dc].dt.year>=2016)&(f[dc].dt.year<=2020)]),
                 ("2021-2026", f[f[dc].dt.year>=2021])]:
    dv = sub[vc].diff().abs()
    print(f"   {lbl}: n={len(sub):5d}  mean |day-on-day move| {dv.mean():5.2f}  "
          f"share of exact-integer values {(sub[vc]%1==0).mean():5.1%}")
