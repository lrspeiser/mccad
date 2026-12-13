"""Two rigid spheres on the pitched tray. Separate the gate test from conveyor performance."""

from math import atan, sqrt

from .packages import save


def trial(root, flow):
    import mujoco as mj

    rear, front = [flow["paths"][k]["start"] for k in ["rear-seat", "front-seat"]]
    r = flow["ball_mm"] / 2000
    slope = (rear[2] - front[2]) / (front[1] - rear[1])
    c = sqrt(1 + slope**2)
    a, b = -0.297, 0.096

    def height(y):
        return rear[2] / 1000 - slope * (y - rear[1] / 1000) - r * c

    observations = []
    for mu in [0.25, 0.55, 0.85]:
        for roll in [0.0005, 0.004, 0.010]:
            for gate in [True, False]:
                wall = (
                    f'<geom type="box" size=".085 .0015 .0435" pos="-.211 .0245 {height(0.023) + 0.0436}"/>'
                    if gate
                    else ""
                )
                balls = "".join(
                    f'<body pos="{x / 1000} {y / 1000} {z / 1000}"><freejoint/><geom type="sphere" size="{r}" mass=".215"/></body>'
                    for x, y, z in [rear, front]
                )
                xml = f"""<mujoco><compiler angle="radian"/><option timestep=".001" cone="elliptic" gravity="0 0 -9.81"/>
                <default><geom condim="6" friction="{mu} .001 {roll}" solref=".005 1"/></default>
                <worldbody><geom type="box" pos="-.211 {(a + b) / 2} {height((a + b) / 2) - 0.0015 * c}" euler="{-atan(slope)} 0 0" size=".085 {(b - a) * c / 2} .0015"/>
                {wall}{balls}</worldbody></mujoco>"""
                if mu == 0.55 and roll == 0.004:
                    (root / ("closed.xml" if gate else "open.xml")).write_text(xml)
                m = mj.MjModel.from_xml_string(xml)
                d = mj.MjData(m)
                crossed = [None, None]
                for i in range(1800):
                    mj.mj_step(m, d)
                    for j in range(2):
                        if d.qpos[j * 7 + 1] >= b and crossed[j] is None:
                            crossed[j] = round(d.time, 3)
                    if all(crossed):
                        break
                observations.append(
                    {"gate_closed": gate, "sliding": mu, "rolling_m": roll, "exit_s": crossed}
                )
    report = {
        "trials": observations,
        "open_both_exited": sum(all(r["exit_s"]) and not r["gate_closed"] for r in observations),
        "closed_both_retained": sum(
            not any(r["exit_s"]) and r["gate_closed"] for r in observations
        ),
        "mujoco": mj.__version__,
        "limits": "Rigid 215 g spheres released from rest on the CAD slope. Nine assumed friction pairs, 1.8 s cutoff. Exit when center passes lip. Gate installed or absent throughout. No side impacts, active gate, loading, foam compliance, hopper crowding, transfer or throughput.",
    }
    save(root, "tray-motion.json", report)
    return report


def compare(root, flow):
    from copy import deepcopy

    cases = []
    for slope in (0.11, 0.14, 0.16, 0.21, 0.18):
        test = deepcopy(flow)
        for key in ["rear-seat", "front-seat"]:
            p = test["paths"][key]["start"]
            p[2] = 355 + slope * (62 - p[1]) + flow["ball_mm"] / 2 * sqrt(1 + slope * slope)
        r = trial(root, test)
        cases.append(
            {
                "grade": slope,
                "highest_ball_mm": test["paths"]["rear-seat"]["start"][2] + test["ball_mm"] / 2,
                **r,
            }
        )
    result = {
        "cases": cases,
        "selected_grade": 0.18,
        "criterion": "Lowest tested rise emptying both balls in all nine open runs within 1.5 s. Confirm on real foam. Only the selected tray is in final CAD.",
    }
    passed = [
        r["grade"]
        for r in cases
        if all(
            all(t is not None and t <= 1.5 for t in row["exit_s"])
            for row in r["trials"]
            if not row["gate_closed"]
        )
        and r["closed_both_retained"] == 9
    ]
    result["criterion_met"] = bool(passed) and min(passed) == result["selected_grade"]
    save(root, "slope-comparison.json", result)
    return result
