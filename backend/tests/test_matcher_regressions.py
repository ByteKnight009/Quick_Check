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
