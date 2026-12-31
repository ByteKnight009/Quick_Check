import re
from dataclasses import dataclass

from app.schemas.product import ProductListing, QuantityUnit

_WEIGHT_FACTORS: dict[str, float] = {
    "kg": 1000.0,
    "kgs": 1000.0,
    "kilogram": 1000.0,
    "kilograms": 1000.0,
    "g": 1.0,
    "gm": 1.0,
    "gms": 1.0,
    "gram": 1.0,
    "grams": 1.0,
    "mg": 0.001,
    "mgs": 0.001,
    "milligram": 0.001,
    "milligrams": 0.001,
}

_VOLUME_FACTORS: dict[str, float] = {
    "l": 1000.0,
    "ltr": 1000.0,
    "ltrs": 1000.0,
    "litre": 1000.0,
    "litres": 1000.0,
    "liter": 1000.0,
    "liters": 1000.0,
    "ml": 1.0,
    "mls": 1.0,
    "millilitre": 1.0,
    "millilitres": 1.0,
    "milliliter": 1.0,
    "milliliters": 1.0,
}

_COUNT_FACTORS: dict[str, float] = {
    "dozen": 12.0,
    "dz": 12.0,
    "doz": 12.0,
    "pair": 2.0,
    "pairs": 2.0,
    "pc": 1.0,
    "pcs": 1.0,
    "piece": 1.0,
    "pieces": 1.0,
    "unit": 1.0,
    "units": 1.0,
    "pack": 1.0,
    "packs": 1.0,
    "pouch": 1.0,
    "pouches": 1.0,
    "egg": 1.0,
    "eggs": 1.0,
    "sachet": 1.0,
    "sachets": 1.0,
    "tab": 1.0,
    "tabs": 1.0,
    "tablet": 1.0,
    "tablets": 1.0,
    "cap": 1.0,
    "caps": 1.0,
    "capsule": 1.0,
    "capsules": 1.0,
    "roll": 1.0,
    "rolls": 1.0,
    "sheet": 1.0,
    "sheets": 1.0,
    "bag": 1.0,
    "bags": 1.0,
    "teabag": 1.0,
    "teabags": 1.0,
    "count": 1.0,
    "ct": 1.0,
}

_WEAK_COUNT_UNITS = {"unit", "units", "pack", "packs", "pouch", "pouches", "pc", "pcs"}

_WV_UNITS = sorted({*_WEIGHT_FACTORS.keys(), *_VOLUME_FACTORS.keys()}, key=len, reverse=True)
_COUNT_UNITS = sorted(_COUNT_FACTORS.keys(), key=len, reverse=True)

_WV_UNIT_PAT = "|".join(re.escape(u) for u in _WV_UNITS)
_COUNT_UNIT_PAT = "|".join(re.escape(u) for u in _COUNT_UNITS)

# Pattern A: "500 g + 200 g" or "1 kg + 100 g free"
_COMBO_WV_RE = re.compile(
    rf"(?<![a-zA-Z0-9])(\d+(?:\.\d+)?)\s*({_WV_UNIT_PAT})\b"
    rf"\s*\+\s*(\d+(?:\.\d+)?)\s*({_WV_UNIT_PAT})\b"
)

# Pattern B: "2 x 500 ml" or "pack of 3 x 1 L"
_PACK_BEFORE_WV_RE = re.compile(
    rf"(?<![a-zA-Z0-9])(\d{{1,3}})\s*x\s*(\d+(?:\.\d+)?)\s*({_WV_UNIT_PAT})\b"
)

# Pattern C1: Explicit per-unit multiplier after weight/volume: "500 ml x 2", "1.25 ltr x 2"
_PACK_AFTER_WV_RE = re.compile(
    rf"(?<![a-zA-Z0-9])(\d+(?:\.\d+)?)\s*({_WV_UNIT_PAT})\b"
    r"\s*(?:[\(\[,/\-]\s*)?x\s*(\d{1,3})\b"
)

# Pattern C2: Total net weight with inner pack count: "280 g (Pack of 4)" -> 280 g total, pack_count=4
_TOTAL_WV_PACK_RE = re.compile(
    rf"(?<![a-zA-Z0-9])(\d+(?:\.\d+)?)\s*({_WV_UNIT_PAT})\b"
    r"\s*(?:[\(\[,/\-]\s*)?(?:pack|set|combo)\s+of\s+(\d{1,3})\b"
)

# Pattern D: "500 ml", "1.5 L", or range "0.9 - 1.1 kg"
_SINGLE_WV_RE = re.compile(
    rf"(?<![a-zA-Z0-9])(\d+(?:\.\d+)?)"
    rf"(?:\s*(?:[-–]|\bto\b)\s*(\d+(?:\.\d+)?))?"
    rf"\s*({_WV_UNIT_PAT})\b"
)

# Pattern E: "2 x 6 pcs" / "2 x 12 eggs"
_PACK_BEFORE_COUNT_RE = re.compile(
    rf"(?<![a-zA-Z0-9])(\d{{1,3}})\s*x\s*(\d{{1,3}})\s*({_COUNT_UNIT_PAT})\b"
)

# Pattern F: "12 eggs", "6 pcs", "2 dozen", or "pack of 6"
_SINGLE_COUNT_RE = re.compile(
    rf"(?<![a-zA-Z0-9])(\d+(?:\.\d+)?)\s*({_COUNT_UNIT_PAT})\b"
)
_PACK_OF_ONLY_RE = re.compile(r"\b(?:pack|set|combo)\s+of\s+(\d{1,3})\b")
_PURE_PACK_OF_RE = re.compile(r"^\s*(?:pack|set|combo)\s+of\s+(\d{1,3})\s*$")

# Used to strip quantity expressions when building clean canonical display titles
_STRIP_QTY_RE = re.compile(
    rf"(?:\(\s*)?(?:"
    rf"(?:pack|set|combo)\s+of\s+\d{{1,3}}(?:\s*,\s*\d+(?:\.\d+)?\s*(?:{_WV_UNIT_PAT}))?"
    rf"|\d{{1,3}}\s*x\s*\d+(?:\.\d+)?\s*(?:{_WV_UNIT_PAT}|{_COUNT_UNIT_PAT})\b"
    rf"|\d+(?:\.\d+)?\s*(?:{_WV_UNIT_PAT})\b(?:\s*\+\s*\d+(?:\.\d+)?\s*(?:{_WV_UNIT_PAT})\b)?"
    rf"(?:\s*(?:x\s*\d{{1,3}}|\(\s*(?:pack|set|combo)\s+of\s+\d{{1,3}}\s*\)))?"
    rf"|\d+(?:\.\d+)?(?:\s*(?:[-–]|\bto\b)\s*\d+(?:\.\d+)?)?\s*(?:{_WV_UNIT_PAT})\b"
    rf"|\d+(?:\.\d+)?\s*(?:{_COUNT_UNIT_PAT})\b"
    rf")(?:\s*\))?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ParsedQuantity:
    value: float | None = None
    unit: QuantityUnit = QuantityUnit.UNKNOWN
    pack_count: int = 1
    is_weak_count: bool = False


def _prep_text(text: str) -> str:
    return (
        text.lower()
        .replace("\u00a0", " ")
        .replace("×", "x")
        .replace("*", "x")
        .replace("tea bags", "teabags")
        .replace("tea bag", "teabag")
    )


def _convert_wv(amount: float, unit_tok: str) -> tuple[float, QuantityUnit]:
    if unit_tok in _WEIGHT_FACTORS:
        return round(amount * _WEIGHT_FACTORS[unit_tok], 3), QuantityUnit.G
    return round(amount * _VOLUME_FACTORS[unit_tok], 3), QuantityUnit.ML


def _parse_single_text(text: str) -> ParsedQuantity:
    s = _prep_text(text)

    # A. Combo sum: "500 g + 200 g"
    m = _COMBO_WV_RE.search(s)
    if m:
        val1, u1 = _convert_wv(float(m.group(1)), m.group(2))
        val2, u2 = _convert_wv(float(m.group(3)), m.group(4))
        if u1 == u2 and (val1 + val2) > 0:
            return ParsedQuantity(value=round(val1 + val2, 3), unit=u1, pack_count=1)

    # B. Multiplier before weight/volume: "2 x 500 ml"
    m = _PACK_BEFORE_WV_RE.search(s)
    if m:
        count = int(m.group(1))
        val, unit = _convert_wv(float(m.group(2)), m.group(3))
        if 1 <= count <= 100 and val > 0:
            return ParsedQuantity(value=round(val * count, 3), unit=unit, pack_count=count)

    # C1. Weight/volume followed by explicit multiplier: "500 ml x 2", "1.25 ltr x 2"
    m = _PACK_AFTER_WV_RE.search(s)
    if m:
        val, unit = _convert_wv(float(m.group(1)), m.group(2))
        count = int(m.group(3))
        if 1 <= count <= 100 and val > 0:
            return ParsedQuantity(value=round(val * count, 3), unit=unit, pack_count=count)

    # C2. Total weight/volume followed by "(Pack of N)": "280 g (Pack of 4)" -> 280 g total
    m = _TOTAL_WV_PACK_RE.search(s)
    if m:
        val, unit = _convert_wv(float(m.group(1)), m.group(2))
        count = int(m.group(3))
        if 1 <= count <= 100 and val > 0:
            return ParsedQuantity(value=val, unit=unit, pack_count=count)

    # D. Single weight/volume or range: "1 L", "0.9 - 1.1 kg"
    m = _SINGLE_WV_RE.search(s)
    if m:
        low = float(m.group(1))
        high = float(m.group(2)) if m.group(2) else None
        amt = (low + high) / 2.0 if (high is not None and high > low) else low
        val, unit = _convert_wv(amt, m.group(3))
        if val > 0:
            return ParsedQuantity(value=val, unit=unit, pack_count=1)

    # E. Multiplied count: "2 x 6 pcs"
    m = _PACK_BEFORE_COUNT_RE.search(s)
    if m:
        packs = int(m.group(1))
        per_pack = int(m.group(2))
        factor = _COUNT_FACTORS[m.group(3)]
        total = round(packs * per_pack * factor, 3)
        if 1 <= packs <= 100 and total > 0:
            return ParsedQuantity(value=total, unit=QuantityUnit.PCS, pack_count=packs)

    # F. Single count or "pack of N"
    m = _SINGLE_COUNT_RE.search(s)
    if m:
        amt = float(m.group(1))
        unit_tok = m.group(2)
        total = round(amt * _COUNT_FACTORS[unit_tok], 3)
        if total > 0:
            is_weak = amt == 1.0 and unit_tok in _WEAK_COUNT_UNITS
            return ParsedQuantity(
                value=total,
                unit=QuantityUnit.PCS,
                pack_count=1,
                is_weak_count=is_weak,
            )

    m = _PACK_OF_ONLY_RE.search(s)
    if m:
        count = int(m.group(1))
        if 1 <= count <= 100:
            return ParsedQuantity(value=float(count), unit=QuantityUnit.PCS, pack_count=count)

    return ParsedQuantity()


def parse_quantity(variant_text: str | None = None, title: str | None = None) -> ParsedQuantity:
    """Parse normalized total quantity from variant_text with smart fallback to title."""
    v_res = _parse_single_text(variant_text) if variant_text else ParsedQuantity()
    t_res = _parse_single_text(title) if title else ParsedQuantity()

    # Pure multiplier in variant_text ("Pack of 2") + single size in title ("500 ml")
    if variant_text and title:
        pure_pack = _PURE_PACK_OF_RE.match(_prep_text(variant_text))
        if (
            pure_pack
            and t_res.unit in (QuantityUnit.G, QuantityUnit.ML)
            and t_res.value is not None
            and t_res.pack_count == 1
        ):
            mult = int(pure_pack.group(1))
            if 1 <= mult <= 100:
                return ParsedQuantity(
                    value=round(t_res.value * mult, 3),
                    unit=t_res.unit,
                    pack_count=mult,
                )

    # Prefer concrete weight/volume from variant_text
    if v_res.unit in (QuantityUnit.G, QuantityUnit.ML):
        return v_res

    # Prefer weight/volume from title over empty or weak "1 pack" / "1 unit" variant_text
    if t_res.unit in (QuantityUnit.G, QuantityUnit.ML) and (
        v_res.unit == QuantityUnit.UNKNOWN or v_res.is_weak_count
    ):
        return t_res

    if v_res.unit != QuantityUnit.UNKNOWN and not v_res.is_weak_count:
        return v_res

    if t_res.unit != QuantityUnit.UNKNOWN and not t_res.is_weak_count:
        return t_res

    if v_res.unit != QuantityUnit.UNKNOWN:
        return v_res
    return t_res


def strip_quantity_from_title(title: str) -> str:
    """Remove pack/size expressions from a display title for clean group headers."""
    cleaned = _STRIP_QTY_RE.sub(" ", title)
    cleaned = re.sub(r"[\(\[\{]\s*[\)\]\}]", " ", cleaned)
    cleaned = re.sub(r"\s*[-–,/|]+\s*$", "", cleaned)
    cleaned = re.sub(r"^\s*[-–,/|]+\s*", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or title.strip()


def normalize_listing(listing: ProductListing) -> ProductListing:
    """Populate missing quantity fields on a ProductListing using variant_text and title."""
    if listing.quantity_value is not None and listing.quantity_unit != QuantityUnit.UNKNOWN:
        return listing
    parsed = parse_quantity(listing.variant_text, listing.title)
    if parsed.value is None or parsed.unit == QuantityUnit.UNKNOWN:
        return listing
    return listing.model_copy(
        update={
            "quantity_value": parsed.value,
            "quantity_unit": parsed.unit,
            "pack_count": parsed.pack_count,
        }
    )