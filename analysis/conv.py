"""Does the replayed mode depend on where the replay was seeded?"""
import pandas as pd, numpy as np, io, requests, yfinance as yf
from datetime import timedelta
import lprs_signals as L

px = yf.download(["^VIX","SPY"], period="3y", interval="1d",
                 auto_adjust=True, progress=False)["Close"]
px = px.loc[:px["SPY"].last_valid_index()]
r = requests.get("https://raw.githubusercontent.com/whit3rabbit/"
                 "fear-greed-data/main/fear-greed.csv", timeout=20)
fgdf = pd.read_csv(io.StringIO(r.text))
dc = next(c for c in fgdf.columns if "date" in c.lower())
vc = next(c for c in fgdf.columns if c != dc and pd.api.types.is_numeric_dtype(fgdf[c]))
fgdf[dc] = pd.to_datetime(fgdf[dc], errors="coerce")
fg = fgdf.dropna(subset=[dc]).set_index(dc)[vc].sort_index()

spy, vix = px["SPY"].dropna(), px["^VIX"].dropna()
sma200 = spy.rolling(200).mean()

def replay(weeks, mode0, ramp0):
    fridays = [d for d in spy.index if d.weekday() == 4][-weeks:]
    mode, ramp, ep = mode0, ramp0, False
    for d in fridays:
        if d not in vix.index: continue
        v = float(vix.loc[d]); hist = vix.loc[:d]
        v10 = float(hist.iloc[-11:-1].max()) if len(hist) > 11 else None
        sm = sma200.loc[d]; sm = float(sm) if pd.notna(sm) else None
        f = fg.loc[:d]
        if not len(f): continue
        dec = L.decide(float(f.iloc[-1]), v, v10, float(spy.loc[d]), sm,
                       current=mode, ramp=ramp, episode_seasonal=ep,
                       traded_month=(d + timedelta(days=7)).month, **L.V5_FLAGS)
        if dec: mode, ramp, ep = dec["mode"], dec["ramp"], dec["episode_seasonal"]
    return mode, round(ramp*100)

print("Final state from every seed and lookback:\n")
print(f"  {'lookback':>9s} | " + " | ".join(f"{m} @{p}%" for m in ("CC","SPXL","CASH") for p in (20,40)))
rows = []
for weeks in (8, 13, 26, 52, 104):
    out = []
    for m0 in ("CC","SPXL","CASH"):
        for p0 in (.20,.40):
            out.append("%s @%d%%" % replay(weeks, m0, p0))
    rows.append((weeks, out))
    print(f"  {weeks:7d}w | " + " | ".join(f"{o:>9s}" for o in out))

uniq = {o for _, out in rows for o in out}
print(f"\n  distinct outcomes across all {sum(len(o) for _,o in rows)} runs: {uniq}")
print("  -> converges" if len(uniq) == 1 else "  -> DOES NOT converge; the seed matters")
