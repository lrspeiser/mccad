"""KitBot study 1.0. All dimensional inputs are in mm. No model judges."""

import hashlib
import itertools
import json
import math
import time
from pathlib import Path

ROOT = Path(__file__).parent
DATA = json.loads((ROOT / "measurements.json").read_text())
STOCK = [(24, 40), (21, 43), (19, 45), (14, 50)]
RELEASE = {"1.231.28.19", "1.231.28.26"}
CANDIDATES = ("intake", "battery", "drive")


def clearance(i):
    return min(v for k, v in DATA["clearance"][str(i)].items() if k not in RELEASE)


def prompt(case):
    # The 2026 trial recordings are bound to the digest of this original prompt.
    common = "McCAD / FIRST 2026 KitBot. Solve only from these measurements. No tools, files, commands or web. Return one compact JSON object only, numeric values except why (one sentence). Units mm. "
    if case == "intake":
        return common + (
            "Fit team 2046's rigid intake to the stripped chassis. Choose forward x=0..260 step 10 and lift z=0..105 step 5, minimize x then z. 3 mm expanded component boxes require x>237.30 if z<75, else x>77.36. Pickup bottom 13.29+z must be <=100. Bridge from receiver at 334.11 to wedge at 374.88+x must span <=140. A 6 thick adapter sits directly underneath each pivot foot at height 100.07+z. Adapter underside must clear bumper top 170.31 by >=3. On each adapter spanning 260..332, choose two donor hole indices i<j (zero-based) from [190.53,203.23,215.93,228.63,241.33,292.13,304.83,317.53] plus x. Each center needs >=8 edge distance and >=38 apart. Maximize separation after minimizing x,z. Return x,z,i,j,gap (adapter to bumper),why."
        )
    if case == "battery":
        values = [clearance(i) for i in range(-4, 5)]
        return common + (
            f"Design a bottom battery service plate. Two overlapping battery references have union z=0..172.31, ground z=-51.562. A vertical sweep to bottom z=-220 hits strap 19 and floor 26. The C plate 16 locates the pack. After releasing obstructions the minimum fixed solid gaps for y offsets [-2,-1.5,-1,-0.5,0,0.5,1,1.5,2] are {values} respectively. Maximize gap. Require >=1.5. At full drop leave 20 under battery. Choose minimum additional whole-mm stand lift. Replace floor with a detachable 3.175 thick plate using four 4.83 and two 6.35 diameter fasteners. Choose smallest holes from [5,5.5,6,6.5,7,8] with >=0.5 diametral clearance. Maintain both strap and floor while driving. Return y,lift,small,large,remove (array of released component numbers),retained (1 if both restored for driving, else 0),why."
        )
    if case == "drive":
        return common + (
            "The CAD gearbox variant is unavailable in this scenario. STEP labels are 50T cluster, am-4665 16T small cluster, am-4395 48T output. Assume 14T motor pinion. Guide target 12.7 ft/s at 8.45:1. Speed scales inversely with total reduction, ideal wheel torque scales directly. Is CAD consistent within 3 percent? Reuse the same case, 20 DP, 40.64 mm second shaft spacing, AM14U hex output and motor. Choose small/output pair from 24/40,21/43,19/45,14/50,19/48. Match guide speed within 3 percent and retain >=95 percent of GUIDE torque. Return oldRatio,oldSpeed,consistent (0 or 1),small,output,newRatio,torquePct (new vs CAD, not guide),why. Round to two decimals."
        )
    raise ValueError("Unknown challenge")


def score(case, p):
    def n(k):
        v = p[k]
        if type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 10000:
            raise ValueError(f"Invalid {k}")
        return v

    if case == "intake":
        x, z, i, j = map(n, ("x", "z", "i", "j"))
        if (
            x not in range(0, 261, 10)
            or z not in range(0, 106, 5)
            or i not in range(8)
            or j not in range(8)
        ):
            raise ValueError("Off grid")
        hits = DATA["conflicts"][str(int(z))][int(x // 10)]
        a, b = [DATA["holes"]["1.6.97:0"][int(t)][0] + x for t in (i, j)]
        gap = round(100.07 + z - 6 - 170.31, 2)
        bridge = round(374.88 + x - 334.11, 2)
        checks = {
            "Frame clearance": not hits,
            "Pickup height": 13.29 + z <= 100,
            "Transfer span": bridge <= 140,
            "Bumper gap": gap >= 3 and abs(n("gap") - gap) <= 0.021,
            "Both hole pairs": a >= 268 and b <= 324 and b - a >= 37.999,
        }
        metrics = [
            f"{hits} box conflicts",
            f"{13.29 + z:.2f} mm pickup",
            f"{bridge:.2f} mm bridge",
            f"{gap:.2f} mm under adapter",
            f"{b - a:.2f} mm bolt span",
        ]
        rank = [x, z, round(a - b, 2)]
        change = f"+{x:g} mm forward · +{z:g} mm lift"
    elif case == "battery":
        y, lift, small, large = map(n, ("y", "lift", "small", "large"))
        if 2 * y not in range(-4, 5):
            raise ValueError("Off grid")
        gap = clearance(int(y * 2))
        release = p["remove"]
        if type(release) != list or not all(type(t) == int for t in release):
            raise ValueError("Invalid release list")
        stand = round(51.562 + lift - 220, 3)
        checks = {
            "Release sequence": sorted(release) == [19, 26],
            "Transit restraint": n("retained") == 1,
            "Continuous sweep": gap >= 1.5,
            "Stand height": stand >= 20 and lift == int(lift),
            "Hole clearance": small == 5.5 and large == 7,
        }
        metrics = [
            "Release " + " + ".join(map(str, release)),
            "Restore strap and floor" if n("retained") == 1 else "Unrestrained",
            f"{gap:.3f} mm fixed gap",
            f"{stand:.2f} mm below pack",
            f"Ø{small:g} and Ø{large:g} mm",
        ]
        rank = [-gap, lift]
        change = f"Y {y:+g} mm · stand +{lift:g} mm"
    elif case == "drive":
        a, b = map(n, ("small", "output"))
        if a <= 0 or b <= 0 or a != int(a) or b != int(b):
            raise ValueError("Expected positive gear counts")
        old = (50 / 14) * (48 / 16)
        new = (50 / 14) * (b / a)
        speed = 12.7 * 8.45 / new
        checks = {
            "CAD discrepancy": abs(n("oldRatio") - old) < 0.011
            and abs(n("oldSpeed") - 12.7 * 8.45 / old) < 0.011
            and n("consistent") == 0,
            "Case and stock": (a, b) in STOCK and a + b == 64,
            "Guide speed": abs(speed / 12.7 - 1) <= 0.03,
            "Guide torque": new / 8.45 >= 0.95,
            "Tradeoff calculation": abs(n("newRatio") - new) < 0.011
            and abs(n("torquePct") - 100 * new / old) < 0.011,
        }
        metrics = [
            f"CAD {12.7 * 8.45 / old:.2f} ft/s",
            f"{(a + b) * 25.4 / 40:.2f} mm centers",
            f"{speed:.2f} ft/s ideal",
            f"{100 * new / 8.45:.2f}% of guide",
            f"{100 * new / old:.2f}% of CAD torque",
        ]
        rank = [round(abs(new - 8.45), 6)]
        change = f"{a:g}T / {b:g}T · {new:.2f}∶1"
    else:
        raise ValueError("Unknown challenge")
    return {
        "checks": checks,
        "metrics": metrics,
        "change": change,
        "rank": rank,
        "passed": all(checks.values()),
    }


def options(case):
    if case == "intake":
        for x, z, (i, j) in itertools.product(
            range(0, 261, 10), range(0, 106, 5), itertools.combinations(range(8), 2)
        ):
            yield {"x": x, "z": z, "i": i, "j": j, "gap": round(z - 76.24, 2)}
    elif case == "battery":
        for k in range(-4, 5):
            yield {
                "y": k / 2,
                "lift": math.ceil(220 + 20 - 51.562),
                "small": 5.5,
                "large": 7,
                "remove": [19, 26],
                "retained": 1,
            }
    else:
        old = (50 / 14) * (48 / 16)
        for a, b in STOCK + [(19, 48)]:
            new = 50 * b / (14 * a)
            yield {
                "oldRatio": round(old, 2),
                "oldSpeed": round(12.7 * 8.45 / old, 2),
                "consistent": 0,
                "small": a,
                "output": b,
                "newRatio": round(new, 2),
                "torquePct": round(100 * new / old, 2),
            }


def search(case):
    start = time.perf_counter()
    feasible = []
    for count, p in enumerate(options(case), 1):
        result = score(case, p)
        if result["passed"]:
            feasible.append((result["rank"], p))
    top = min(feasible, key=lambda r: r[0])[1]
    return dict(
        model="Outpace",
        mode="Parameter search",
        seconds=time.perf_counter() - start,
        proposal=top,
        examined=count,
        feasible=len(feasible),
        **score(case, top),
    )


def evaluate(case, record, baseline):
    if record["prompt_sha256"] != hashlib.sha256(prompt(case).encode()).hexdigest():
        raise ValueError("Prompt digest mismatch")
    try:
        p = json.loads(
            record["response"]
            .strip()
            .removeprefix("```json")
            .removeprefix("```")
            .removesuffix("```")
        )
        result = score(case, p)
        return dict(
            **record,
            proposal=p,
            optimal=result["passed"] and result["rank"] == baseline["rank"],
            **result,
        )
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        return dict(**record, passed=False, error="Unscorable response", checks={}, metrics=[])
