import hashlib
import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from app.schemas.product import MatchedProductGroup, ProductListing, QuantityUnit
from app.services.normalizer import normalize_listing, strip_quantity_from_title

# Platform-specific boilerplate phrases stripped before tokenization/conflict checks
_BOILERPLATE_PHRASES: tuple[str, ...] = (
    "the coca cola company",
    "coca cola company",
    "zero cholesterol",
    "0 cholesterol",
    "made with quality spices",
    "original taste",
    "namkeen crunchy snacks",
    "crunchy snacks",
    "baked snacks",
    "crispy snacks",
    "namkeen snacks",
    "crunchy snack",
    "vacuum evaporated",
    "ultra heat treated",
    "homogenised",
    "homogenized",
    "pasteurised",
    "pasteurized",
    "uht",
    "2 minute",
    "2 minutes",
    "2 min",
)

# Packaging/noise tokens only — avoids stripping differentiating words like "fresh"
_NOISE_WORDS = frozenset(
    {
        "pack",
        "packs",
        "pouch",
        "pouches",
        "bottle",
        "pet",
        "jar",
        "box",
        "tin",
        "can",
        "cans",
        "carton",
        "tetrapack",
        "tetra",
        "poly",
        "bag",
        "sparkling",
        "company",
        "online",
        "net",
        "wt",
        "weight",
        "qty",
        "value",
        "combo",
        "offer",
        "buy",
        "get",
        "the",
        "of",
        "with",
        "for",
        "in",
        "and",
        "n",
        "namkeen",
        "snacks",
        "snack",
        "crisps",
        "style",
        "flavor",
        "bathing",
        "soap",
        "iodised",
    }
)

_TOKEN_SYNONYMS: dict[str, str] = {
    "minutes": "minute",
    "mins": "minute",
    "homogenised": "homogenized",
    "standardised": "standardized",
    "pasteurised": "pasteurized",
    "flavoured": "flavored",
    "flavour": "flavor",
    "flavours": "flavor",
    "flavors": "flavor",
    "moisturising": "moisturizing",
    "sunscreen": "sun",
    "chili": "chilli",
    "chile": "chilli",
    "limon": "lemon",
    "herb": "herbs",
    "facial": "face",
    "iodized": "iodised",
}

# Mutually exclusive groups: if listing A has term X and listing B has a different term Y
# from the same group, never merge them.
_EXCLUSIVE_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"salted", "unsalted"}),
    frozenset({"toned", "double toned", "full cream", "skimmed", "skim"}),
    frozenset({"cow", "buffalo", "almond", "soy", "oat"}),
    frozenset({"brown", "white", "multigrain", "whole wheat"}),
    frozenset({"veg", "non veg", "chicken", "mutton", "eggless"}),
    frozenset({"liquid", "powder", "bar", "gel", "pod"}),
    frozenset({"regular", "zero", "diet", "light", "lite"}),
    frozenset({"crunchy", "creamy", "smooth"}),
    frozenset({"plain", "garlic", "masala", "spicy", "peri", "mint", "pudina", "cheese", "tomato"}),
    frozenset({"oily", "gentle", "dry"}),
    frozenset({"skin", "hair"}),
    frozenset({"foaming", "hydrating", "smoothing", "exfoliating"}),
    frozenset({"spf 15", "spf 30", "spf 40", "spf 50", "spf 60", "spf 70"}),
    frozenset({"cleanser", "lotion", "cream", "moisturizer", "serum", "toner", "sun", "shampoo", "conditioner"}),
)

# Asymmetric variant modifiers: if present on one listing and absent on the other, do not merge.
# Note: "salted" is handled only in _EXCLUSIVE_GROUPS so "Amul Butter" can match "Amul Salted Butter"
# while never matching "Amul Unsalted Butter".
_ASYMMETRIC_MODIFIERS: frozenset[str] = frozenset(
    {
        "unsalted",
        "zero",
        "zero caffeine",
        "caffeine free",
        "diet",
        "lite",
        "superlite",
        "less sodium",
        "low sodium",
        "crystal",
        "crystal",
        "rock",
        "iron",
        "immuno",
        "pink",
        "black",
        "sendha",
        "kala",
        "iron",
        "immuno",
        "light",
        "plus",
        "sugar free",
        "sugarfree",
        "no sugar",
        "unsweetened",
        "low fat",
        "high protein",
        "lactose free",
        "gluten free",
        "organic",
        "decaf",
        "jain",
        "no onion",
        "garlic",
        "herbs",
        "masala",
        "double",
        "special",
        "cuppa",
        "cup",
        "pazzta",
        "pasta",
        "macaroni",
        "korean",
        "ramen",
        "cheesy",
        "atta",
        "maida",
        "oats",
        "spicy",
        "peri",
        "mint",
        "pudina",
        "cheese",
        "tomato",
        "chilli",
        "chatka",
        "chutney",
        "puffcorn",
        "hyderabadi",
        "solid masti",
        "pepper",
        "chocolate",
        "vanilla",
        "strawberry",
        "mango",
        "badam",
        "pista",
        "kesar",
        "rose",
        "elaichi",
        "cardamom",
        "kool",
        "flavored",
        "coffee",
        "lemon",
        "lime",
        "orange",
        "ginger",
        "jeera",
        "roasted",
        "eggless",
        "chicken",
        "double toned",
        "full cream",
        "skimmed",
        "skim",
        "a2",
        "taaza",
        "gold",
        "shakti",
        "moti",
        "calci",
        "slim",
        "brown",
        "multigrain",
        "whole wheat",
        "liquid",
        "powder",
        "cafe",
        "bistro",
        "microwave",
        "ready to eat",
        "oily",
        "gentle",
        "acne",
        "baby",
        "kids",
        "syndet",
        "radiance",
        "brightening",
        "exfoliating",
        "foaming",
        "micellar",
        "hydrating",
        "smoothing",
        "salicylic",
        "vitamin c",
        "retinol",
        "charcoal",
        "neem",
        "hair",
        "sizzling",
        "crispz",
        "onion",
    }
)


# Specialty variants demoted on generic queries unless the user explicitly asks for them
_SPECIALTY_VARIANT_MODIFIERS: frozenset[str] = frozenset(
    {
        "superlite",
        "lite",
        "light",
        "less sodium",
        "low sodium",
        "zero",
        "diet",
        "sugar free",
        "sugarfree",
        "no sugar",
        "unsweetened",
        "double",
        "special",
        "korean",
        "ramen",
        "cheesy",
        "atta",
        "oats",
        "cuppa",
        "cup",
        "pazzta",
        "pasta",
        "rock",
        "pink",
        "black",
        "sendha",
        "kala",
        "organic",
        "a2",
        "lactose free",
        "gluten free",
        "high protein",
        "decaf",
        "jain",
        "no onion",
        "baby",
        "kids",
    }
)


def _normalize_text(text: str) -> str:
    s = text.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _strip_boilerplate(norm_text: str) -> str:
    padded = f" {norm_text} "
    for phrase in _BOILERPLATE_PHRASES:
        padded = padded.replace(f" {phrase} ", " ")
    return re.sub(r"\s+", " ", padded).strip()


def _extract_phrases(norm_text: str, phrases: frozenset[str]) -> frozenset[str]:
    padded = f" {norm_text} "
    found = set()
    for phrase in phrases:
        if f" {phrase} " in padded:
            found.add(phrase)
    return frozenset(found)


_SUBTITLE_SPLIT_RE = re.compile(r"\s+(?:-|\||\(|with|for)\s+", flags=re.IGNORECASE)


def _finalize_tokens(norm_title: str, brand: str | None) -> str:
    # Strip redundant "face wash" when "cleanser" is already present (e.g. Zepto cleanser titles)
    if " cleanser " in f" {norm_title} ":
        norm_title = re.sub(r"\s+", " ", f" {norm_title} ".replace(" face wash ", " ")).strip()

    if brand:
        norm_brand = _normalize_text(brand)
        compact_brand = norm_brand.replace(" ", "")
        compact_title = norm_title.replace(" ", "")
        if (
            norm_brand
            and f" {norm_brand} " not in f" {norm_title} "
            and (not compact_brand or compact_brand not in compact_title)
        ):
            brand_tokens = set(norm_brand.split())
            title_tokens = set(norm_title.split())
            if not (brand_tokens <= title_tokens) and not (
                norm_brand == "coke zero" and {"coca", "cola", "zero"} <= title_tokens
            ):
                norm_title = f"{norm_brand} {norm_title}".strip()

    deduped: list[str] = []
    seen: set[str] = set()
    for raw_tok in norm_title.split():
        tok = _TOKEN_SYNONYMS.get(raw_tok, raw_tok)
        if tok in _NOISE_WORDS or tok in seen:
            continue
        seen.add(tok)
        deduped.append(tok)

    return " ".join(deduped) if deduped else norm_title


def _build_core_title(listing: ProductListing, fallback: str) -> str:
    base = strip_quantity_from_title(listing.title)
    parts = _SUBTITLE_SPLIT_RE.split(base, maxsplit=1)
    if len(parts) < 2:
        return fallback
    head = _strip_boilerplate(_normalize_text(parts[0]))
    core = _finalize_tokens(head, listing.brand)
    return core if len(core.split()) >= 3 else fallback


def _build_match_title(listing: ProductListing) -> str:
    base = strip_quantity_from_title(listing.title)
    norm_title = _strip_boilerplate(_normalize_text(base))

    # Prepend brand if the listing's title omits it (common across quick-commerce APIs)
    # Strip redundant "face wash" when "cleanser" is already present (e.g. Zepto cleanser titles)
    if " cleanser " in f" {norm_title} ":
        norm_title = re.sub(r"\s+", " ", f" {norm_title} ".replace(" face wash ", " ")).strip()

    if listing.brand:
        norm_brand = _normalize_text(listing.brand)
        compact_brand = norm_brand.replace(" ", "")
        compact_title = norm_title.replace(" ", "")
        if (
            norm_brand
            and f" {norm_brand} " not in f" {norm_title} "
            and (not compact_brand or compact_brand not in compact_title)
        ):
            # Avoid prepending sub-brand aliases like "coke zero" when "coca cola zero" is already present
            brand_tokens = set(norm_brand.split())
            title_tokens = set(norm_title.split())
            if not (brand_tokens <= title_tokens) and not (
                norm_brand == "coke zero" and {"coca", "cola", "zero"} <= title_tokens
            ):
                norm_title = f"{norm_brand} {norm_title}".strip()

    deduped: list[str] = []
    seen: set[str] = set()
    for raw_tok in norm_title.split():
        tok = _TOKEN_SYNONYMS.get(raw_tok, raw_tok)
        if tok in _NOISE_WORDS or tok in seen:
            continue
        seen.add(tok)
        deduped.append(tok)

    return " ".join(deduped) if deduped else norm_title


def _has_variant_conflict(a_text: str, b_text: str) -> bool:
    for group in _EXCLUSIVE_GROUPS:
        a_hits = _extract_phrases(a_text, group)
        b_hits = _extract_phrases(b_text, group)
        if a_hits and b_hits and a_hits != b_hits:
            return True

    a_mods = _extract_phrases(a_text, _ASYMMETRIC_MODIFIERS)
    b_mods = _extract_phrases(b_text, _ASYMMETRIC_MODIFIERS)
    return a_mods != b_mods


@dataclass(slots=True)
class _IndexedListing:
    listing: ProductListing
    match_title: str
    core_title: str
    norm_brand: str
    display_title: str


def _brands_compatible(a: _IndexedListing, b: _IndexedListing) -> bool:
    if not a.norm_brand or not b.norm_brand:
        return True
    if a.norm_brand.replace(" ", "") == b.norm_brand.replace(" ", ""):
        return True
    if fuzz.token_sort_ratio(a.norm_brand, b.norm_brand) >= 82.0:
        return True

    a_bt = set(a.norm_brand.split())
    b_bt = set(b.norm_brand.split())
    # Allow parent/sub-brand nesting (e.g. "maggi" vs "maggi nutrilicious")
    if a_bt <= b_bt or b_bt <= a_bt:
        return True

    # Allow sub-brand labels that appear inside the counterpart's title
    # (e.g. Blinkit brand="Coca-Cola" / title="Coca-Cola Diet Coke" vs Zepto brand="Diet Coke")
    a_tt = set(a.match_title.split())
    b_tt = set(b.match_title.split())
    if (a_bt <= b_tt) or (b_bt <= a_tt):
        return True

    # Handle "coke" <-> "coca cola" brand aliasing across platforms
    coca_aliases = ({"coke"}, {"coca", "cola"})
    a_is_coca = any(alias <= a_bt for alias in coca_aliases)
    b_is_coca = any(alias <= b_bt for alias in coca_aliases)
    return a_is_coca and b_is_coca


def _can_merge(a: _IndexedListing, b: _IndexedListing, threshold: float) -> bool:
    if a.listing.quantity_unit != b.listing.quantity_unit:
        return False

    if not _brands_compatible(a, b):
        return False

    if _has_variant_conflict(a.match_title, b.match_title):
        return False

    sort_score = max(
        fuzz.token_sort_ratio(a.match_title, b.match_title),
        fuzz.token_sort_ratio(a.core_title, b.core_title),
    )
    if sort_score >= threshold:
        return True

    # Controlled subset fallback when one platform adds a harmless qualifier
    # (e.g. "Amul Taaza Toned Milk" vs "Amul Taaza Homogenized Toned Milk")
    min_tokens = min(len(a.match_title.split()), len(b.match_title.split()))
    if min_tokens >= 3 and sort_score >= 76.0:
        set_score = fuzz.token_set_ratio(a.match_title, b.match_title)
        if set_score >= 95.0:
            return True

    return False


def _make_group_id(brand: str, unit: QuantityUnit, match_title: str) -> str:
    sorted_tokens = " ".join(sorted(match_title.split()))
    key = f"{brand}|{unit.value}|{sorted_tokens}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _listing_sort_key(item: ProductListing) -> tuple[bool, bool, float, float]:
    return (
        not item.in_stock,
        item.price_per_base_unit is None,
        item.price_per_base_unit if item.price_per_base_unit is not None else 0.0,
        item.selling_price,
    )


def group_listings(
    listings: list[ProductListing],
    *,
    query: str | None = None,
    similarity_threshold: float = 84.0,
) -> list[MatchedProductGroup]:
    """Normalize quantities, cluster matching SKUs, and rank listings by base unit price."""
    indexed: list[_IndexedListing] = []
    for raw in listings:
        item = normalize_listing(raw)
        mt_str = _build_match_title(item)
        indexed.append(
            _IndexedListing(
                listing=item,
                match_title=mt_str,
                core_title=_build_core_title(item, mt_str),
                norm_brand=_normalize_text(item.brand) if item.brand else "",
                display_title=strip_quantity_from_title(item.title),
            )
        )

    # Deterministic input order so clusters don't shift when upstream latencies vary
    indexed.sort(
        key=lambda x: (
            x.listing.quantity_unit.value,
            x.norm_brand,
            x.match_title,
            x.listing.platform.value,
        )
    )

    clusters: list[list[_IndexedListing]] = []
    for cand in indexed:
        best_cluster: list[_IndexedListing] | None = None
        best_score = -1.0
        for cluster in clusters:
            if _can_merge(cluster[0], cand, similarity_threshold):
                score = max(
                    fuzz.token_sort_ratio(cluster[0].match_title, cand.match_title),
                    fuzz.token_sort_ratio(cluster[0].core_title, cand.core_title),
                )
                if score > best_score:
                    best_score = score
                    best_cluster = cluster
        if best_cluster is not None:
            best_cluster.append(cand)
        else:
            clusters.append([cand])

    groups: list[MatchedProductGroup] = []
    norm_query = _normalize_text(query) if query else ""

    for cluster in clusters:
        sorted_items = sorted((x.listing for x in cluster), key=_listing_sort_key)
        in_stock_items = [i for i in sorted_items if i.in_stock]
        winner = in_stock_items[0] if in_stock_items else None

        rep = min(cluster, key=lambda x: len(x.display_title))
        brand = next((x.listing.brand for x in cluster if x.listing.brand), None)
        unit = sorted_items[0].quantity_unit

        gid = _make_group_id(
            _normalize_text(brand) if brand else "",
            unit,
            cluster[0].match_title,
        )

        groups.append(
            MatchedProductGroup(
                group_id=gid,
                canonical_title=rep.display_title,
                brand=brand,
                quantity_unit=unit,
                best_price=winner.selling_price if winner else None,
                best_unit_price=winner.price_per_base_unit if winner else None,
                best_platform=winner.platform if winner else None,
                listings=sorted_items,
            )
        )

    query_tokens = [
        _TOKEN_SYNONYMS.get(t, t)
        for t in norm_query.split()
        if t not in _NOISE_WORDS
    ]
    norm_query_syn = " ".join(query_tokens)

    def _has_query_conflict(group_text: str) -> bool:
        if not norm_query_syn:
            return False
        for grp in _EXCLUSIVE_GROUPS:
            q_hits = _extract_phrases(norm_query_syn, grp)
            if not q_hits:
                continue
            g_hits = _extract_phrases(group_text, grp)
            if g_hits and not (q_hits <= g_hits):
                return True
        return False

    query_specialty = _extract_phrases(norm_query_syn, _SPECIALTY_VARIANT_MODIFIERS)

    def _group_rank(g: MatchedProductGroup) -> tuple[bool, bool, int, bool, float, int, float]:
        has_stock = any(i.in_stock for i in g.listings)
        platform_count = len({i.platform for i in g.listings})
        raw_group_text = " ".join(
            [g.brand or "", g.canonical_title, *(i.title for i in g.listings)]
        )
        group_tokens = [
            _TOKEN_SYNONYMS.get(t, t) for t in _normalize_text(raw_group_text).split()
        ]
        group_text_syn = " ".join(group_tokens)
        group_token_set = set(group_tokens)

        query_conflict = _has_query_conflict(group_text_syn)
        has_unrequested_specialty = (
            bool(_extract_phrases(group_text_syn, _SPECIALTY_VARIANT_MODIFIERS) - query_specialty)
            if norm_query_syn
            else False
        )
        if query_tokens:
            matched_q = sum(1 for qt in query_tokens if qt in group_token_set)
            cov = matched_q / len(query_tokens)
            cov_tier = 0 if cov >= 0.99 else (1 if cov >= 0.6 else 2)
            relevance = fuzz.token_set_ratio(norm_query_syn, group_text_syn)
        else:
            cov_tier = 0
            relevance = 100.0

        rel_bucket = -(round(relevance / 15.0))
        price_sort = (
            g.best_unit_price
            if g.best_unit_price is not None
            else (g.best_price if g.best_price is not None else float("inf"))
        )
        return (
            not has_stock,
            query_conflict,
            cov_tier,
            has_unrequested_specialty,
            rel_bucket,
            -platform_count,
            price_sort,
        )

    groups.sort(key=_group_rank)
    return groups