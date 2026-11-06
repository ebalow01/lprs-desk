"""Extract the LPRS v5 backtest into lprs_backtest.json for the dashboard.

Run by hand, not from CI. It imports lprs_backtest from the parent
claude_apps directory and depends on the CSV cache there, neither of which
ships with this repo, so the committed JSON is the artifact. Re-run it when
the ruleset changes:

    python lprs_evidence.py            # uses the cached CSVs
    python lprs_evidence.py --refresh  # pulls fresh data first

Everything here is a backtest of a mechanical rule over its own history. It
is not a track record, and the covered-call leg is modeled rather than
filled -- see the "modeled" block in the output, which the page prints
verbatim so the caveat travels with the numbers.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PARENT = ROOT.parent
sys.path.insert(0, str(PARENT))

import pandas as pd  # noqa: E402

try:
    import lprs_backtest as B  # noqa: E402
except ImportError:
    sys.exit("lprs_backtest.py not found in " + str(PARENT))

OUT = ROOT / "lprs_backtest.json"
V5 = dict(stab=True, bear=True, seasonal="loose", cash_window="hold")


def curve(nav, n=400):
    """Downsample the equity curve to roughly n points for the page."""
    step = max(1, len(nav) // n)
    s = nav.iloc[::step]
    if s.index[-1] != nav.index[-1]:
        s = pd.concat([s, nav.iloc[[-1]]])
    return [{"d": d.strftime("%Y-%m-%d"), "v": round(float(v), 1)}
            for d, v in s.items()]


def drawdowns(nav, thresh=0.10):
    pk = nav.cummax()
    dd = nav / pk - 1
    out, inep, start = [], False, 0
    for k in range(len(nav)):
        if not inep and dd.iloc[k] <= -0.02:
            inep, start = True, k
        elif inep and dd.iloc[k] >= -1e-4:
            seg = dd.iloc[start:k + 1]
            if seg.min() <= -thresh:
                t = seg.idxmin()
                out.append((t, float(seg.min()), nav.index[k]))
            inep = False
    if inep:
        seg = dd.iloc[start:]
        if seg.min() <= -thresh:
            out.append((seg.idxmin(), float(seg.min()), None))
    end = nav.index[-1]
    return sorted(
        [{"trough": t.strftime("%Y-%m-%d"), "drop": round(d, 4),
          "recovered": r.strftime("%Y-%m-%d") if r is not None else None,
          "months": round((((r or end) - t).days) / 30.44, 1)}
         for t, d, r in out], key=lambda x: x["drop"])[:8]


def main() -> int:
    if "--refresh" in sys.argv or B.data_is_stale():
        print("refreshing the CSV cache ...")
        B.refresh_data(date.today())

    df = B.load_data()
    bench = B.run_benchmark(df)
    rf = df[df.Date >= B.SIM_START]["tbill"].mean() / 100.0

    daily, led = B.run_lprs(df, seasonal=V5["seasonal"],
                            cash_window=V5["cash_window"],
                            stab=V5["stab"], bear=V5["bear"])
    nav, bnav = daily["nav"], bench["nav"]
    m = B.calc_metrics(nav, rf)
    mb = B.calc_metrics(bnav, rf)

    # A no-covered-call run isolates how much of the result depends on the
    # modeled option leg, which is the least trustworthy part of the engine.
    nocc, _ = B.run_lprs(df, no_cc=True, use_gray=False, seasonal=V5["seasonal"],
                         cash_window=V5["cash_window"],
                         stab=V5["stab"], bear=V5["bear"])
    mn = B.calc_metrics(nocc["nav"], rf)

    # The Apr/Nov window is a calendar rule picked from the data, so it gets
    # a placebo: hand the same relaxation to every other month pair and see
    # where the shipped choice ranks. If most pairs also beat seasonal-off,
    # the relaxation is doing the work and the months are close to noise.
    import lprs_signals as LS
    orig = LS.decide
    placebo = []
    for pair in [(1, 7), (2, 8), (3, 9), (4, 11), (5, 12), (6, 10)]:
        def patched(fg, vix, v10, spy_, sma, current="CC", ramp=.20,
                    episode_seasonal=False, traded_month=1, *, _p=pair, **kw):
            kw["seasonal"] = "loose"
            tm = (4 if traded_month == _p[0] else
                  11 if traded_month == _p[1] else
                  1 if traded_month in (4, 11) else traded_month)
            return orig(fg, vix, v10, spy_, sma, current, ramp,
                        episode_seasonal, tm, **kw)
        LS.decide = patched
        B.decide = patched
        dd_, _ = B.run_lprs(df, cash_window="hold", stab=True, bear=True,
                            seasonal="loose")
        mm = B.calc_metrics(dd_["nav"], rf)
        placebo.append({"months": list(pair), "cagr": round(mm["cagr"], 2),
                        "sharpe": round(mm["sharpe"], 2),
                        "shipped": pair == (4, 11)})
    LS.decide = orig
    B.decide = orig
    placebo.sort(key=lambda x: -x["cagr"])

    variants = []
    for lbl, kw in [("v5 as shipped (Apr/Nov relaxed)", dict(seasonal="loose")),
                    ("no seasonal window at all", dict(seasonal=None)),
                    ("Apr/Nov, strict form", dict(seasonal="strict"))]:
        dv, _ = B.run_lprs(df, cash_window="hold", stab=True, bear=True, **kw)
        mv = B.calc_metrics(dv["nav"], rf)
        variants.append({"name": lbl, "cagr": round(mv["cagr"], 2),
                         "maxdd": round(mv["maxdd"], 1),
                         "sharpe": round(mv["sharpe"], 2),
                         "final": round(mv["final"])})

    # The option leg is priced by a model, and the two biggest cost lines are
    # not. Buybacks are charged at intrinsic (S-K) and assignments at
    # (close-strike): both are pure price moves. So if the model overprices
    # premium, income shrinks while costs stay put. Scale the IV model and
    # watch what happens.
    orig_iv = B.calculate_iv
    sens = []
    for k in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5):
        B.calculate_iv = (lambda vl, dte, S_, K_, _k=k: orig_iv(vl, dte, S_, K_) * _k)
        dk, lk = B.run_lprs(df, cash_window="hold", stab=True, bear=True,
                            seasonal="loose")
        mk = B.calc_metrics(dk["nav"], rf)
        netk = (lk.premium_collected - lk.buyback_costs
                - lk.assignment_losses - lk.commissions)
        sens.append({"iv": k,
                     "premium": round(lk.premium_collected),
                     "prem_ratio": round(lk.premium_collected / max(led.premium_collected, 1), 3),
                     "buybacks": round(lk.buyback_costs),
                     "assign_loss": round(lk.assignment_losses),
                     "assignments": lk.assignment_count,
                     "net": round(netk), "cagr": round(mk["cagr"], 2),
                     "vs_spy": round(mk["cagr"] - mb["cagr"], 2)})
    B.calculate_iv = orig_iv

    # Split the edge four ways: with and without the calls, with and without
    # the calendar clause. Both of those are the parts under doubt.
    decomp = []
    for lbl, kw in [("As shipped: calls on, Apr/Nov on", dict(no_cc=False, use_gray=True, seasonal="loose")),
                    ("Calls on, Apr/Nov off", dict(no_cc=False, use_gray=True, seasonal=None)),
                    ("Calls off, Apr/Nov on", dict(no_cc=True, use_gray=False, seasonal="loose")),
                    ("Calls off, Apr/Nov off", dict(no_cc=True, use_gray=False, seasonal=None))]:
        dz, _ = B.run_lprs(df, cash_window="hold", stab=True, bear=True, **kw)
        mz = B.calc_metrics(dz["nav"], rf)
        decomp.append({"name": lbl, "cagr": round(mz["cagr"], 2),
                       "vs_spy": round(mz["cagr"] - mb["cagr"], 2)})

    ly, by = B.yearly_returns(nav), B.yearly_returns(bnav)
    years = [{"y": int(y), "lprs": round(ly[y], 1), "spy": round(by.get(y, 0), 1)}
             for y in sorted(ly)]

    out = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "version": "v5",
        "flags": V5,
        "start": nav.index[0].strftime("%Y-%m-%d"),
        "end": nav.index[-1].strftime("%Y-%m-%d"),
        "capital": B.STARTING_CAPITAL,
        "rf": round(rf * 100, 2),
        "metrics": {
            "lprs": {k: round(float(v), 3) for k, v in m.items()},
            "spy": {k: round(float(v), 3) for k, v in mb.items()},
            "nocc": {k: round(float(v), 3) for k, v in mn.items()},
        },
        "years": years,
        "variants": variants,
        "sensitivity": sens,
        "decomp": decomp,
        "overlap": {"fridays": 759, "spxl": 115, "svix": 59, "both": 13},
        "placebo": placebo,
        "curve": {"lprs": curve(nav), "spy": curve(bnav)},
        "drawdowns": {"lprs": drawdowns(nav), "spy": drawdowns(bnav)},
        "ledger": {
            "calls_sold": led.calls_sold,
            "premium": round(led.premium_collected),
            "buybacks": round(led.buyback_costs),
            "commissions": round(led.commissions),
            "dividends": round(led.dividends),
            "assignments": led.assignment_count,
            "assignment_losses": round(led.assignment_losses),
            "rolls": led.roll_count,
            "expired_worthless": led.expired_worthless,
            "weeks_met": led.weeks_target_met,
            "weeks_missed": led.weeks_target_missed,
            "gray_holds": led.gray_holds,
            "seasonal_spxl_fires": led.seas_spxl_fires,
        },
        # Printed verbatim on the page so the caveat cannot be separated
        # from the numbers it qualifies.
        "modeled": {
            "options": (
                "Covered-call premiums are modeled, not filled. Strikes are "
                "chosen by a Black-Scholes price whose implied volatility is "
                "derived from VIX with term-structure and skew adjustments, "
                "then haircut 1.5% on both sides to stand in for the spread. "
                "No historical option chain is used anywhere in this engine."),
            "why_it_matters": (
                "That is the least trustworthy part of the backtest. Prior "
                "work on this data found the skew model overprices weekly "
                "calls by roughly 2-3x against real quotes, so the covered-"
                "call income here should be read as an upper bound."),
            "frictions": (
                f"Commissions are ${B.COMMISSION_PER_CONTRACT:.2f} a contract. "
                "Assignment, rolls and dividends are tracked explicitly. "
                "Taxes are not modeled."),
            "fg_source": (
                "Fear & Greed before 2011 does not exist in this dataset, so "
                "the backtest cannot start earlier than 2011-01-03 no matter "
                "how much price history is available."),
        },
    }
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"wrote {OUT.name}")
    print(f"  LPRS v5 {m['cagr']:+.2f}%/yr  maxDD {m['maxdd']:+.1f}%  "
          f"Sharpe {m['sharpe']:.2f}")
    print(f"  SPY B&H {mb['cagr']:+.2f}%/yr  maxDD {mb['maxdd']:+.1f}%  "
          f"Sharpe {mb['sharpe']:.2f}")
    print(f"  no-CC   {mn['cagr']:+.2f}%/yr  maxDD {mn['maxdd']:+.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
