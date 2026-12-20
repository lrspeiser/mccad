"""Convert sourced nominal dimensions without rounding mixed fractions."""

import re
from fractions import Fraction
from unicodedata import normalize


def millimeters(raw):
    value = normalize("NFKC", re.sub(r"(?<=\d)(?=[¼½¾⅐-⅞])", " ", raw.strip())).replace("⁄", "/")
    feet = re.fullmatch(r"([+-]?)(\d+)\s*(?:ft\.?|feet|′|')\s*([0-9].+)", value, re.IGNORECASE)
    if feet:
        sign, count, rest = feet.groups()
        if re.search(r"(?:ft|feet|'|mm|cm)", rest, re.IGNORECASE):
            raise ValueError("Expected feet and inches")
        tail = millimeters(rest.replace("in.", "in"))
        if not 0 <= tail < 304.8:
            raise ValueError("Inches must be less than twelve")
        return (-1 if sign == "-" else 1) * (int(count) * 304.8 + tail)
    hit = re.fullmatch(
        r"([+-]?)(?:(\d+)[ -])?(\d+/\d+|\d+(?:\.\d+)?)\s*(in|inches|mm|cm|[″\"]|′′)",
        value,
        re.IGNORECASE,
    )
    if not hit:
        raise ValueError("Use a dimension with explicit units, e.g. 12 3/8 in or 20 mm")
    sign, whole, tail, unit = hit.groups()
    try:
        fraction = Fraction(tail)
        if whole and ("/" not in tail or fraction >= 1):
            raise ValueError("Expected a proper mixed fraction")
        return float(
            (-1 if sign == "-" else 1)
            * (int(whole or 0) + fraction)
            * {"mm": 1, "cm": 10}.get(unit.lower(), Fraction(127, 5))
        )
    except (OverflowError, ZeroDivisionError) as exc:
        raise ValueError("Invalid dimension") from exc
