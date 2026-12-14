"""WCP storefront snapshots in US cents. Reference and order URLs are separate."""

import csv

from .packages import save

BASE = "https://wcproducts.com/products/"
DOCS = "https://docs.wcproducts.com/welcome/gearboxes/wcp-swerve-x2/"
STEP = "https://wcproducts.info/files/frc/cad/WCP-1701%20-%20Swerve%20X2%20(Tube%20Mount).STEP"
DRAWING = (
    "https://wcproducts.info/files/frc/drawings/Web-WCP-1701%20-%20Swerve%20X2%20(Tube%20Mount).pdf"
)
SHA = "8ba97ebf6fbd1c8c76e9d9747f14f22851a34db2f51d12c09e54633648ff579e"
INVERTED_STEP = (
    "https://wcproducts.info/files/frc/cad/WCP-1702%20-%20Swerve%20X2i%20(Tube%20Mount).STEP"
)
INVERTED_DRAWING = "https://wcproducts.info/files/frc/drawings/Web-WCP-1702%20-%20Swerve%20X2i%20(Tube%20Mount).pdf"
INVERTED_SHA = "bcd90e402a8d1ab7f46ee30ea4a8358c481dee97a85ab90091ab623c4a130dc3"
INVERTED_CORE = (
    "KIT-0094",
    "Inverted X2i tube mount kit",
    "swerve-x2i",
    4,
    22499,
    "One per corner. Select tube mount and the 8 mm SplineXS gear kit.",
)
TUBES = {"WCP-0921": (1.575, 1599), "WCP-1426": (2.362, 2199), "WCP-0922": (3.175, 2699)}
CORE = [
    (
        "KIT-0093",
        "Standard X2 tube mount kit",
        "swerve-x2",
        4,
        19999,
        "One per corner. Includes wheel, tread, wheel fork, hardware and spacers.",
    ),
    (
        "KIT-0099",
        "X1/X2 gear set, 8 mm SplineXS",
        "swerve-x2",
        4,
        7499,
        "Use X1 with 54/38 and 18T, drive 12T and steer 10T.",
    ),
    (
        "WCP-0940",
        "Kraken X60 with Talon FX",
        "kraken",
        8,
        21799,
        "Two per module. Standard 8 mm SplineXS. Integrated motor controllers.",
    ),
    (
        "WCP-1484",
        "CTR CANcoder",
        "ctre-sensors",
        4,
        7349,
        "One per azimuth. Encoder mount and magnet in WCP-1700.",
    ),
    (
        "WCP-1315",
        "6061-T6 sheet, 1/8 x 24 x 48 in",
        "aluminum-sheets",
        1,
        17499,
        "Four 5 x 5 in corner gussets. Substitute a confirmed equivalent offcut if available.",
    ),
]
BRINGUP = [
    (
        "1",
        "roboRIO 2.0 with system storage",
        "https://www.ni.com/en/shop/model/roborio.html",
        "Robot controller and deployed drive software",
    ),
    ("1", "Pigeon 2.0 or equivalent IMU", BASE + "ctre-sensors", "Field-relative heading"),
    (
        "1",
        "REV Power Distribution Hub REV-11-1850",
        "https://www.revrobotics.com/rev-11-1850/",
        "Include distribution mounting and covers",
    ),
    (
        "8 motor branches + auxiliary protection",
        "Compatible branch breakers",
        BASE + "breakers",
        "Size per actual loads, conductor ratings and applicable rules",
    ),
    (
        "1 set",
        "Main breaker, battery, charger, restraint and main cables",
        "https://www.firstinspires.org/robotics/frc/kit-of-parts",
        "Check battery interface, lugs, polarity and disconnect",
    ),
    (
        "1 set",
        "Robot radio, Ethernet, controller and radio power",
        "https://www.firstinspires.org/robotics/frc/kit-of-parts",
        "Include the correct radio power interface for the chosen season",
    ),
    (
        "1 lot",
        "Power, CAN and sensor leads, connectors and strain relief",
        BASE + "wire",
        "Eight motors, four encoders and IMU. Route, size, terminate and verify before power.",
    ),
    (
        "1 set",
        "Electronics deck, retention, mounts and bumpers",
        "https://www.firstinspires.org/robotics/frc/kit-of-parts",
        "Design after confirming robot layout and current rules",
    ),
]


def row(sku, name, slug, qty, cents, note):
    return {
        "sku": sku,
        "item": name,
        "quantity": qty,
        "unit_usd": round(cents / 100, 2),
        "extended_usd": round(cents * qty / 100, 2),
        "order_url": BASE + slug,
        "reference_url": BASE + sku.lower(),
        "note": note,
    }


def tubes():
    return [
        row(
            k,
            f"Plain 6061-T6 tube 2 x 1 x {wall / 25.4:.3f} in, 47 in",
            "aluminum-tubing",
            4,
            cost,
            "One rail per stick. Avoid prepunched variants.",
        )
        for k, (wall, cost) in TUBES.items()
    ]


def catalog(module="x2"):
    inverted = module == "x2i"
    core = [INVERTED_CORE, *CORE[1:]] if inverted else CORE
    return {
        "observed": "2026-12-12",
        "vendor": "WestCoast Products",
        "currency": "USD",
        "scope": "Reference prices per sales unit. Recheck SKU, pack, price and availability. No tax, freight, labor or bring-up hardware.",
        "core": [row(*entry) for entry in core],
        "tube_options": tubes(),
        "cad": INVERTED_STEP if inverted else STEP,
        "sha256": INVERTED_SHA if inverted else SHA,
        "drawing": INVERTED_DRAWING if inverted else DRAWING,
        "kit": DOCS + "general-info/kit-contents/complete-kits",
        "hardware": DOCS + "general-info/kit-contents/individual-components",
        "ratio": DOCS + "general-info/kit-contents/ratio-kits",
        "mounting": DOCS + "applications/tube-mounting",
        "included": core[0][0]
        + " includes WCP-1700 with ten WCP-0261 #10-32 x 2.5 in button screws per module. Confirm kit revision before use.",
    }


def write_csv(root, name, rows):
    with (root / name).open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def order(root, p):
    cat = catalog(p.get("module", "x2"))
    buy = cat["core"] + [next(item for item in cat["tube_options"] if item["sku"] == p["tube"])]
    total = round(sum(item["extended_usd"] for item in buy), 2)
    write_csv(root, "buy.csv", buy)
    write_csv(
        root,
        "bringup.csv",
        [
            {"quantity": q, "item": name, "source": url, "planning_note": note}
            for q, name, url, note in BRINGUP
        ],
    )
    save(root, "suppliers.json", cat)
    return {"items": buy, "subtotal_usd": total, "included": cat["included"], "scope": cat["scope"]}
