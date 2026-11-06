import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd, numpy as np, yfinance as yf
import lprs_backtest as B

df = B.load_data(); bench = B.run_benchmark(df)
rf = df[df.Date >= B.SIM_START]["tbill"].mean()/100.0

print("A. THE APR/NOV RULE, run through the actual strategy")
print(f"   {'variant':34s} {'final':>12s} {'CAGR':>8s} {'maxDD':>8s} {'Sharpe':>7s} {'Sortino':>8s}")
base = None
for lbl, kw in [("v5 as shipped (seasonal=loose)", dict(seasonal="loose")),
                ("seasonal OFF", dict(seasonal=None)),
                ("seasonal=strict", dict(seasonal="strict"))]:
    d,_ = B.run_lprs(df, cash_window="hold", stab=True, bear=True, **kw)
    m = B.calc_metrics(d["nav"], rf)
    if base is None: base = m["cagr"]
    print(f"   {lbl:34s} ${m['final']:>11,.0f} {m['cagr']:>+7.2f}% {m['maxdd']:>+7.1f}% "
          f"{m['sharpe']:>7.2f} {m['sortino']:>8.2f}   ({m['cagr']-base:+.2f} vs shipped)")
mb = B.calc_metrics(bench["nav"], rf)
print(f"   {'SPY buy and hold':34s} ${mb['final']:>11,.0f} {mb['cagr']:>+7.2f}% {mb['maxdd']:>+7.1f}% "
      f"{mb['sharpe']:>7.2f} {mb['sortino']:>8.2f}")

print("\n   placebo: give the relaxed window to each OTHER month pair")
import lprs_signals as LS
orig = LS.decide
res = []
for pair in [(1,7),(2,8),(3,9),(4,11),(5,12),(6,10)]:
    def patched(fg,vix,v10,spy,sma,current="CC",ramp=.20,episode_seasonal=False,
                traded_month=1,*,_p=pair,**kw):
        kw["seasonal"]="loose"
        tm = 4 if traded_month==_p[0] else 11 if traded_month==_p[1] else (
             1 if traded_month in (4,11) else traded_month)
        return orig(fg,vix,v10,spy,sma,current,ramp,episode_seasonal,tm,**kw)
    LS.decide = patched; B.decide = patched
    d,_ = B.run_lprs(df, cash_window="hold", stab=True, bear=True, seasonal="loose")
    m = B.calc_metrics(d["nav"], rf)
    res.append((pair, m["cagr"], m["sharpe"]))
LS.decide = orig; B.decide = orig
for p,c,sh in sorted(res, key=lambda x:-x[1]):
    star = "  <- the shipped pair" if p==(4,11) else ""
    print(f"     months {p[0]:2d}/{p[1]:2d}: CAGR {c:+.2f}%  Sharpe {sh:.2f}{star}")
