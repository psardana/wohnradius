import pytest

from wohnradius import osm, places

GOOD = {
    "supermarket_m": 400,
    "supermarket_drive": 2,
    "forest_pct": 40,
    "park_pct": 12,
    "protected_pct": 40,
    "lake_m": 1000,
    "motorway_m": 9000,
    "rail_m": 5000,
    "airport_km": 40,
    "kita": 2,
    "kita_2km": 3,
    "primary_m": 500,
    "secondary_m": 900,
    "playground": 5,
    "pool_m": 800,
    "historic": 50,
}
BAD = {
    "supermarket_m": None,
    "supermarket_drive": None,
    "forest_pct": 0,
    "park_pct": 0,
    "protected_pct": 0,
    "lake_m": None,
    "motorway_m": 50,
    "rail_m": 20,
    "airport_km": 2,
    "kita": 0,
    "kita_2km": 0,
    "primary_m": 9000,
    "secondary_m": 20000,
    "playground": 0,
    "pool_m": None,
    "historic": 0,
}


def test_marks_span_the_whole_scale():
    assert set(places.scores(GOOD, 1000).values()) == {100}
    worst = places.scores(BAD, 500000)
    assert worst == {"shops": 0, "nature": 0, "quiet": 3, "family": 0, "historic": 0}


def test_a_supermarket_by_car_counts_less_with_distance():
    mark = lambda minutes: places.scores({**GOOD, "supermarket_m": 3000, "supermarket_drive": minutes}, 1)["shops"]  # noqa: E731
    assert mark(2) == 90 and mark(6) == 70 and mark(15) == 25 and mark(16) == 0


def test_no_motorway_in_the_region_counts_as_quiet():
    assert places.scores({**GOOD, "motorway_m": None}, 1000)["quiet"] == 100


@pytest.mark.parametrize(
    "tags,kind",
    [
        ({"name": "Grundschule am Park"}, "primary"),
        ({"name": "Goethe-Gymnasium"}, "secondary"),
        ({"name": "Schule", "isced:level": "1;2"}, "primary"),
        ({"name": "Schule", "isced:level": "2,3"}, "secondary"),
        ({"name": "Berufsschule"}, None),
        ({"name": "Musikschule Grundschule"}, None),
        ({}, None),
    ],
)
def test_school_kinds(tags, kind):
    assert osm.school_kind(tags) == kind


def test_categories():
    assert osm.categories({"amenity": "cafe", "shop": "bakery"}) == ["bakery", "cafe"]
    assert osm.categories({"historic": "church", "amenity": "school", "name": "Grundschule"}) == ["historic", "primary"]
    assert osm.categories({"historic": "wayside_cross"}) == []
