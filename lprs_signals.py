"""Pure weekly LPRS decisions shared by research, the widget and the page."""
from math import isfinite

VERSION = "v5"
V5_FLAGS = dict(stab=True, bear=True, seasonal="loose", cash_window="hold")


def decide(fg, vix, vix10h, spy, sma200, current="CC", ramp=.20,
           episode_seasonal=False, traded_month=1, *, stab=True, bear=True,
           seasonal="loose", cash_window="hold", use_gray=True, exit_fg=None,
           use_fg=True):
    def valid(x):
        return x is not None and isfinite(float(x))

    if (use_fg and not valid(fg)) or not valid(vix):
        return None
    trigger = (not use_fg or fg <= 25) and vix >= 20
    seas = bool(seasonal) and traded_month in (4, 11) and (
        (vix >= 20) if not use_fg else
        (fg <= 45 and vix >= 15) if seasonal == "strict" else (fg <= 45 or vix >= 20))
    standard_cash = vix <= 12 and (not use_fg or fg >= 70)
    seasonal_cash = bool(seasonal) and traded_month in (2, 9) and cash_window == "greed" and fg >= 55
    nolever = bool(seasonal) and traded_month in (2, 9) and cash_window == "nolever"
    stabilized = not stab or (valid(vix10h) and vix < vix10h)
    bull = not bear or (valid(spy) and valid(sma200) and spy > sma200)
    entry_ok = ((trigger and stabilized and bull) or (seas and stabilized)) and not nolever
    any_trigger = trigger or seas
    cash_trigger = standard_cash or seasonal_cash
    reason = "income"
    gray_hold = False
    if any_trigger:
        mode = "SPXL" if entry_ok or current == "SPXL" else current
        reason = "trigger passed" if entry_ok else "gates failed; hold allocation"
    elif cash_trigger:
        mode, reason = "CASH", "cash trigger"
    elif use_gray and 15 <= vix <= 20:
        if seasonal and current == "SPXL" and episode_seasonal:
            mode, reason = "CC", "seasonal-only episode ended"
        else:
            mode, reason, gray_hold = current, "gray zone; hold allocation", True
    else:
        mode = "CC"
    if exit_fg is not None and current == "SPXL" and mode != "SPXL" and not cash_trigger and fg < exit_fg:
        mode, reason = "SPXL", "patient exit; hold allocation"
    entering = mode == "SPXL" and current != "SPXL"
    can_ramp = mode == "SPXL" and any_trigger and entry_ok
    if mode == "SPXL":
        next_ramp = .20 if entering else min(ramp + .02, .40) if can_ramp else ramp
        episode = bool(seas and not trigger) if entering else bool(episode_seasonal and not trigger)
    else:
        next_ramp, episode = .20, False
    held = mode == current and ((mode == "SPXL" and not can_ramp)
                               or gray_hold or (any_trigger and not entry_ok))
    return dict(mode=mode, ramp=next_ramp, entering=entering, can_ramp=can_ramp,
                held=held, episode_seasonal=episode, reason=reason,
                trigger=trigger, seasonal_trigger=seas, standard_cash=standard_cash,
                seasonal_cash=seasonal_cash, nolever=nolever, stabilized=stabilized,
                bull=bull, entry_ok=entry_ok, gray_hold=gray_hold)


def allocation_target(decision, current_percent):
    if decision["mode"] != "SPXL":
        return 0
    if decision["entering"]:
        return 20
    return min(current_percent + 2, 40) if decision["can_ramp"] else current_percent
