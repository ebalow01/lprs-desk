import sys; from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd, numpy as np
import lprs_backtest as B

df = B.load_data(); bench = B.run_benchmark(df)
rf = df[df.Date >= B.SIM_START]["tbill"].mean()/100.0
mb = B.calc_metrics(bench["nav"], rf)
orig_iv = B.calculate_iv

print("1. WHAT IF THE OPTION PRICING MODEL IS OVERPRICED?")
print("   Buybacks are charged at INTRINSIC (S-K), assignments at (close-strike).")
print("   Both are pure price moves, so they do NOT shrink when premium does.")
print()
print(f"   {'IV scale':>9s} {'gross prem':>12s} {'buybacks':>11s} {'assign':>11s} "
      f"{'NET opt':>11s} {'CAGR':>8s} {'vs SPY':>8s} {'assigns':>8s}")
rows=[]
for k in [1.0, 0.8, 0.6, 0.5, 0.4, 0.33]:
    B.calculate_iv = (lambda vl, dte, S, K, _k=k: orig_iv(vl, dte, S, K) * _k)
    d, led = B.run_lprs(df, cash_window="hold", stab=True, bear=True, seasonal="loose")
    m = B.calc_metrics(d["nav"], rf)
    net = led.premium_collected - led.buyback_costs - led.assignment_losses - led.commissions
    rows.append((k, m["cagr"], net))
    print(f"   {k:>8.2f}x ${led.premium_collected:>11,.0f} ${led.buyback_costs:>10,.0f} "
          f"${led.assignment_losses:>10,.0f} ${net:>10,.0f} {m['cagr']:>+7.2f}% "
          f"{m['cagr']-mb['cagr']:>+7.2f}% {led.assignment_count:>8d}")
B.calculate_iv = orig_iv
print(f"   {'SPY B&H':>9s} {'':>12s} {'':>11s} {'':>11s} {'':>11s} {mb['cagr']:>+7.2f}%")

print("\n2. WHERE DOES THE ROTATION EDGE COME FROM?")
print(f"   {'run':44s} {'CAGR':>8s} {'vs SPY':>8s}")
for lbl, kw in [("with calls, Apr/Nov on   (as shipped)", dict(no_cc=False, use_gray=True, seasonal="loose")),
                ("with calls, Apr/Nov off",               dict(no_cc=False, use_gray=True, seasonal=None)),
                ("no calls,  Apr/Nov on",                 dict(no_cc=True,  use_gray=False, seasonal="loose")),
                ("no calls,  Apr/Nov off",                dict(no_cc=True,  use_gray=False, seasonal=None))]:
    d,_ = B.run_lprs(df, cash_window="hold", stab=True, bear=True, **kw)
    m = B.calc_metrics(d["nav"], rf)
    print(f"   {lbl:44s} {m['cagr']:>+7.2f}% {m['cagr']-mb['cagr']:>+7.2f}%")
print(f"   {'SPY buy and hold':44s} {mb['cagr']:>+7.2f}% {0:>+7.2f}%")

print("\n3. DO THE TWO RULES FIRE IN THE SAME WEATHER?")
import yfinance as yf, io, requests
from datetime import timedelta
import lprs_signals as LS, svix_signals as SS
px = yf.download(["^VIX","^VIX3M","SPY"], start="2011-01-01", auto_adjust=True,
                 progress=False)["Close"]
px = px.loc[:px["SPY"].last_valid_index()]
r = requests.get("https://raw.githubusercontent.com/whit3rabbit/fear-greed-data/main/fear-greed.csv", timeout=20)
f0 = pd.read_csv(io.StringIO(r.text)); dc=next(c for c in f0.columns if "date" in c.lower())
vc = next(c for c in f0.columns if c!=dc and pd.api.types.is_numeric_dtype(f0[c]))
f0[dc]=pd.to_datetime(f0[dc],errors="coerce"); fg=f0.dropna(subset=[dc]).set_index(dc)[vc].sort_index()
spy, vix, v3 = px["SPY"].dropna(), px["^VIX"].dropna(), px["^VIX3M"].dropna()
sma=spy.rolling(200).mean()
fri=[d for d in spy.index if d.weekday()==4 and d in vix.index and d in v3.index
     and pd.notna(sma.loc[d]) and len(fg.loc[:d])]
mode, ramp, ep = "CC", .20, False
both=lp=sv=0
for d in fri:
    h=vix.loc[:d]; v=float(vix.loc[d])
    dec=LS.decide(float(fg.loc[:d].iloc[-1]), v,
                  float(h.iloc[-11:-1].max()) if len(h)>11 else None,
                  float(spy.loc[d]), float(sma.loc[d]), current=mode, ramp=ramp,
                  episode_seasonal=ep, traded_month=(d+timedelta(days=7)).month,
                  **LS.V5_FLAGS)
    if not dec: continue
    mode, ramp, ep = dec["mode"], dec["ramp"], dec["episode_seasonal"]
    sd = SS.decide(v, float(h.iloc[-2]) if len(h)>1 else None, float(v3.loc[d]))
    inspxl = mode=="SPXL"; svon = bool(sd and sd["state"] in ("ENTRY","ARMED"))
    lp += inspxl; sv += svon; both += inspxl and svon
print(f"   Fridays examined          : {len(fri)}")
print(f"   LPRS in SPXL              : {lp}  ({lp/len(fri):.0%})")
print(f"   SVIX gate entry or armed  : {sv}  ({sv/len(fri):.0%})")
print(f"   BOTH at once              : {both}  ({both/len(fri):.0%} of all Fridays,"
      f" {both/max(lp,1):.0%} of SPXL weeks)")
print("   -> if both are run together the levered-long and short-vol books take")
print("      their worst weeks simultaneously; the page analyses them apart.")
