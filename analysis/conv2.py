"""How often would the replay have been seed-dependent, historically?"""
import pandas as pd, numpy as np, io, requests, yfinance as yf
from datetime import timedelta
import lprs_signals as L

px = yf.download(["^VIX","SPY"], start="2011-01-01", auto_adjust=True,
                 progress=False)["Close"]
px = px.loc[:px["SPY"].last_valid_index()]
r = requests.get("https://raw.githubusercontent.com/whit3rabbit/"
                 "fear-greed-data/main/fear-greed.csv", timeout=20)
f0 = pd.read_csv(io.StringIO(r.text))
dc = next(c for c in f0.columns if "date" in c.lower())
vc = next(c for c in f0.columns if c != dc and pd.api.types.is_numeric_dtype(f0[c]))
f0[dc] = pd.to_datetime(f0[dc], errors="coerce")
fg = f0.dropna(subset=[dc]).set_index(dc)[vc].sort_index()

spy, vix = px["SPY"].dropna(), px["^VIX"].dropna()
sma200 = spy.rolling(200).mean()
fridays = [d for d in spy.index if d.weekday() == 4 and d in vix.index]
fridays = [d for d in fridays if pd.notna(sma200.loc[d]) and len(fg.loc[:d])]

# precompute inputs once
INP = {}
for d in fridays:
    hist = vix.loc[:d]
    INP[d] = (float(fg.loc[:d].iloc[-1]), float(vix.loc[d]),
              float(hist.iloc[-11:-1].max()) if len(hist) > 11 else None,
              float(spy.loc[d]), float(sma200.loc[d]),
              (d + timedelta(days=7)).month)

def run(seq, mode0, ramp0):
    mode, ramp, ep = mode0, ramp0, False
    for d in seq:
        f, v, v10, s, sm, tm = INP[d]
        dec = L.decide(f, v, v10, s, sm, current=mode, ramp=ramp,
                       episode_seasonal=ep, traded_month=tm, **L.V5_FLAGS)
        if dec: mode, ramp, ep = dec["mode"], dec["ramp"], dec["episode_seasonal"]
    return mode, round(ramp*100)

SEEDS = [(m, p) for m in ("CC","SPXL","CASH") for p in (.20,.40)]
W = 26
agree_mode = agree_both = tested = 0
bad = []
for i in range(W, len(fridays)):
    seq = fridays[i-W:i+1]
    outs = {run(seq, m, p) for m, p in SEEDS}
    tested += 1
    if len({o[0] for o in outs}) == 1: agree_mode += 1
    if len(outs) == 1: agree_both += 1
    else: bad.append((seq[-1].date(), sorted(outs)))

print(f"26-week replay evaluated on {tested} historical Fridays, 6 seeds each\n")
print(f"  mode agrees across all seeds : {agree_mode}/{tested} = {agree_mode/tested:.1%}")
print(f"  mode AND ramp agree          : {agree_both}/{tested} = {agree_both/tested:.1%}")
print(f"\n  Fridays where the seed changed the answer: {len(bad)}")
for d, outs in bad[:12]:
    print(f"    {d}  ->  {outs}")
if len(bad) > 12: print(f"    ... and {len(bad)-12} more")
