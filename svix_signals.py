"""Pure SVIX carry-entry decisions shared by research and the widget.

The rule comes from a 2011-2026 study of 4-week (20 session) SVIX returns
measured from fresh VIX threshold crosses, using actual SVIX from its
2022-03 inception and a fitted -1x VIXY proxy (slope 0.958, R2 0.987) for
the years before it.

What the study supports:

  * The futures curve is the gate that matters.  Requiring VIX3M above spot
    VIX at the cross roughly doubles mean/sd and cuts the worst case from
    -77.3% to -21.8%.  It is the only cell in the search that survives a
    multiple-testing penalty (Welch p=0.006, Bonferroni p=0.086 across the
    14 cells tested).  An inverted curve is a measured refusal.

  * Sweeping the cross threshold in steps of 5, risk-adjusted return rises
    with the level.  25 and 30 are a plateau, so the rule enters at 25.

What the study does NOT support, and why RISK_LIMIT_VIX is not a finding:

  An earlier cut of this work reported a cliff above VIX 35, where every
  cross averaged -1.79%.  That was an artifact of overlapping windows.  The
  22 crosses above 35 are only 12 independent episodes, and 2020-02-27
  through 2020-03-05 contributed three near-identical observations of one
  catastrophe (-68.6%, -65.0%, -62.2%) while 2011 contributed five
  overlapping negatives.  Counted per episode the same set averages +8.53%
  with 67% positive, and excluding 2020 alone turns the raw figure positive.

  Conditioning on the curve removes the cliff entirely.  Across contango
  days, mean/sd rises monotonically with the VIX level: 0.180 in [15,20),
  0.361 in [20,25), 0.408 in [25,30), 0.728 in [30,35) and 0.680 above 35.
  A joint regression with HAC errors at 20 lags puts the VIX level
  coefficient at +0.00452, t=+2.93, so a higher level predicts a better
  forward month, not a worse one.  The cliff appeared only because the two
  gates are collinear: the curve is in contango on 97.5% of days in
  [15,20) but just 9.7% of days above 35, so the unconditional 35-plus
  bucket was very nearly a pure sample of the inverted-curve state.

  RISK_LIMIT_VIX is therefore kept as a declared risk limit, not a measured
  effect.  The justification is structural rather than statistical: a -1x
  short vol fund at VIX 35 is the configuration that cost SVXY 83% in a
  single day in February 2018 and terminated XIV outright.  The nine
  contango days above 35 in the sample averaged +7.51% with 89% positive,
  but they span two episodes inside the mid-2020 recovery, which is one
  regime rather than a sample.  The limit refuses that cell on structure
  while reporting honestly that the evidence does not back the refusal.

Nothing here is stateful.  The verdict is derived from live inputs only, so
it reports the environment rather than tracking a position.
"""
from math import isfinite

VERSION = "v2"

ENTRY_VIX      = 25.0   # cross level; 25-30 is a plateau, 25 fires more often
RISK_LIMIT_VIX = 35.0   # declared limit, NOT a measured effect: see above

# Measured 4-week SVIX outcomes, blended series 2011-2026.  Kept here so the
# widget tooltip quotes the study rather than re-deriving it.  "limit" holds
# what the data says about the cell the risk limit refuses, which is why its
# numbers are favourable: the refusal is structural, not statistical.
STATS = {
    "entry":    dict(n=37, mean=.1162, median=.1501, pos=.70, worst=-.218,
                     sharpe=.630, p=.006, p_adj=.086),
    "inverted": dict(n=26, mean=.0222, median=.0726, pos=.54, worst=-.773,
                     sharpe=.075),
    "limit":    dict(n=9, mean=.0751, median=.0562, pos=.89, worst=-.169,
                     sharpe=.680, episodes=2),
    "bench":    dict(n=3963, mean=.0277, median=.0489, pos=.64, worst=-.867,
                     sharpe=.163),
}


def decide(vix, vix_prev, vix3m):
    """Classify today's short-vol carry environment.

    vix       live spot VIX
    vix_prev  prior session's VIX close, used to detect a fresh cross
    vix3m     3-month VIX, the curve proxy (above spot means contango)

    Returns a dict, or None when an input is missing.  ``state`` is one of
    ENTRY, ARMED, AVOID or WAIT; ``dot`` is a widget palette key.

    The inverted-curve refusal is checked before the risk limit so that the
    measured reason is the one reported whenever it applies.  The limit then
    only surfaces for a high-VIX reading whose curve is still paying, which
    is the one case where it does independent work.
    """
    def valid(x):
        return x is not None and isfinite(float(x))

    if not valid(vix) or not valid(vix3m):
        return None
    vix, vix3m = float(vix), float(vix3m)
    slope = vix3m / vix - 1 if vix else 0.0
    contango = vix3m > vix
    crossed = valid(vix_prev) and float(vix_prev) < ENTRY_VIX <= vix
    above = vix >= ENTRY_VIX
    over_limit = vix >= RISK_LIMIT_VIX

    if above and not contango:
        state, dot, cell = "AVOID", "RED", "inverted"
        reason = "curve inverted; carry is negative"
    elif over_limit:
        state, dot, cell = "AVOID", "AMBER", "limit"
        reason = f"VIX {vix:.1f} is past your {RISK_LIMIT_VIX:.0f} risk limit"
    elif above and crossed:
        state, dot, cell = "ENTRY", "GREEN", "entry"
        reason = "fresh cross with the curve in contango"
    elif above:
        state, dot, cell = "ARMED", "AMBER", "entry"
        reason = "contango holds but the cross day has passed"
    else:
        state, dot, cell = "WAIT", "FLAT", "bench"
        reason = f"VIX {vix:.1f} below the {ENTRY_VIX:.0f} trigger"

    return dict(state=state, dot=dot, cell=cell, reason=reason,
                vix=round(vix, 2), vix3m=round(vix3m, 2),
                vix_prev=round(float(vix_prev), 2) if valid(vix_prev) else None,
                slope=slope, contango=contango, crossed=crossed,
                above=above, over_limit=over_limit,
                stats=STATS[cell])


def explain(dec):
    """Gate-by-gate lines for a decision tooltip: (text, palette_key)."""
    if not dec:
        return []
    OK, NO = "✓", "✗"
    s = dec["stats"]
    prev = f"{dec['vix_prev']:.1f}" if dec["vix_prev"] is not None else "n/a"
    lines = [
        (f"{OK if dec['above'] else NO}  Trigger  VIX ≥ {ENTRY_VIX:.0f}"
         f"   ({prev} → {dec['vix']:.1f})",
         "GREEN" if dec["above"] else "DIM"),
        (f"{OK if dec['crossed'] else NO}  Fresh    the cross happened today",
         "GREEN" if dec["crossed"] else "DIM"),
        (f"{OK if dec['contango'] else NO}  Curve    VIX3M above spot"
         f"   ({dec['vix3m']:.1f} vs {dec['vix']:.1f}, {dec['slope']*100:+.1f}%)",
         "GREEN" if dec["contango"] else "RED"),
        (f"{NO if dec['over_limit'] else OK}  Limit    your ceiling,"
         f" VIX below {RISK_LIMIT_VIX:.0f}   ({dec['vix']:.1f})",
         "AMBER" if dec["over_limit"] else "GREEN"),
    ]
    if dec["cell"] == "limit":
        lines.append(
            (f"Your call, not a measured effect: this cell ran mean"
             f" {s['mean']*100:+.1f}% · {s['pos']*100:.0f}% positive"
             f" · worst {s['worst']*100:+.1f}%", "DIM"))
        lines.append(
            (f"but on n={s['n']} days across {s['episodes']} episodes in one"
             f" regime — too thin to override the structure", "DIM"))
    elif dec["cell"] == "bench":
        e = STATS["entry"]
        lines.append(
            (f"Waiting on a cell worth n={e['n']}: mean {e['mean']*100:+.1f}%"
             f" · {e['pos']*100:.0f}% positive"
             f" · worst {e['worst']*100:+.1f}%"
             f" · mean/sd {e['sharpe']:.2f}", "DIM"))
        lines.append(
            (f"Any random day instead: mean {s['mean']*100:+.1f}%"
             f" · {s['pos']*100:.0f}% positive"
             f" · mean/sd {s['sharpe']:.2f}", "DIM"))
    else:
        lines.append(
            (f"Matched cell, n={s['n']}: mean {s['mean']*100:+.1f}%"
             f" · median {s['median']*100:+.1f}%"
             f" · {s['pos']*100:.0f}% positive"
             f" · worst {s['worst']*100:+.1f}%", "DIM"))
        lines.append(
            (f"mean/sd {s['sharpe']:.2f} against"
             f" {STATS['bench']['sharpe']:.2f} for any random day", "DIM"))
    return lines
