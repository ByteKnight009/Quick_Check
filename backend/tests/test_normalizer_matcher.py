import pytest

from app.schemas.product import Platform, ProductListing, QuantityUnit
from app.services.matcher import group_listings
from app.services.normalizer import (
    normalize_listing,
    parse_quantity,
    strip_quantity_from_title,
)


@pytest.mark.parametrize(
    ("variant", "title", "exp_val", "exp_unit", "exp_packs"),
    [
        ("500 ml", "Amul Taaza Milk", 500.0, QuantityUnit.ML, 1),
        ("1 L", "Amul Taaza Milk", 1000.0, QuantityUnit.ML, 1),
        ("1.5 ltr", "Tropicana Orange", 1500.0, QuantityUnit.ML, 1),
        ("2 x 500 ml", "Amul Taaza Milk", 1000.0, QuantityUnit.ML, 2),
        ("500 ml (Pack of 2)", "Amul Taaza Milk", 1000.0, QuantityUnit.ML, 2),
        ("Pack of 2", "Amul Taaza Toned Milk 500 ml", 1000.0, QuantityUnit.ML, 2),
        ("280 g", "Maggi Masala Noodles (Pack of 4)", 280.0, QuantityUnit.G, 1),
        ("Pack of 4, 280 g", "Maggi Masala Noodles", 280.0, QuantityUnit.G, 1),
        ("500 g + 200 g free", "Tata Salt", 700.0, QuantityUnit.G, 1),
        ("0.9 - 1.1 kg", "Fresh Onion", 1000.0, QuantityUnit.G, 1),
        ("1 Pack", "Aashirvaad Atta 5 kg", 5000.0, QuantityUnit.G, 1),
        ("2 dozen", "Bananas", 24.0, QuantityUnit.PCS, 1),
        ("500 mg", "Vitamin C", 0.5, QuantityUnit.G, 1),
        (None, "5 Star Chocolate", None, QuantityUnit.UNKNOWN, 1),
    ],
)
def test_parse_quantity(variant, title, exp_val, exp_unit, exp_packs):
    parsed = parse_quantity(variant, title)
    assert parsed.value == exp_val
    assert parsed.unit == exp_unit
    assert parsed.pack_count == exp_packs


def test_strip_quantity_from_title():
    assert strip_quantity_from_title("Amul Taaza Toned Milk (500 ml)") == "Amul Taaza Toned Milk"
    assert strip_quantity_from_title("Maggi Masala Noodles - 280 g") == "Maggi Masala Noodles"


def test_matcher_ranks_1l_over_500ml_by_unit_price():
    listings = [
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="b1",
            title="Taaza Toned Milk 500 ml",
            brand="Amul",
            variant_text="500 ml",
            selling_price=29.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="z1",
            title="Amul Taaza Toned Fresh Milk 1 L",
            brand=None,
            variant_text="1 L",
            selling_price=54.0,
        ),
        ProductListing(
            platform=Platform.INSTAMART,
            product_id="i1",
            title="Amul Taaza Toned Milk",
            brand="Amul",
            variant_text="500 ml",
            selling_price=28.0,
        ),
    ]
    groups = group_listings(listings, query="amul taaza milk")
    assert len(groups) == 1
    g = groups[0]
    assert g.best_platform == Platform.ZEPTO
    assert g.best_unit_price == 5.4
    assert g.best_price == 54.0
    assert [i.platform for i in g.listings] == [Platform.ZEPTO, Platform.INSTAMART, Platform.BLINKIT]


def test_matcher_separates_variants_and_flavors():
    listings = [
        ProductListing(platform=Platform.BLINKIT, product_id="1", title="Amul Salted Butter", brand="Amul", variant_text="100 g", selling_price=60),
        ProductListing(platform=Platform.ZEPTO, product_id="2", title="Amul Unsalted Butter", brand="Amul", variant_text="100 g", selling_price=62),
        ProductListing(platform=Platform.BLINKIT, product_id="3", title="Amul Garlic & Herbs Butter", brand="Amul", variant_text="100 g", selling_price=65),
        ProductListing(platform=Platform.BLINKIT, product_id="4", title="Coca-Cola Soft Drink", brand="Coca-Cola", variant_text="750 ml", selling_price=40),
        ProductListing(platform=Platform.ZEPTO, product_id="5", title="Coca-Cola Zero Sugar Soft Drink", brand="Coca-Cola", variant_text="750 ml", selling_price=40),
        ProductListing(platform=Platform.BLINKIT, product_id="6", title="Amul Taaza Toned Milk", brand="Amul", variant_text="500 ml", selling_price=29),
        ProductListing(platform=Platform.ZEPTO, product_id="7", title="Amul Gold Full Cream Milk", brand="Amul", variant_text="500 ml", selling_price=35),
    ]
    groups = group_listings(listings)
    assert len(groups) == 7


def test_matcher_prefers_in_stock_over_cheaper_oos():
    listings = [
        normalize_listing(
            ProductListing(
                platform=Platform.BLINKIT,
                product_id="b1",
                title="Tata Salt",
                brand="Tata",
                variant_text="1 kg",
                selling_price=25.0,
                in_stock=False,
            )
        ),
        normalize_listing(
            ProductListing(
                platform=Platform.ZEPTO,
                product_id="z1",
                title="Tata Salt",
                brand="Tata",
                variant_text="1 kg",
                selling_price=28.0,
                in_stock=True,
            )
        ),
    ]
    groups = group_listings(listings, query="tata salt")
    assert len(groups) == 1
    assert groups[0].best_platform == Platform.ZEPTO
    assert groups[0].best_price == 28.0


def test_matcher_merges_coca_cola_pet_diet_and_zero_while_blocking_flavors():
    listings = [
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="bk-reg",
            title="Coca-Cola Soft Drink",
            brand="Coca-Cola",
            variant_text="750 ml",
            selling_price=38.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-reg",
            title="Coca-Cola PET| Cola Sparkling Soft Drink | The Coca-Cola Company",
            brand="Coca Cola",
            variant_text="750 ml",
            selling_price=40.0,
        ),
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="bk-diet",
            title="Coca-Cola Diet Coke Soft Drink",
            brand="Coca-Cola",
            variant_text="330 ml",
            selling_price=40.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-diet",
            title="Diet Coke Can | Cola Sparkling Soft Drink | The Coca-Cola Company",
            brand="Diet Coke",
            variant_text="330 ml",
            selling_price=38.0,
        ),
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="bk-zero",
            title="Coca-Cola Zero Sugar Soft Drink",
            brand="Coca-Cola",
            variant_text="300 ml",
            selling_price=40.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-zero",
            title="Coca Cola Zero Sugar Can| Cola Sparkling Soft Drink | The Coca Cola Company",
            brand="Coke Zero",
            variant_text="300 ml",
            selling_price=39.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-vanilla",
            title="Coca-Cola Vanilla Soft Drink Can | Classic Vanilla Taste",
            brand="Coca-Cola US",
            variant_text="320 ml",
            selling_price=120.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-plus",
            title="Coca Cola Plus",
            brand="Coca-Cola US",
            variant_text="320 ml",
            selling_price=140.0,
        ),
    ]

    groups = group_listings(listings, query="Coca Cola")
    id_sets = [frozenset(i.product_id for i in g.listings) for g in groups]

    assert frozenset({"bk-reg", "zp-reg"}) in id_sets
    assert frozenset({"bk-diet", "zp-diet"}) in id_sets
    assert frozenset({"bk-zero", "zp-zero"}) in id_sets
    assert frozenset({"zp-vanilla"}) in id_sets
    assert frozenset({"zp-plus"}) in id_sets


def test_matcher_handles_zero_cholesterol_and_guards_maggi_and_kool_variants():
    listings = [
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="bk-slim",
            title="Amul Slim 'n' Trim Skimmed Milk (Zero Cholesterol)",
            brand="Amul",
            variant_text="1 ltr",
            selling_price=88.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-slim",
            title="Amul Slim Trim Skimmed Milk (Tetra Pack)",
            brand="Amul",
            variant_text="1 ltr",
            selling_price=86.0,
        ),
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="bk-gold",
            title="Amul Gold Milk",
            brand="Amul",
            variant_text="1 ltr",
            selling_price=86.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-kool",
            title="Amul Gold Kool Exotic Rose Flavoured Milk",
            brand="Amul",
            variant_text="180 ml",
            selling_price=30.0,
        ),
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="bk-atta",
            title="Maggi Nutrilicious Veg Atta Noodles Made with Only Atta Flour",
            brand="Maggi Nutrilicious",
            variant_text="290 g",
            selling_price=100.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-atta",
            title="Maggi Veg Atta Noodles Made with Only Atta flour",
            brand="Maggi",
            variant_text="72.5 g",
            selling_price=28.0,
        ),
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="bk-double",
            title="Maggi Double Masala Instant Noodles",
            brand="Maggi",
            variant_text="95 g",
            selling_price=25.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-special",
            title="MAGGI 2-Minute Special Masala Instant Noodles",
            brand="Maggi",
            variant_text="70 g",
            selling_price=18.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="zp-cafe",
            title="Plain Maggi",
            brand="Zepto Cafe",
            variant_text="250 g",
            selling_price=39.0,
        ),
    ]

    groups = group_listings(listings)
    id_sets = [frozenset(i.product_id for i in g.listings) for g in groups]

    assert frozenset({"bk-slim", "zp-slim"}) in id_sets
    assert frozenset({"bk-atta", "zp-atta"}) in id_sets
    assert frozenset({"bk-gold"}) in id_sets
    assert frozenset({"zp-kool"}) in id_sets
    assert frozenset({"bk-double"}) in id_sets
    assert frozenset({"zp-special"}) in id_sets
    assert frozenset({"zp-cafe"}) in id_sets


def test_matcher_merges_instamart_snack_boilerplate_across_platforms() -> None:
    listings = [
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="b1",
            title="Kurkure Masala Munch",
            brand="Kurkure",
            variant_text="75 g",
            selling_price=20.0,
        ),
        ProductListing(
            platform=Platform.ZEPTO,
            product_id="z1",
            title="Kurkure Masala Munch Combo",
            brand="Kurkure",
            variant_text="3 x 80 g",
            selling_price=54.0,
        ),
        ProductListing(
            platform=Platform.INSTAMART,
            product_id="i1",
            title="Kurkure Namkeen Crunchy Snacks (Masala Munch)",
            brand="Kurkure",
            variant_text="80 g x 3",
            selling_price=45.0,
        ),
        ProductListing(
            platform=Platform.INSTAMART,
            product_id="i2",
            title="Kurkure Namkeen Crunchy Snacks (Chilli Chatka)",
            brand="Kurkure",
            variant_text="78.9 g x 3",
            selling_price=54.0,
        ),
        ProductListing(
            platform=Platform.BLINKIT,
            product_id="b2",
            title="Kurkure Chilli Chatka Crisps",
            brand="Kurkure",
            variant_text="78.9 g",
            selling_price=20.0,
        ),
    ]

    groups = group_listings(listings, query="kurkure")
    assert len(groups) == 2

    by_platforms = [sorted({item.platform for item in g.listings}) for g in groups]
    assert [Platform.BLINKIT, Platform.INSTAMART, Platform.ZEPTO] in by_platforms
    assert [Platform.BLINKIT, Platform.INSTAMART] in by_platforms
