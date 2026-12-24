"""Turn the finished arms of a comparison into the numbers and plain sentences the screen shows.

The reading is deliberately cautious. A gap counts as real only when it is larger than
what a different draw of weather and breakdowns could produce: with several worlds that
means every world agrees on its direction, with one world it has to clear a fixed floor.
"""
from __future__ import annotations

from .catalog import POLICIES

# (key, label, unit, which direction is better, floor below which a one-world difference is called chance)
METRICS = [
    ("margin", "Margin", "$", "up", 6000.0),
    ("revenue", "Revenue", "$", "up", 6000.0),
    ("cost", "Operating cost", "$", "down", 6000.0),
    ("on_time_pct", "Delivered on time", "%", "up", 1.0),
    ("ftl_on_time_pct", "Truckloads on time", "%", "up", 1.5),
    ("ltl_on_time_pct", "LTL on time", "%", "up", 1.0),
    ("late", "Late deliveries", "", "down", 5.0),
    ("late_hours", "Hours late, all orders", "h", "down", 40.0),
    ("ftl_own", "Truckloads on our trucks", "", "up", 3.0),
    ("ftl_partner", "Handed to partner carriers", "", "down", 3.0),
    ("ftl_declined", "Truckloads turned down", "", "down", 2.0),
    ("spot_hauled", "Load-board loads hauled", "", "up", 3.0),
    ("tl_empty_pct", "Empty miles, truckload fleet", "%", "down", 1.5),
    ("empty_mi", "Empty miles, whole fleet", "mi", "down", 2500.0),
    ("co2_t", "CO2", "t", "down", 6.0),
    ("cost_fuel", "Fuel", "$", "down", 2500.0),
    ("cost_partner", "Paid to partner carriers", "$", "down", 3000.0),
    ("breakdowns", "Breakdowns", "", "down", 2.0),
    ("open_at_end", "Orders still open at the end", "", "down", 3.0),
]
FLOOR = {m[0]: m[4] for m in METRICS}


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _money(v: float) -> str:
    return ("-$" if v < 0 else "$") + f"{abs(v):,.0f}"


def real(diffs: list[float], key: str) -> bool:
    """Is this difference more than chance?"""
    m = _mean(diffs)
    if len(diffs) >= 2:
        return abs(m) >= FLOOR[key] * 0.4 and all(d * m > 0 for d in diffs)
    return abs(m) >= FLOOR[key]


def summarize(run: dict) -> dict:
    worlds = run["worlds"]
    arm = {(a["policy"], a["shocked"], a["world"]): a["metrics"] for a in run["arms"]}
    pols = run["policies"]
    keys = [m[0] for m in METRICS]

    def series(pol: str, shocked: bool, key: str) -> list[float]:
        return [float(arm[(pol, shocked, w)].get(key) or 0.0) for w in range(worlds)]

    cells, spread = {}, {}
    for p in pols:
        cells[p], spread[p] = {}, {}
        for name, shocked in (("normal", False), ("shock", True)):
            cells[p][name] = {k: round(_mean(series(p, shocked, k)), 2) for k in keys}
            spread[p][name] = {k: [min(series(p, shocked, k)), max(series(p, shocked, k))] for k in keys}

    # what the shock cost each rule (paired by world: same weather, same luck, only the shock differs)
    hit = {}
    for p in pols:
        hit[p] = {}
        for k in keys:
            d = [s - n for s, n in zip(series(p, True, k), series(p, False, k))]
            hit[p][k] = {"mean": round(_mean(d), 2), "min": round(min(d), 2), "max": round(max(d), 2), "real": real(d, k)}

    # what the optimizer is worth against each rule, in the normal fortnight and in the shocked one
    value = []
    for p in pols:
        if p == "optimizer":
            continue
        row = {"against": p, "label": POLICIES[p]["label"]}
        for name, shocked in (("normal", False), ("shock", True)):
            row[name] = {}
            for k in keys:
                d = [a - b for a, b in zip(series("optimizer", shocked, k), series(p, shocked, k))]
                row[name][k] = {"mean": round(_mean(d), 2), "min": round(min(d), 2), "max": round(max(d), 2), "real": real(d, k)}
        dd = [(series("optimizer", True, "margin")[w] - series(p, True, "margin")[w]) - (series("optimizer", False, "margin")[w] - series(p, False, "margin")[w])
              for w in range(worlds)]
        row["change"] = {"mean": round(_mean(dd), 2), "min": round(min(dd), 2), "max": round(max(dd), 2), "real": real(dd, "margin")}
        value.append(row)

    findings = _findings(run, cells, hit, value)
    daily = {p: {"normal": arm[(p, False, 0)].get("daily", []), "shock": arm[(p, True, 0)].get("daily", [])} for p in pols}
    causes = {p: {"normal": arm[(p, False, 0)].get("late_by_cause", {}), "shock": arm[(p, True, 0)].get("late_by_cause", {})} for p in pols}
    return {"metrics": [{"key": k, "label": lb, "unit": u, "better": b} for k, lb, u, b, _ in METRICS], "cells": cells, "spread": spread, "hit": hit,
            "value": value, "findings": findings, "headline": findings[0]["text"] if findings else "", "daily": daily, "late_causes": causes,
            "surge_loads": arm[("optimizer", True, 0)].get("surge_loads", 0)}


def _findings(run: dict, cells: dict, hit: dict, value: list[dict]) -> list[dict]:
    out = []
    worlds = run["worlds"]
    h = hit["optimizer"]
    m, ot = h["margin"], h["on_time_pct"]
    base = cells["optimizer"]["normal"]
    # 1. what the shock did, with the optimizer planning
    if not m["real"] and not ot["real"]:
        out.append({"tone": "neutral", "text": f"With the optimizer planning, this shock changed margin by {_money(m['mean'])} and on-time delivery by "
                    f"{ot['mean']:+.1f} points. Both are within what a different draw of weather and breakdowns would do, so the network absorbed it."})
    else:
        bits = []
        if m["real"]:
            pct = 100.0 * m["mean"] / base["margin"] if base["margin"] else 0.0
            bits.append(f"{'cost' if m['mean'] < 0 else 'added'} {_money(abs(m['mean']))} of margin ({pct:+.0f}%)")
        else:
            bits.append(f"left margin about where it was ({_money(m['mean'])}, within chance)")
        if ot["real"]:
            bits.append(f"{'took' if ot['mean'] < 0 else 'added'} {abs(ot['mean']):.1f} points {'off' if ot['mean'] < 0 else 'to'} on-time delivery")
        else:
            bits.append(f"left on-time delivery about where it was ({ot['mean']:+.1f} points, within chance)")
        out.append({"tone": "bad" if (m["real"] and m["mean"] < 0) or (ot["real"] and ot["mean"] < 0) else "good",
                    "text": "With the optimizer planning, the shock " + " and ".join(bits) + "."})
    # 2. the optimizer against each rule
    for v in value:
        n, s, ch = v["normal"]["margin"], v["shock"]["margin"], v["change"]
        name = v["label"].lower()
        text = (f"Against the {name}: the optimizer made {_money(n['mean'])} more margin in the normal fortnight and {_money(s['mean'])} more with the shock."
                if n["mean"] >= 0 and s["mean"] >= 0 else
                f"Against the {name}: the optimizer's margin was {_money(n['mean'])} {'ahead' if n['mean'] >= 0 else 'behind'} in the normal fortnight and "
                f"{_money(abs(s['mean']))} {'ahead' if s['mean'] >= 0 else 'behind'} with the shock.")
        if not ch["real"]:
            text += (f" The gap moved by {_money(ch['mean'])}, which is within chance: the shock hurts both about equally, and better planning does not undo it.")
            tone = "neutral"
        elif ch["mean"] > 0:
            text += f" The gap widened by {_money(ch['mean'])}: the optimizer is worth more when this goes wrong."
            tone = "good"
        else:
            text += f" The gap narrowed by {_money(abs(ch['mean']))}: the shock takes away some of what the optimizer normally gains."
            tone = "warn"
        if s["real"] and s["mean"] < 0:
            text += " In the shocked fortnight the simple rule came out ahead on margin."
            tone = "warn"
        so = v["shock"]["on_time_pct"]
        if so["real"]:
            text += f" On-time delivery with the shock was {abs(so['mean']):.1f} points {'better' if so['mean'] > 0 else 'worse'} under the optimizer."
            if so["mean"] < 0:
                tone = "warn"
        else:
            text += " On-time delivery with the shock was the same within chance."
        out.append({"tone": tone, "text": text})
    # 3. how far to trust it
    if worlds == 1:
        out.append({"tone": "neutral", "text": "This is one fortnight of weather, traffic and breakdowns. Margin gaps under about $6,000 and service gaps under about "
                    "one point are treated as chance. Run three worlds to see how much the answer moves."})
    else:
        out.append({"tone": "neutral", "text": f"Each figure is the average of {worlds} worlds: the same orders and fleet under {worlds} different draws of weather, traffic "
                    "and breakdowns. A gap is called real only when every world agrees on its direction."})
    if int(run.get("days") or 14) != 14:  # a shorter or longer replay is not a fortnight
        for f in out:
            f["text"] = f["text"].replace("fortnight", "run")
    return out
