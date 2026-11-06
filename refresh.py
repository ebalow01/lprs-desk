"""Fetch live market inputs and resolve both strategy signals into data.json.

Runs every 15 minutes while the US market is open (GitHub Actions cron).
Keep this fast and defensive: a failure here blanks the dashboard, so every
optional input degrades to None rather than raising.

Historical research tables live in research.json, built by research.py on a
separate schedule. Nothing slow or sample-dependent belongs in this file.
"""
from __future__ import annotations

import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lprs_signals  # noqa: E402
import svix_signals  # noqa: E402

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data.json"

FG_URL = ("https://raw.githubusercontent.com/whit3rabbit/"
          "fear-greed-data/main/fear-greed.csv")
DTB3_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3"

TICKERS = ["^VIX", "^VIX3M", "^VIX9D", "SPY", "SPXL",
           "SVIX", "SVXY", "UVIX", "VXX", "VIXY"]

# NYSE full-day closures. Half-days still trade, so they are not listed.
HOLIDAYS_2026 = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
}
HOLIDAYS_2027 = {
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
    "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
}
HOLIDAYS = HOLIDAYS_2026 | HOLIDAYS_2027


def eastern_now() -> datetime:
    """US Eastern wall clock. DST runs 2nd Sunday of March to 1st of November."""
    u = datetime.now(timezone.utc)
    y = u.year
    mar = datetime(y, 3, 8, tzinfo=timezone.utc)
    dst_start = mar + timedelta(days=(6 - mar.weekday()) % 7)      # 2nd Sun Mar
    nov = datetime(y, 11, 1, tzinfo=timezone.utc)
    dst_end = nov + timedelta(days=(6 - nov.weekday()) % 7)        # 1st Sun Nov
    offset = -4 if dst_start <= u < dst_end else -5
    return u + timedelta(hours=offset)


def market_state(now_et: datetime) -> dict:
    d = now_et.strftime("%Y-%m-%d")
    minutes = now_et.hour * 60 + now_et.minute
    weekday = now_et.weekday() < 5
    holiday = d in HOLIDAYS
    is_open = weekday and not holiday and 9 * 60 + 30 <= minutes < 16 * 60
    if holiday:
        why = "exchange holiday"
    elif not weekday:
        why = "weekend"
    elif minutes < 9 * 60 + 30:
        why = "pre-market"
    elif minutes >= 16 * 60:
        why = "after the close"
    else:
        why = "regular session"
    return {"open": is_open, "note": why,
            "et": now_et.strftime("%Y-%m-%d %H:%M")}


def safe(fn, label, default=None):
    try:
        return fn()
    except Exception as exc:                                   # noqa: BLE001
        print(f"  ! {label}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return default


def fetch_prices() -> pd.DataFrame:
    df = yf.download(TICKERS, period="2y", interval="1d",
                     auto_adjust=True, progress=False, threads=True)["Close"]
    df = df.dropna(how="all")
    # Outside regular hours yfinance emits a partial row for today in which
    # only the index tickers have printed. Reading "last value per column"
    # across that row silently mixes two sessions: a live VIX against
    # yesterday's SPY. Anchor on SPY, the most liquid name here -- if it has
    # not printed, no row for that date is usable.
    if "SPY" in df:
        anchor = df["SPY"].last_valid_index()
        if anchor is not None:
            df = df.loc[:anchor]
    return df


def fetch_fear_greed():
    r = requests.get(FG_URL, timeout=20)
    r.raise_for_status()
    fg = pd.read_csv(io.StringIO(r.text))
    col = next(c for c in fg.columns if "date" in c.lower())
    val = next(c for c in fg.columns
               if c != col and pd.api.types.is_numeric_dtype(fg[c]))
    fg[col] = pd.to_datetime(fg[col], errors="coerce")
    fg = fg.dropna(subset=[col]).sort_values(col)
    last = fg.iloc[-1]
    return {"value": round(float(last[val]), 1),
            "asof": last[col].strftime("%Y-%m-%d"),
            "series": [{"d": d.strftime("%Y-%m-%d"), "v": round(float(v), 1)}
                       for d, v in zip(fg[col].tail(180), fg[val].tail(180))]}


def fetch_dtb3():
    r = requests.get(DTB3_URL, timeout=20)
    r.raise_for_status()
    t = pd.read_csv(io.StringIO(r.text))
    t.columns = [c.strip().upper() for c in t.columns]
    dc = t.columns[0]
    t[dc] = pd.to_datetime(t[dc], errors="coerce")
    t["DTB3"] = pd.to_numeric(t["DTB3"], errors="coerce")
    t = t.dropna()
    return {"value": round(float(t["DTB3"].iloc[-1]), 2),
            "asof": t[dc].iloc[-1].strftime("%Y-%m-%d")}


def fg_health(fgd, now_et):
    """Fear & Greed with an explicit freshness verdict.

    It is a third-party reconstruction of a CNN index, not a first-party
    feed, and LPRS cannot resolve at all without it. That makes it the one
    hard dependency in the pipeline, so its age is reported rather than
    assumed good.
    """
    if not fgd:
        return {"value": None, "label": "unavailable", "asof": None,
                "age_days": None, "status": "down",
                "note": ("The Fear & Greed feed did not respond. LPRS cannot "
                         "resolve without it, so no instruction is shown.")}
    asof = datetime.strptime(fgd["asof"], "%Y-%m-%d")
    age = (now_et.replace(tzinfo=None) - asof).days
    if age <= 4:
        st, note = "ok", ""
    elif age <= 10:
        st, note = ("stale",
                    f"The Fear & Greed feed last updated {age} days ago. "
                    f"The LPRS instruction is running on that older reading.")
    else:
        st, note = ("down",
                    f"The Fear & Greed feed has not updated in {age} days. "
                    f"Treat the LPRS instruction as unreliable.")
    return {"value": fgd["value"], "label": fg_label(fgd["value"]),
            "asof": fgd["asof"], "age_days": age, "status": st, "note": note}


def fg_label(v):
    if v is None:
        return "unknown"
    if v <= 25:
        return "extreme fear"
    if v <= 45:
        return "fear"
    if v < 55:
        return "neutral"
    if v < 75:
        return "greed"
    return "extreme greed"


def next_week_expiry_month(now_et: datetime) -> int:
    """LPRS seasonal windows key off the month of the week being traded."""
    days_to_fri = (4 - now_et.weekday()) % 7
    this_fri = now_et + timedelta(days=days_to_fri)
    return (this_fri + timedelta(days=7)).month


def replay_mode(px: pd.DataFrame, fg_series, weeks: int = 26):
    """Walk the weekly signal forward to derive today's mode and ramp.

    The LPRS decision is stateful (it carries mode and ramp), so the only
    honest way to show a current mode is to replay it rather than assume one.
    """
    spy = px["SPY"].dropna()
    vix = px["^VIX"].dropna()
    sma200 = spy.rolling(200).mean()
    fg = pd.Series({pd.Timestamp(p["d"]): p["v"] for p in fg_series}) \
        if fg_series else pd.Series(dtype=float)

    fridays = [d for d in spy.index if d.weekday() == 4][-weeks:]
    mode, ramp, episode = "CC", .20, False
    log = []
    for d in fridays:
        if d not in vix.index:
            continue
        v = float(vix.loc[d])
        hist = vix.loc[:d]
        v10 = float(hist.iloc[-11:-1].max()) if len(hist) > 11 else None
        s = float(spy.loc[d])
        sm = sma200.loc[d]
        sm = float(sm) if pd.notna(sm) else None
        f = fg.loc[:d]
        f = float(f.iloc[-1]) if len(f) else None
        if f is None:
            continue
        dec = lprs_signals.decide(
            f, v, v10, s, sm, current=mode, ramp=ramp,
            episode_seasonal=episode,
            traded_month=(d + timedelta(days=7)).month,
            **lprs_signals.V5_FLAGS)
        if not dec:
            continue
        mode, ramp, episode = dec["mode"], dec["ramp"], dec["episode_seasonal"]
        log.append({"d": d.strftime("%Y-%m-%d"), "fg": round(f, 1),
                    "vix": round(v, 2), "mode": mode,
                    "ramp": round(ramp * 100), "reason": dec["reason"]})
    return mode, ramp, episode, log[-14:]


def lprs_action(dec, vix, vix10h, spy, sma200, fg, vix10h_next=None):
    """Turn the weekly decision into an instruction, plus what would change it.

    Deliberately stateless. entry_ok, the cash triggers and the gray zone are
    all computed from market data alone -- none of them consult the carried
    mode -- so the instruction is valid for a reader who holds nothing and
    has never seen this page. Only the mode label and the ramp counter ever
    needed the replay, and neither belongs in the headline.
    """
    seas, trig = dec["seasonal_trigger"], dec["trigger"]
    armed = trig or seas

    if dec["standard_cash"] or dec["seasonal_cash"]:
        act, tone = "RAISE CASH", "warn"
        note = "The cash trigger is live: volatility is low and the crowd is greedy."
    elif dec["entry_ok"]:
        act, tone = "ACCUMULATE SPXL", "good"
        note = ("Buy 2 percentage points of SPXL this week, and again each week "
                "the gates keep passing, to a 40% cap.")
    elif armed:
        act, tone = "HOLD", "warn"
        note = ("A trigger is live but an entry gate failed. Change nothing: "
                "do not add leverage, do not sell what you have.")
    elif dec["gray_hold"]:
        act, tone = "HOLD", "flat"
        note = ("VIX is in the 15-20 gray zone, too high to sell calls into and "
                "too low to buy leverage. Change nothing.")
    else:
        act, tone = "SELL COVERED CALLS", "good"
        note = ("The income regime: hold the shares and sell weekly out-of-the-"
                "money calls against them.")

    # What has to happen for the instruction to change
    nxt = []
    if act in ("HOLD",):
        # The 10-day window rolls forward, so the level that will gate the
        # NEXT signal is not the one that gated this one. Today's close enters
        # the window; quoting the stale level sends the reader watching the
        # wrong number.
        thr = vix10h_next if vix10h_next else vix10h
        if armed and not dec["stabilized"] and thr:
            nxt.append(("ACCUMULATE SPXL",
                        f"VIX closes below {thr:.2f}, the 10-day high that will "
                        f"apply at the next signal (now {vix:.2f})"))
        if trig and not seas and not dec["bull"] and sma200:
            nxt.append(("ACCUMULATE SPXL",
                        f"SPY closes above its 200-day average of "
                        f"{sma200:.2f} (now {spy:.2f})"))
        if not armed:
            nxt.append(("SELL COVERED CALLS", "VIX leaves the 15-20 band"))
    elif act == "ACCUMULATE SPXL":
        thr2 = vix10h_next if vix10h_next else vix10h
        nxt.append(("HOLD", f"VIX closes above {thr2:.2f}, making a new 10-day high"
                    if thr2 else "VIX makes a new 10-day high"))
        if fg is not None:
            nxt.append(("SELL COVERED CALLS",
                        f"Fear & Greed recovers above 45 and VIX falls under 20 "
                        f"(now {fg:.0f} and {vix:.2f})"))
    elif act == "SELL COVERED CALLS":
        if fg is not None:
            nxt.append(("ACCUMULATE SPXL",
                        f"Fear & Greed falls to 25 or less with VIX at 20 or more "
                        f"(now {fg:.0f} and {vix:.2f})"))
        nxt.append(("RAISE CASH", "VIX drops to 12 with Fear & Greed above 70"))
    # The Apr/Nov relaxation is the least validated clause in the ruleset --
    # it ranks first of six month pairs, which is what picking the best of
    # six looks like. When it is live, say so on the card rather than only
    # in the research below.
    caveat = None
    if dec["seasonal_trigger"]:
        caveat = ("The April/November window is active. That clause ranks first "
                  "of six month pairs in a placebo test and loses to Jan/Jul on "
                  "Sharpe, so treat any entry it enables as the least supported "
                  "part of this ruleset.")
        if not dec["trigger"]:
            caveat = ("The standard trigger is NOT firing. This reading rests "
                      "entirely on the April/November window, which is the "
                      "least validated clause in the ruleset.")
    return {"action": act, "tone": tone, "note": note, "caveat": caveat,
            "next": [{"to": a, "when": w} for a, w in nxt]}


def svix_action(dec, entry_vix, limit):
    """Entry instruction for the carry gate, and what would unlock it.

    The gate only ever decides entries. Every exit rule tested made outcomes
    worse, so there is deliberately no sell signal here.
    """
    if dec["state"] == "ENTRY":
        return {"action": "ENTER", "tone": "good",
                "note": ("A fresh cross with the curve paying. This is the one "
                         "cell in the study that beats doing nothing."),
                "next": []}
    need = []
    if not dec["above"]:
        need.append(f"VIX reaches {entry_vix:.0f} (now {dec['vix']:.2f})")
    if not dec["contango"]:
        gap = dec["vix"] - dec["vix3m"]
        need.append(f"VIX3M rises above spot VIX, closing a {gap:.2f} point gap "
                    f"({dec['vix3m']:.2f} vs {dec['vix']:.2f})")
    if dec["above"] and not dec["crossed"]:
        need.append(f"a new cross up through {entry_vix:.0f}; today is not one")
    if dec["over_limit"]:
        need.append(f"VIX falls back under the {limit:.0f} ceiling "
                    f"(now {dec['vix']:.2f})")
    return {"action": "NO ENTRY", "tone": "bad" if dec["cell"] == "inverted" else "flat",
            "note": ("This gate decides entries only. It never signals a sale, "
                     "because every exit rule tested made the worst case worse."),
            "next": [{"to": "ENTER", "when": w} for w in need]}


def chart_block(px: pd.DataFrame, cols, n: int, nd: int = 2):
    """Emit every chart series on one shared date axis.

    The tickers do not all print on the same days (VIX3M misses sessions VIX
    has, and vice versa), so taking each column's own last-n would hand the
    page series that look equal-length but start days apart. The chart pairs
    values across series, so they must share an index.
    """
    sub = px[list(cols)].dropna(how="all").tail(n)
    out = {}
    for c in cols:
        s = sub[c].ffill()
        out[c] = [{"d": d.strftime("%Y-%m-%d"), "v": round(float(v), nd)}
                  for d, v in s.items() if pd.notna(v)]
    return out


def main() -> int:
    now_et = eastern_now()
    print(f"refresh at {now_et:%Y-%m-%d %H:%M} ET")

    px = safe(fetch_prices, "prices")
    if px is None or px.empty:
        print("FATAL: no price data; leaving data.json untouched", file=sys.stderr)
        return 1

    fgd = safe(fetch_fear_greed, "fear & greed", None)
    rf = safe(fetch_dtb3, "DTB3", None)

    def last(t, n=1):
        s = px[t].dropna() if t in px else pd.Series(dtype=float)
        return float(s.iloc[-n]) if len(s) >= n else None

    vix, vix_prev = last("^VIX"), last("^VIX", 2)
    v3, v9 = last("^VIX3M"), last("^VIX9D")
    spy = last("SPY")
    spy_s = px["SPY"].dropna()
    sma200 = float(spy_s.rolling(200).mean().iloc[-1]) if len(spy_s) >= 200 else None
    sma50 = float(spy_s.rolling(50).mean().iloc[-1]) if len(spy_s) >= 50 else None
    vhist = px["^VIX"].dropna()
    # the gate compares today's close against the 10 sessions BEFORE it
    vix10h = float(vhist.iloc[-11:-1].max()) if len(vhist) > 11 else None
    # next session's window slides to include today's close
    vix10h_next = float(vhist.iloc[-10:].max()) if len(vhist) >= 10 else None

    svix_dec = svix_signals.decide(vix, vix_prev, v3)
    svix_lines = svix_signals.explain(svix_dec) if svix_dec else []

    fgv = fgd["value"] if fgd else None
    mode, ramp, episode, log = replay_mode(px, fgd["series"] if fgd else None)
    traded_month = next_week_expiry_month(now_et)
    lprs_dec = lprs_signals.decide(
        fgv, vix, vix10h, spy, sma200, current=mode, ramp=ramp,
        episode_seasonal=episode, traded_month=traded_month,
        **lprs_signals.V5_FLAGS) if fgv is not None else None

    anchor = px.index[-1]
    quotes = []
    for t in ["SPY", "SPXL", "SVIX", "SVXY", "UVIX", "VXX", "VIXY"]:
        c, p = last(t), last(t, 2)
        if c is None:
            continue
        lv = px[t].last_valid_index()
        quotes.append({"t": t, "px": round(c, 2),
                       "chg": round((c / p - 1) * 100, 2) if p else None,
                       "asof": lv.strftime("%Y-%m-%d") if lv is not None else None,
                       "stale": bool(lv is not None and lv < anchor)})

    data = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "market": market_state(now_et),
        "asof_bar": px.index[-1].strftime("%Y-%m-%d"),
        "vix": {"last": vix, "prev": vix_prev, "v3m": v3, "v9d": v9,
                "slope": round(v3 / vix - 1, 5) if vix and v3 else None,
                "near": round(v9 / vix - 1, 5) if vix and v9 else None,
                "high10": vix10h, "high10_next": vix10h_next},
        "spy": {"last": spy, "sma200": sma200, "sma50": sma50,
                "rel200": round(spy / sma200 - 1, 5) if spy and sma200 else None},
        "fg": fg_health(fgd, now_et),
        "rf": rf,
        "quotes": quotes,
        "svix": {
            "version": svix_signals.VERSION,
            "entry_vix": svix_signals.ENTRY_VIX,
            "risk_limit": svix_signals.RISK_LIMIT_VIX,
            "decision": svix_dec,
            "act": (svix_action(svix_dec, svix_signals.ENTRY_VIX,
                                svix_signals.RISK_LIMIT_VIX)
                    if svix_dec else None),
            "lines": [{"text": t, "tone": c} for t, c in svix_lines],
        },
        "lprs": {
            "version": lprs_signals.VERSION,
            "flags": lprs_signals.V5_FLAGS,
            "mode": mode,
            "ramp_pct": round(ramp * 100),
            "traded_month": traded_month,
            "decision": lprs_dec,
            "target_pct": (lprs_signals.allocation_target(lprs_dec, round(ramp * 100))
                           if lprs_dec else None),
            "act": (lprs_action(lprs_dec, vix, vix10h, spy, sma200, fgv,
                                vix10h_next)
                    if lprs_dec else None),
            "log": log,
        },
        "charts": {},
    }

    ch = chart_block(px, ["^VIX", "^VIX3M", "SPY", "SVIX"], 180)
    data["charts"] = {"vix": ch["^VIX"], "vix3m": ch["^VIX3M"],
                      "spy": ch["SPY"], "svix": ch["SVIX"]}

    OUT.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"wrote {OUT.name}: VIX {vix} slope "
          f"{data['vix']['slope']} | SVIX {svix_dec and svix_dec['state']} "
          f"| LPRS {mode} @ {data['lprs']['ramp_pct']}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
