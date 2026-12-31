from app.services.normalizer import parse_quantity
from app.schemas.product import Platform, ProductListing
from app.services.matcher import group_listings


def _item(
    platform: Platform,
    pid: str,
    title: str,
    brand: str,
    variant: str,
    price: float,
) -> ProductListing:
    return ProductListing(
        platform=platform,
        product_id=pid,
        title=title,
        brand=brand,
        variant_text=variant,
        selling_price=price,
        in_stock=True,
    )


def test_cetaphil_oily_and_gentle_cleansers_stay_separate() -> None:
    listings = [
        _item(Platform.ZEPTO, "z1", "Cetaphil Gentle Skin Cleanser Face Wash", "Cetaphil", "118 ml", 376),
        _item(Platform.BLINKIT, "b1", "Cetaphil Gentle Skin Cleanser", "Cetaphil", "118 ml", 377),
        _item(Platform.BLINKIT, "b2", "Cetaphil Oily Skin Cleanser", "Cetaphil", "118 ml", 529),
        _item(Platform.INSTAMART, "i2", "Cetaphil Oily Skin Cleanser", "Cetaphil", "118 ml", 529),
        _item(Platform.ZEPTO, "z2", "Cetaphil Oily Skin Cleanser Face wash", "Cetaphil", "118 ml", 528),
    ]
    groups = group_listings(listings, query="Cetaphil")
    assert len(groups) == 2
    by_size = sorted(groups, key=lambda g: len(g.listings))
    assert {i.product_id for i in by_size[0].listings} == {"z1", "b1"}
    assert {i.product_id for i in by_size[1].listings} == {"b2", "i2", "z2"}


def test_cetaphil_sunscreen_syndet_and_baby_bar_merge_across_apps() -> None:
    listings = [
        _item(Platform.ZEPTO, "zs", "Cetaphil Sun SPF 50+ Light Gel", "Cetaphil", "50 ml", 1112),
        _item(Platform.BLINKIT, "bs", "Cetaphil Light Sunscreen Gel", "Cetaphil", "50 ml", 1066),
        _item(Platform.ZEPTO, "zb", "Cetaphil Cleansing And Moisturising Syndet Bar", "Cetaphil", "75 g", 193),
        _item(Platform.INSTAMART, "ib", "Cetaphil Cleansing & Moisturizing Syndet Bathing Bar", "Cetaphil", "75 g", 224),
        _item(Platform.BLINKIT, "bb", "Cetaphil Cleansing & Moisturising Syndet Soap Bar", "Cetaphil", "4 x 100 g", 692),
        _item(Platform.BLINKIT, "bm", "Cetaphil Mild Bar Baby Soap", "Cetaphil", "75 g", 236),
        _item(Platform.ZEPTO, "zm", "Cetaphil Baby Mild Bar", "Cetaphil", "75 g", 217),
    ]
    groups = group_listings(listings, query="Cetaphil")
    assert len(groups) == 3
    id_sets = [{i.product_id for i in g.listings} for g in groups]
    assert {"zs", "bs"} in id_sets
    assert {"zb", "ib", "bb"} in id_sets
    assert {"bm", "zm"} in id_sets


def test_lays_chile_lemon_merges_with_chilli_lemon() -> None:
    listings = [
        _item(Platform.ZEPTO, "zl", "Lay's Chile Lemon Flavour | Crunchy Potato Chips", "Lay's", "48 g", 19),
        _item(Platform.BLINKIT, "bl", "Lay's Chilli Lemon Potato Chips", "Lay's", "48 g", 20),
    ]
    groups = group_listings(listings, query="Lays")
    assert len(groups) == 1
    assert {i.product_id for i in groups[0].listings} == {"zl", "bl"}
def test_oily_skin_cleanser_cross_platform_variants_merge() -> None:
    listings = [
        _item(
            Platform.INSTAMART,
            "ic",
            "CeraVe Foaming Cleanser For Normal to Oily Skin with 3 Essential Ceramides,Niacinamide & Hyaluronic Acid",
            "Cera Ve",
            "88 ml",
            503,
        ),
        _item(
            Platform.ZEPTO,
            "zc",
            "CeraVe Foaming Cleanser Face Wash For Oily Skin With Hyaluronic Acid, Ceramides & Niacinamide",
            "CeraVe",
            "88 ml",
            493,
        ),
        _item(Platform.BLINKIT, "bd", "The Derma Co 2 % Niacinamide Oily Skin Cleanser", "The Derma Co", "100 ml", 287),
        _item(Platform.ZEPTO, "zd", "The Derma Co 2% Niacinamide Oily Skin Cleanser", "The Derma Co", "125 ml", 352),
        _item(Platform.BLINKIT, "bh", "Hyphen Oil Control Daily Exfoliating Cleanser (For Oily Skin)", "Hyphen", "100 ml", 284),
        _item(Platform.ZEPTO, "zh", "HYPHEN Oil Control Daily Exfoliating Cleanser | For Oily Skin", "Hyphen", "100 ml", 282),
    ]
    groups = group_listings(listings, query="oily skin cleanser")
    assert len(groups) == 3
    id_sets = [{i.product_id for i in g.listings} for g in groups]
    assert {"ic", "zc"} in id_sets
    assert {"bd", "zd"} in id_sets
    assert {"bh", "zh"} in id_sets
def test_bigbasket_subtitle_merges_and_query_conflicts_demoted() -> None:
    listings = [
        _item(
            Platform.BIGBASKET,
            "bb_oily",
            "Oily Skin Cleanser - Combination To Oily, Sensitive Skin",
            "Cetaphil",
            "118 ml",
            529,
        ),
        _item(Platform.BLINKIT, "bl_oily", "Cetaphil Oily Skin Cleanser", "Cetaphil", "118 ml", 529),
        _item(Platform.ZEPTO, "zp_oily", "Cetaphil Oily Skin Cleanser Face wash", "Cetaphil", "236 ml", 954),
        _item(
            Platform.INSTAMART,
            "im_dry",
            "CeraVe Hydrating Cleanser For Normal to Dry Skin with 3 Essential Ceramides & Hyaluronic Acid",
            "Cera Ve",
            "236 ml",
            743,
        ),
        _item(Platform.BIGBASKET, "bb_hair", "Amla & Bhringraj Hair Cleanser", "Khadi Natural", "210 ml", 171.81),
        _item(Platform.INSTAMART, "im_gentle", "Cetaphil Gentle Skin Cleanser Face Wash", "Cetaphil", "118 ml", 395),
    ]
    groups = group_listings(listings, query="oily skin cleanser")
    # All 3 Cetaphil Oily listings merge into the #1 ranked group
    assert {i.product_id for i in groups[0].listings} == {"bb_oily", "bl_oily", "zp_oily"}
    # Dry, Gentle, and Hair cleansers stay separate and rank below the oily cleanser
    assert len(groups) == 4
    top_ids = {i.product_id for i in groups[0].listings}
    assert "im_dry" not in top_ids
    assert "bb_hair" not in top_ids
    assert "im_gentle" not in top_ids


def test_bigbasket_pack_of_n_uses_total_weight() -> None:
    bb_maggi = parse_quantity("280 g (Pack of 4)")
    assert bb_maggi.value == 280.0
    assert bb_maggi.pack_count == 4

    coke_combo = parse_quantity("1.25 ltr x 2")
    assert coke_combo.value == 2500.0
    assert coke_combo.pack_count == 2


def test_staples_tata_salt_and_amul_taaza_merge_across_platforms() -> None:
    salt_listings = [
        _item(Platform.ZEPTO, "zs", "Tata Iodised Salt", "Tata Salt", "1 kg", 28),
        _item(Platform.BLINKIT, "bs", "Tata Salt Vacuum Evaporated Iodised Salt", "Tata Salt", "1 kg", 28),
        _item(Platform.BIGBASKET, "bbs", "Vacuum Evaporated Iodized Salt", "Tata Salt", "1 kg", 28),
    ]
    salt_groups = group_listings(salt_listings, query="Tata salt")
    assert len(salt_groups) == 1
    assert {i.product_id for i in salt_groups[0].listings} == {"zs", "bs", "bbs"}

    milk_listings = [
        _item(Platform.BIGBASKET, "bbm", "Taaza Milk", "Amul", "500 ml", 30),
        _item(Platform.ZEPTO, "zm", "Amul Taaza Homogenised Toned Milk", "Amul", "500 ml", 30),
        _item(Platform.BLINKIT, "bm", "Amul Taaza Toned Milk", "Amul", "500 ml", 30),
    ]
    milk_groups = group_listings(milk_listings, query="Amul milk")
    assert len(milk_groups) == 1
    assert {i.product_id for i in milk_groups[0].listings} == {"bbm", "zm", "bm"}


def test_generic_staple_query_prefers_standard_over_specialty_variant() -> None:
    salt_listings = [
        _item(Platform.BLINKIT, "bs_lite", "Tata Salt Superlite (30% less sodium)", "Tata Salt", "1 kg", 79),
        _item(Platform.ZEPTO, "zs_lite", "Tata Salt Superlite (30% less sodium)", "Tata Salt", "1 kg", 79),
        _item(Platform.INSTAMART, "is_lite", "Tata Salt Superlite (30% less sodium)", "Tata Salt", "1 kg", 79),
        _item(Platform.ZEPTO, "zs_std", "Tata Iodised Salt", "Tata Salt", "1 kg", 28),
        _item(Platform.BIGBASKET, "bbs_std", "Vacuum Evaporated Iodized Salt", "Tata Salt", "1 kg", 28),
    ]
    generic_groups = group_listings(salt_listings, query="Tata salt")
    assert {i.product_id for i in generic_groups[0].listings} == {"zs_std", "bbs_std"}

    explicit_groups = group_listings(salt_listings, query="Tata salt superlite")
    assert {i.product_id for i in explicit_groups[0].listings} == {"bs_lite", "zs_lite", "is_lite"}

    maggi_listings = [
        _item(Platform.BLINKIT, "bm_dbl", "MAGGI Double Masala Noodles", "Maggi", "95 g", 25),
        _item(Platform.ZEPTO, "zm_dbl", "MAGGI Double Masala Noodles", "Maggi", "95 g", 25),
        _item(Platform.INSTAMART, "im_dbl", "MAGGI Double Masala Noodles", "Maggi", "95 g", 20),
        _item(Platform.BLINKIT, "bm_std", "Maggi 2-Minute Masala Noodles", "Maggi", "280 g", 56),
        _item(Platform.ZEPTO, "zm_std", "Maggi Masala Instant Noodles", "Maggi", "280 g", 58),
    ]
    maggi_groups = group_listings(maggi_listings, query="Maggi")
    assert {i.product_id for i in maggi_groups[0].listings} == {"bm_std", "zm_std"}


def test_tata_salt_merges_iodised_and_demotes_crystal() -> None:
    listings = [
        _item(Platform.BLINKIT, "bs", "Tata Salt", "Tata Salt", "1 kg", 28),
        _item(Platform.ZEPTO, "zs", "Tata Iodised Salt", "Tata Salt", "1 kg", 28),
        _item(Platform.INSTAMART, "is", "Tata Salt Vacuum Evaporated Iodised", "Tata Salt", "1 kg", 29),
        _item(Platform.BIGBASKET, "bbs", "Vacuum Evaporated Iodized Salt", "Tata Salt", "1 kg", 28),
        _item(Platform.INSTAMART, "ic", "Tata Crystal Salt", "Tata Salt", "1 kg", 21),
        _item(Platform.ZEPTO, "zc", "Tata Crystal Salt", "Tata Salt", "1 kg", 22),
    ]
    groups = group_listings(listings, query="Tata salt")
    assert len(groups) == 2
    assert {i.product_id for i in groups[0].listings} == {"bs", "zs", "is", "bbs"}
    assert {i.product_id for i in groups[1].listings} == {"ic", "zc"}
