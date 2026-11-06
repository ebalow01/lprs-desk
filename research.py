"""Rebuild the historical evidence tables behind both strategies.

Slow and sample-dependent, so it is deliberately NOT part of the 15-minute
refresh: a failure here must never blank the live dashboard. Writes
research.json, which the page treats as static until this is run again.

Run manually, or weekly from CI:  python research.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "research.json"

TICKERS = ["^VIX", "^VIX3M", "^VIX9D", "SPY", "SPXL",
           "SVIX", "SVXY", "UVIX", "VXX", "VIXY"]
H = 21          # one month, in sessions
GAP = 21        # episodes must be this far apart to count as independent


def pull() -> pd.DataFrame:
    px = yf.download(TICKERS, start="2004-01-01", auto_adjust=True,
                     progress=False, threads=True)["Close"]
    return px.dropna(how="all")


def blended_short_vol(px: pd.DataFrame):
    """A continuous -1x short-vol series: actual SVIX from inception, and a
    calibrated -1x VIXY proxy for the years before it."""
    vy = px["VIXY"].dropna()
    syn = (1 - vy.pct_change().dropna()).cumprod()
    sv = px["SVIX"].dropna()
    ov = pd.concat([syn.rename("s"), sv.rename("a")], axis=1).dropna()
    j = pd.concat([ov["s"].pct_change().rename("s"),
                   ov["a"].pct_change().rename("a")], axis=1).dropna()
    slope, inter = np.polyfit(j["s"], j["a"], 1)
    r2 = float(np.corrcoef(j["s"], j["a"])[0, 1] ** 2)
    pr = (inter + slope * syn.pct_change()).dropna()
    bl = (1 + pr).cumprod()
    bl = bl * (sv.iloc[0] / bl.loc[sv.index[0]])
    series = pd.concat([bl[bl.index < sv.index[0]], sv]).sort_index()
    return series, {"slope": round(float(slope), 4),
                    "intercept_bp": round(float(inter) * 1e4, 2),
                    "r2": round(r2, 4), "n": int(len(j))}


def cell(fwd: pd.Series, index) -> dict:
    f = fwd.reindex(index).dropna()
    if not len(f):
        return {}
    pos = np.array([fwd.index.get_loc(i) for i in f.index])
    grp = np.concatenate([[0], np.cumsum(np.diff(pos) > GAP)])
    ep = f.groupby(grp).mean()
    return {"n": int(len(f)), "episodes": int(len(ep)),
            "mean": round(float(f.mean()), 4),
            "median": round(float(f.median()), 4),
            "pos": round(float((f > 0).mean()), 3),
            "worst": round(float(f.min()), 4),
            "sharpe": round(float(f.mean() / f.std()), 3),
            "ep_mean": round(float(ep.mean()), 4),
            "ep_pos": round(float((ep > 0).mean()), 3),
            "ep_worst": round(float(ep.min()), 4)}


def drawdowns(s: pd.Series, thresh=0.30):
    pk = s.cummax()
    dd = s / pk - 1
    out, inep, start = [], False, 0
    for k in range(len(s)):
        if not inep and dd.iloc[k] <= -0.05:
            inep, start = True, k
        elif inep and dd.iloc[k] >= -1e-4:
            seg = dd.iloc[start:k + 1]
            if seg.min() <= -thresh:
                t = seg.idxmin()
                out.append((s[s >= pk.loc[t]].index[0], t, float(seg.min()),
                            s.index[k]))
            inep = False
    if inep:
        seg = dd.iloc[start:]
        if seg.min() <= -thresh:
            t = seg.idxmin()
            out.append((s[s >= pk.loc[t]].index[0], t, float(seg.min()), None))
    end = s.index[-1]
    return [{"peak": a.strftime("%Y-%m-%d"), "trough": b.strftime("%Y-%m-%d"),
             "drop": round(c, 4),
             "recovered": d.strftime("%Y-%m-%d") if d is not None else None,
             # both clocks: from the trough is the shorter, friendlier number,
             # from the peak is how long a holder was actually underwater
             "yrs_trough": round(((d or end) - b).days / 365.25, 1),
             "yrs_peak": round(((d or end) - a).days / 365.25, 1),
             "needed": round(1 / (1 + c) - 1, 4)}
            for a, b, c, d in out]


def fg_provenance():
    """Look for a collection-method break in the Fear & Greed history.

    It is an unofficial scrape, so the page should say how uniform it is
    rather than assume one method throughout.
    """
    import io as _io
    import requests
    try:
        r = requests.get("https://raw.githubusercontent.com/whit3rabbit/"
                         "fear-greed-data/main/fear-greed.csv", timeout=20)
        r.raise_for_status()
        f = pd.read_csv(_io.StringIO(r.text))
    except Exception as exc:                                   # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}
    dc = next(c for c in f.columns if "date" in c.lower())
    vc = next(c for c in f.columns
              if c != dc and pd.api.types.is_numeric_dtype(f[c]))
    f[dc] = pd.to_datetime(f[dc], errors="coerce")
    f = f.dropna(subset=[dc]).sort_values(dc)
    eras = []
    for lo, hi, lbl in [(2011, 2015, "2011-2015"), (2016, 2020, "2016-2020"),
                        (2021, 2100, "2021-present")]:
        sub = f[(f[dc].dt.year >= lo) & (f[dc].dt.year <= hi)]
        if not len(sub):
            continue
        eras.append({"era": lbl, "n": int(len(sub)),
                     "integer_share": round(float((sub[vc] % 1 == 0).mean()), 4),
                     "mean_move": round(float(sub[vc].diff().abs().mean()), 2)})
    return {"start": f[dc].iloc[0].strftime("%Y-%m-%d"),
            "end": f[dc].iloc[-1].strftime("%Y-%m-%d"),
            "rows": int(len(f)), "eras": eras}


def main() -> int:
    px = pull()
    fg_prov = fg_provenance()
    print(f"pulled {px.shape[0]} rows, {px.shape[1]} tickers")
    S, calib = blended_short_vol(px)
    print(f"proxy calibration: {calib}")

    fwd = S.shift(-H) / S - 1
    X = pd.DataFrame({"fwd": fwd, "vix": px["^VIX"], "v3": px["^VIX3M"],
                      "v9": px["^VIX9D"]}).dropna()
    X["prev"] = X["vix"].shift(1)
    X["slope"] = X["v3"] / X["vix"] - 1
    X = X.dropna()
    fwdX = X["fwd"]

    above = X["vix"] >= 25
    cross = above & (X["prev"] < 25)
    cont = X["slope"] > 0

    gate = {
        "entry": cell(fwdX, X.index[cross & cont]),
        "armed": cell(fwdX, X.index[above & cont]),
        "inverted": cell(fwdX, X.index[above & ~cont]),
        "no_gate": cell(fwdX, X.index[above]),
        "bench": cell(fwdX, X.index),
    }

    # what a day with VIX>=25 looked like, split by the curve
    rejected = []
    for name, note, m in [
        ("Steeper curve (slope >= 5%)",
         "Flat against plain contango until the sample collapses.",
         above & (X["slope"] >= 0.05)),
        ("Steeper curve (slope >= 12%)",
         "Looks best of all, on five episodes. Not a sample.",
         above & (X["slope"] >= 0.12)),
        ("Near-term curve (VIX9D < VIX)",
         "Adds nothing either way.",
         above & cont & (X["v9"] / X["vix"] - 1 < 0)),
        ("Enter only while VIX is falling",
         "Worse. Entering into a rising VIX is the better side.",
         above & cont & (X["vix"] < X["prev"])),
    ]:
        c = cell(fwdX, X.index[m])
        if c:
            rejected.append({"name": name, "note": note, **c})

    # variance drag by the fund's own realized volatility
    r = S.pct_change().dropna()
    vol = r.rolling(63).std() * np.sqrt(252)
    slope_al = (px["^VIX3M"] / px["^VIX"] - 1).reindex(r.index)
    D = pd.DataFrame({"r": r, "vol": vol, "slope": slope_al}).dropna()
    buckets = []
    # The old <30% bucket held 31 days and printed +167% net, a small-sample
    # artifact that read as broken data at the top of the table. Folded into
    # the band below it; 100 days is the floor for showing a row at all.
    for lo, hi, lb in [(0, .45, "<45%"), (.45, .60, "45-60%"),
                       (.60, .80, "60-80%"), (.80, 1.0, "80-100%"),
                       (1.0, 9, ">100%")]:
        b = D[(D["vol"] >= lo) & (D["vol"] < hi)]
        if len(b) < 100:
            continue
        ar = float(b["r"].mean() * 252)
        sd = float(b["r"].std() * np.sqrt(252))
        buckets.append({"band": lb, "days": int(len(b)),
                        "share": round(len(b) / len(D), 4),
                        "slope": round(float(b["slope"].mean()), 4),
                        "arith": round(ar, 4), "drag": round(-.5 * sd ** 2, 4),
                        "net": round(ar - .5 * sd ** 2, 4)})
    arith_all = float(D["r"].mean() * 252)
    drag = {"buckets": buckets,
            "corr_vol_slope": round(float(D["vol"].corr(D["slope"])), 3),
            "arith": round(arith_all, 4),
            "breakeven_vol": round(float(np.sqrt(2 * arith_all)), 4),
            "share_above": round(float((D["vol"] > np.sqrt(2 * arith_all)).mean()), 4)}

    # lifetime comparison, same window for every name
    w = px[["SVIX", "SPY", "UVIX", "VXX", "VIXY", "SVXY"]].dropna()
    yrs = (w.index[-1] - w.index[0]).days / 365.25
    lifetime = {"start": w.index[0].strftime("%Y-%m-%d"),
                "end": w.index[-1].strftime("%Y-%m-%d"),
                "years": round(yrs, 2), "rows": []}
    for c in w.columns:
        s = w[c]
        rr = s.pct_change().dropna()
        tot = float(s.iloc[-1] / s.iloc[0] - 1)
        lifetime["rows"].append({
            "t": c, "total": round(tot, 4),
            "cagr": round((1 + tot) ** (1 / yrs) - 1, 4),
            "vol": round(float(rr.std() * np.sqrt(252)), 4),
            "mdd": round(float((s / s.cummax() - 1).min()), 4)})

    # Volmageddon: SVXY against the index it was short
    feb = px.loc["2018-01-31":"2018-02-12", ["^VIX", "VIXY", "SVXY"]].dropna()
    fr = feb.pct_change() * 100
    vol18 = [{"d": d.strftime("%Y-%m-%d"), "vix": round(float(feb["^VIX"][d]), 2),
              "index": round(float(fr["VIXY"][d]), 1),
              "fund": round(float(fr["SVXY"][d]), 1),
              "ideal": round(float(-fr["VIXY"][d]), 1),
              "gap": round(float(fr["SVXY"][d] + fr["VIXY"][d]), 1)}
             for d in feb.index[1:]]

    # How much of the real tail can the pre-2022 proxy even express? A
    # calibrated -1x VIXY series is a smooth arithmetic construction; it has
    # no mechanism for an overnight rebalancing failure. Quantify the gap so
    # the page can say that its pre-2022 tail figures are a floor.
    pr = -px["VIXY"].pct_change()
    rl = px["SVXY"].dropna().pct_change()
    pj = pd.concat([pr.rename("proxy"), rl.rename("real")], axis=1).dropna()
    worst = pj[pj["real"] <= -0.20].sort_values("real")
    proxy_blind = {
        "worst_proxy": round(float(pj["proxy"].min()), 4),
        "worst_proxy_on": pj["proxy"].idxmin().strftime("%Y-%m-%d"),
        "worst_real": round(float(pj["real"].min()), 4),
        "worst_real_on": pj["real"].idxmin().strftime("%Y-%m-%d"),
        "rows": [{"d": d.strftime("%Y-%m-%d"), "real": round(float(r["real"]), 4),
                  "proxy": round(float(r["proxy"]), 4),
                  "miss": round(float(r["real"] - r["proxy"]), 4)}
                 for d, r in worst.iterrows()],
    }

    # The half-the-variance argument applies to any daily-reset fund, which
    # includes the 3x the rotation buys. Stated here so the page does not
    # make the argument for one leveraged product and skip the other.
    lw = px[["SPY", "SPXL"]].dropna()
    spxl_drag = {}
    for t in ("SPY", "SPXL"):
        rr = lw[t].pct_change().dropna()
        sd = float(rr.std() * np.sqrt(252))
        yrs = (lw.index[-1] - lw.index[0]).days / 365.25
        spxl_drag[t] = {"vol": round(sd, 4),
                        "arith": round(float(rr.mean() * 252), 4),
                        "drag": round(-0.5 * sd ** 2, 4),
                        "realized": round(float((lw[t].iloc[-1] / lw[t].iloc[0])
                                                ** (1 / yrs) - 1), 4)}
    sd3 = float(lw["SPY"].pct_change().dropna().std() * np.sqrt(252) * 3)
    spxl_drag["ideal3x"] = {"vol": round(sd3, 4),
                            "drag": round(-0.5 * sd3 ** 2, 4),
                            "breakeven": round(0.5 * sd3 ** 2, 4)}
    spxl_drag["start"] = lw.index[0].strftime("%Y-%m-%d")

    cc = px[["^VIX", "^VIX3M"]].dropna()
    contango = {"share": round(float((cc["^VIX3M"] > cc["^VIX"]).mean()), 4),
                "since": cc.index[0].strftime("%Y-%m-%d"), "days": int(len(cc))}

    out = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sample": {"start": X.index[0].strftime("%Y-%m-%d"),
                   "end": X.index[-1].strftime("%Y-%m-%d"),
                   "days": int(len(X)), "horizon": H,
                   # the last H sessions have no 4-week forward return yet,
                   # so the signal sample necessarily trails the price data
                   "prices_to": px.index[-1].strftime("%Y-%m-%d")},
        "calibration": calib,
        "gate": gate,
        "rejected": rejected,
        "drag": drag,
        "lifetime": lifetime,
        "volmageddon": vol18,
        "drawdowns": {"SVIX": drawdowns(px["SVIX"].dropna()),
                      "SVXY": drawdowns(px["SVXY"].dropna()),
                      "SPY": drawdowns(px["SPY"].dropna(), 0.30)},
        "contango": contango,
        "proxy_blind": proxy_blind,
        "spxl_drag": spxl_drag,
        "fg_provenance": fg_prov,
    }
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"wrote {OUT.name}")
    print(f"  entry cell : {gate['entry']}")
    print(f"  inverted   : {gate['inverted']}")
    print(f"  breakeven vol {drag['breakeven_vol']:.0%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
