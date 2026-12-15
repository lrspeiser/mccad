"""Purchasing and connector planning. Price observations are not purchase orders."""

import itertools
from math import ceil

from .outfit import equipment
from .packages import save
from .swerve import axes
from .swerve_stock import BASE, catalog, row, tubes, write_csv

AM = "https://andymark.com/products/"
REV = "https://www.revrobotics.com/"
MC = "https://www.mcmaster.com/"
FIRST = "https://www.firstinspires.org/community-blog/2026-systemcore-"
MANUAL = "https://firstfrc.blob.core.windows.net/frc2026/Manual/HTML/2026GameManual.htm"
SYSTEM = "https://github.com/wpilibsuite/SystemcoreTesting"
RADIO = "https://frc-radio.vivid-hosting.net/overview/wiring-your-radio"


def sources():
    return {
        "module_weight": "https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/overview-and-features/general-specs",
        "motor_weight": "https://docs.wcproducts.com/welcome/electronics/kraken-x60/kraken-x60-motor/overview-and-features/physical-specifications",
        "strap_drawing": "https://wcproducts.info/files/frc/drawings/Web-WCP-0385.PDF",
        "season": "2027 controller selection, 2026 chassis reference. Verify release revisions and new season rules.",
        "rules": MANUAL,
        "systemcore": FIRST + "pricing-and-availability",
        "kit": FIRST + "shipping-details",
        "beta_power_reference": SYSTEM + "#powering-on",
        "controller_cad": "https://downloads.limelightvision.io/cad/SYSTEMCORE_SIMPLIFIED_STEP.step",
        "radio": RADIO,
        "radio_mount": "https://frc-radio.vivid-hosting.net/overview/mounting-your-radio",
        "radio_envelope": "https://wcproducts.info/files/frc/drawings/VH-109%20Public%202024-01-02.pdf",
        "pdh": REV + "content/docs/REV-11-1850-DR.pdf",
        "branch": REV + "auto-resetting-breakers/",
        "battery": AM + "mk-es17-12-12v-sla-battery-set-of-2",
        "light": AM + "robot-signal-light",
        "cb185": "https://documents.andymark.com/baba5c15ada1218997f9c616c919a604de5ef6211d61b85852209a2503b05a7b/am-0282%20data_sheet.pdf",
        "controller_fit": "The public STEP has 4.496 mm holes on a 128 x 64 mm grid. Match the delivered hardware before cutting. Device solids are approximations.",
    }


def budget(masses):
    """Keep catalog weights separate from density-based model properties."""
    refs = sources()

    def kg(g):
        return g / 1000

    modeled = kg(sum(item["mass_g"] for item in masses.values()))
    modules = 4 * 3.821 * 0.45359237
    motors = 8 * 1.2 * 0.45359237
    return {
        "modeled_kg": modeled,
        "within_modeled_kg": {
            "belly_pan": kg(masses["belly"]["mass_g"]),
            "battery": kg(masses["battery"]["mass_g"]),
            "bumpers_including_attachment": kg(
                sum(v["mass_g"] for k, v in masses.items() if k.startswith("bumper_"))
            ),
        },
        "four_modules_without_motors_kg": modules,
        "eight_motors_kg": motors,
        "estimated_assembly_kg": modeled + modules + motors,
        "basis": [
            {
                "sku": "KIT-0093",
                "variant": "Standard tube mount, steel gears, aluminum wheel and tread, motors excluded",
                "lb_each": 3.821,
                "quantity": 4,
                "reference": refs["module_weight"],
            },
            {
                "sku": "WCP-0940",
                "variant": "Kraken X60 with integrated controller",
                "lb_each": 1.2,
                "quantity": 8,
                "reference": refs["motor_weight"],
            },
        ],
        "scope": "Estimate with battery and bumpers. Harness, fabric, buckles and installation details omitted. Check wheel options and possible shared hardware or sensor mass against actual modules. Model mass limit, center and inertia apply to the generated solids alone. Weigh after assembly.",
    }


def connections(root, p):
    # Local anchors approximate terminal groups. These are planning allowances,
    # deliberately not toolpaths or final harness cut lengths.
    layout = equipment(p)
    loc = {
        "PDH": (-211, 0, 140),
        "SC": (208, 0, 130),
        "VH": (-33, 217, 280 + layout.radio_post - 152.4),
        "RSL": (77, 217, 229 + layout.radio_post - 152.4),
        "CB": (0, -227, 215 + layout.switch_post - 76.2),
        "BAT": (80, layout.battery_y - 85, 172) if p.get("low_profile") else (80, -30, 272),
        "SB": (-116, -145, 148),
        "SPLICE": (-124, 122, 128),
    }
    bus = ["SC"]
    rows = []
    addresses = []

    def link(kind, src, dst, cable, channel="", protection="", note=""):
        mm = (
            ceil(
                (sum(abs(u - v) for u, v in zip(loc[src], loc[dst], strict=True)) * 1.2 + 170) / 50
            )
            * 50
        )
        rows.append(
            {
                "net": kind,
                "from": src,
                "to": dst,
                "channel": channel,
                "protection": protection,
                "cable": cable,
                "allowance_mm": mm,
                "notes": note,
            }
        )

    link(
        "supply",
        "BAT",
        "SB",
        "6 AWG copper pair",
        note="Use insulated battery lead set, polarity keyed",
    )
    link("positive", "SB", "CB", "6 AWG red", note="Battery side post. Insulate boot and lug.")
    link(
        "positive",
        "CB",
        "PDH",
        "6 AWG red",
        protection="120 A CB185-120",
        note="Load post to hub positive",
    )
    link("return", "SB", "PDH", "6 AWG black", note="Direct negative. No chassis return.")
    link(
        "control",
        "PDH",
        "SC",
        "Supplied MicroFit PWR/BRIDGE lead",
        "20",
        "10 A provisional",
        "Dedicated non-switched. Confirm final fuse, adapter and conductor.",
    )
    link(
        "radio",
        "PDH",
        "VH",
        "18 AWG pair to direct 12 V input",
        "21",
        "10 A",
        "Dedicated non-switched. VH-109 v1.5 in field client mode. No downstream PoE.",
    )
    link(
        "sensors",
        "PDH",
        "SPLICE",
        "18 AWG pair",
        "22",
        "5 A",
        "One lead per terminal. Insulated distribution point for the four sensors.",
    )
    link(
        "ethernet",
        "SC",
        "VH",
        "Cat5e or better",
        note="Use the RIO port for v1.5. Confirm revision before connecting.",
    )
    link(
        "signal",
        "SC",
        "RSL",
        "FIRST RSL adapter",
        note="Verify supplied production cable and status indication",
    )
    motors = []
    for i, k in enumerate(["rr", "fr", "fl", "rl"]):
        q = axes(p)[k]["origin"]
        for j, role in enumerate(["drive", "steer", "azimuth"]):
            name = k.upper() + "_" + role
            loc[name] = (q[0] - p["width_mm"] / 2, q[1] - p["depth_mm"] / 2, 240 if j < 2 else 170)
            addresses.append(
                {
                    "corner": k.upper(),
                    "device": name,
                    "bus": "CAN0",
                    "suggested_id": 1 + 3 * i + j,
                    "measured_offset_turns": "",
                    "inversion": "verify",
                }
            )
            bus.append(name)
            if j == 2:
                link(
                    "sensor",
                    "SPLICE",
                    name,
                    "18 AWG pair to vendor pigtail",
                    note="Respect manufacturer lead size and polarity",
                )
            else:
                motors.append(name)
                link(
                    "motor",
                    "PDH",
                    name,
                    "10 AWG red/black pair",
                    str(2 * i + j),
                    "40 A",
                    "Stock X60 leads 457 mm. Extend if needed with compatible terminations.",
                )
    bus.append("PDH")
    addresses.append(
        {
            "corner": "",
            "device": "PDH",
            "bus": "CAN0",
            "suggested_id": 20,
            "measured_offset_turns": "",
            "inversion": "",
        }
    )
    for a, b in itertools.pairwise(bus):
        link(
            "CAN0",
            a,
            b,
            "22 AWG twisted yellow/green",
            note="Daisy chain. Check production adapter and endpoint termination.",
        )
    if len(set(motors)) != 8 or len(set(bus)) != 14:
        raise ValueError("incomplete drive bus")
    write_csv(root, "wiring.csv", rows)
    write_csv(root, "can.csv", addresses)
    save(
        root,
        "electrical.json",
        {
            "anchors_mm_relative_to_frame_center_xy": loc,
            "can_order": bus,
            "network": "One classic CAN bus. Verify one terminator at each end and none mid-chain. Confirm actual production ports and device support.",
            "lengths": "Rectilinear distance plus 20 percent and 170 mm service allowance, rounded up to 50 mm. Some anchors are grouped. Dry-route with clearance from moving parts and grommets before cutting.",
            "scope": "Planning netlist. Validate current limits, connectors, conductor sizes, protection, wiring, polarity and software before energizing. No circuit or harness simulation.",
        },
    )

    def meters(kind):
        return ceil(sum(x["allowance_mm"] for x in rows if x["net"] in kind) / 1000)

    return meters(["motor"]), meters(["CAN0"]), meters(["radio", "sensors", "sensor"])


def purchasing(root, p, buy):
    motor, can, sensor = connections(root, p)
    cat = catalog(p.get("module", "x2"))
    rows = [r for r in cat["core"] if r["sku"] != "WCP-1315"] + [
        next(t for t in tubes() if t["sku"] == p["tube"])
    ]

    def add(sku, desc, qty, url, note, price=None, ref=None):
        r = row(sku, desc, "", qty, price or 0, note)
        r.update(order_url=url, reference_url=ref or url)
        if price is None:
            r.update(unit_usd="", extended_usd="")
        rows.append(r)

    def wc(k, desc, qty, slug, cents, note):
        add(k, desc, qty, BASE + slug, note, cents, BASE + k.lower())

    wc(
        "WCP-1022",
        "1 x 1 x 0.125 in plain tube, 47 in",
        2,
        "aluminum-tubing",
        2199,
        "One brace, end stop and sill per stick",
    )
    wc(
        "WCP-1492",
        "MK ES17-12 battery two pack",
        1,
        "batteries-accessories",
        10999,
        "Side-mounted envelope only. Verify permitted orientation, terminals and retention before purchase."
        if p.get("low_profile")
        else "One installed, one spare. Store and charge per manufacturer.",
    )
    wc(
        "WCP-0385",
        "1 inch buckle strap",
        2,
        "batteries-accessories",
        699,
        "Nominal loop around battery and both braces. Verify usable length, buckle overlap and protection from abrasion under the braces."
        if p.get("low_profile")
        else "Approx. 914 mm strap. Thread loose end through slots before closing. Check at least 570 mm usable plus secure buckle overlap.",
    )
    for k, desc, n, c in [
        ("WCP-0253", "0.500", 16, 449),
        ("WCP-0257", "1.500", 12, 849),
        ("WCP-0261", "2.500", 10, 1699),
    ]:
        wc(
            k,
            "#10-32 x " + desc + " in BHCS, pack of 50",
            1,
            "bolts",
            c,
            f"Use {n} additional screws. Keep the 40 included module screws separate.",
        )
    add(
        "REV-11-1850",
        "Power Distribution Hub",
        1,
        REV + "rev-11-1850/",
        "Includes two 10 A fuses. Check actual channels and firmware.",
        25000,
    )
    add(
        "am-5583a",
        "VH-109 v1.5 radio",
        1,
        AM + "vivid-hosting-vh-109-frc-radio-v1-5",
        "Supplier showed unavailable. Confirm v1.5, power lead and mounting.",
        20100,
    )
    add(
        "am-3583",
        "Robot Signal Light",
        1,
        AM + "robot-signal-light",
        "Includes stem. Verify hardware and plug.",
        7000,
    )
    for code, color in [("am-2675", "red"), ("am-2676", "blue")]:
        add(
            code,
            "160 x 20 inch Cordura, " + color,
            1,
            AM + "bumper-fabrics",
            "Interchangeable cover set, verify seam allowances.",
            2600,
        )
    add(
        "Systemcore",
        "4 GB controller",
        1,
        FIRST + "pricing-and-availability",
        "2027 Kickoff Kit assumption. Check before buying. Use the onboard IMU subject to verification.",
    )
    add(
        "FIRST adapters",
        "Power, CAN and RSL adapters",
        1,
        FIRST + "on-sale-date-update",
        "Confirm actual kit contents and add compatible spare connectors.",
    )
    add(
        "AL36",
        "36 x 36 x 0.125 in 6061-T6 sheet",
        1,
        "https://www.onlinemetals.com/en/buy/aluminum/0-125-aluminum-sheet-6061-t6/pid/1246",
        "Custom cut, verify size. Includes gussets and two shelves in offcuts. Replaces WCP-1315.",
    )
    add(
        "CB185-120",
        "120 A surface mount main breaker",
        1,
        "https://www.eaton.com/",
        "Buy exact 185 pattern. Verify hole centers. Do not assume a 285 fits.",
    )
    add(
        "REV-11-1863-PK4",
        "40 A ATO auto-resetting breaker, four pack",
        2,
        REV + "auto-resetting-breakers/",
        "Eight separate Kraken circuits",
    )
    add(
        "ATM5",
        "5 A ATM fuse",
        1,
        BASE + "breakers",
        "For CANcoder supply. Verify delivered distribution hub.",
    )
    layout = equipment(p)
    for code, item, n, slug in [
        ("long", "No. 10-32 x 3.5 in through screws", 4, "screws"),
        ("lock10", "No. 10-32 locking nuts", 26, "locknuts"),
        (
            "shortpost",
            f"{layout.switch_post / 25.4:.4g} in aluminum standoff tapped No. 10-32 both ends",
            4,
            "standoffs",
        ),
        (
            "tallpost",
            f"{layout.radio_post / 25.4:.4g} in aluminum standoff tapped No. 10-32 both ends",
            4,
            "standoffs",
        ),
        ("M4s", "M4 x 16 mm button screw", 4, "screws"),
        ("M4l", "M4 x 35 mm button screw", 4, "screws"),
        ("M4n", "M4 locknut", 8, "locknuts"),
        ("M6", "M6 x 25 mm screw and locknut", 2, "screws"),
        ("Bbolt", "1/4-20 x 1.75 in screw", 8, "screws"),
        ("Bwasher", "1/4 in washer, 1.5 mm thick", 8, "washers"),
        ("Btee", "1/4-20 tee nut, 7.9 mm barrel OD, 15 mm reach, 18 x 1.5 flange", 8, "tee-nuts"),
        ("ties", "4.8 mm wide radio cable ties, minimum 250 mm long", 2, "cable-ties"),
    ]:
        add(
            code,
            item,
            n,
            MC + slug + "/",
            "Match actual grip, threads, diameter and head clearance to CAD before purchase. Confirm tee nut fit before boring.",
        )
    add(
        "PLY19",
        "19.05 mm exterior plywood, 24 x 36 in",
        1,
        MC + "plywood/",
        "Measure actual thickness before cutting the four backs.",
    )
    add(
        "PE",
        "2.5 inch solid closed-cell PE foam, 2.2 lb/ft3, 24 x 40 in minimum",
        1,
        "https://www.thefoamfactory.com/closedcellfoam/polyethylene.html",
        "Verify density and stock dimensions. Four pad strips. Cover corners fully.",
    )
    add(
        "sewing",
        "Thread, soft closures, white team numerals, compatible foam attachment",
        1,
        AM + "bumper-fabrics",
        "Both colors. Confirm team number, event rules and actual wraps.",
    )
    add(
        "padding",
        "Thin resilient battery shims and webbing wear guards",
        1,
        MC + "foam/",
        "Fit stops to actual battery. Avoid terminals. Protect slot edges.",
    )
    for item, desc, n in [
        (
            "main",
            "Premade insulated battery and robot leads, keyed SB pair, 6 AWG copper, lug boots",
            1,
        ),
        ("drive", "10 AWG stranded copper red and black, metres of each", motor),
        ("aux", "18 AWG stranded copper red and black, metres of each", sensor),
        ("bus", "22 AWG twisted CAN pair, metres", can),
        ("network", "Ethernet patch cable 1.5 m Cat5e or better", 1),
        (
            "loom",
            "Four-way sensor feed, approved splices, crimp contacts, ferrules, sleeving, grommets and strain relief",
            1,
        ),
        ("charge", "Compatible SB lead SLA charger within applicable charge limit", 1),
    ]:
        add(
            item,
            desc,
            n,
            BASE + "wire" if item != "charge" else BASE + "batteries-accessories",
            "Planning quantity. Confirm actual routes, pigtails and terminations.",
        )
    if payload := p.get("payload"):
        from .payload import POST_DIAMETER, outline

        l, b, t = outline(payload)
        add(
            "CARGO-6061",
            f"6061-T6 plate, {t:g} mm finished nominal thickness",
            1,
            MC + "aluminum/",
            f"One {l:g} x {b:g} mm deck blank. Allow for workholding.",
        )
        add(
            "CARGO-ROUND",
            f"6061-T6 round bar, {POST_DIAMETER:g} mm diameter",
            1,
            MC + "aluminum/",
            f"Four {payload['post_mm']:g} mm finished posts. Add kerf and facing allowance.",
        )
        add(
            "CARGO-SCREWS",
            "#10-32 x 1/2 in button-head screws",
            8,
            MC + "screws/",
            "Four upper and four lower platform attachments. Confirm final thread engagement.",
        )
        strap = next(r for r in rows if r["sku"] == "WCP-0385")
        strap["quantity"] += 2
        strap["extended_usd"] = round(strap["quantity"] * strap["unit_usd"], 2)
        strap["note"] += (
            " Two additional straps for the payload platform. Check the fitted buckle location."
        )
    write_csv(root, "buy.csv", rows)
    cat["vendor"] = "Mixed. Order links per item"
    cat["fitted"] = sources()
    cat["core"] = rows
    cat["scope"] = (
        "Mixed vendor list. See individual order links and notes. WCP CAD and kit references cover the modules only."
    )
    save(root, "suppliers.json", cat)
    buy.update(
        included=cat["included"],
        items=rows,
        subtotal_usd=round(sum(r["extended_usd"] or 0 for r in rows), 2),
        unpriced=[r["sku"] for r in rows if r["unit_usd"] == ""],
        scope="Priced lines only. Blank costs require quotes or kit confirmation. Excludes labor, freight, taxes and consumables.",
    )
    write_csv(
        root,
        "bringup.csv",
        [
            {"stage": i + 1, "inspection": s, "result": "unverified"}
            for i, s in enumerate(
                [
                    "Inspect and trial-fit actual device footprints, bumper removal, tube clamp and all screws.",
                    "Check battery cannot leave cradle in any orientation. Insulate terminals, shims and strap edges.",
                    "Check full azimuth travel, radio LED sightline, RSL visibility and immediate breaker access.",
                    "Have electrical lead verify current rules, cables, fuses, isolation, polarity, terminations and CAN resistance before connecting power.",
                    "Validate driver station, radio configuration, endpoint IDs, firmware and emergency disable with wheels supported.",
                    "Set drive current limits, offsets, gyro alignment and inversions. Test one module at a time before controlled low-speed testing.",
                    "Weigh finished assembly with and without bumpers. Obtain inspection before competition.",
                ]
            )
        ],
    )
