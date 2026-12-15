import numpy as np
import pytest
from pyproj import Transformer

from wohnradius import core, prices

HOME = {"id": 1, "name": "Dorf", "town": "Markt", "lat": 52.4, "lon": 13.1, "city": False}


def cells_around(place, rows):
    x, y = Transformer.from_crs(4326, 3035, always_xy=True).transform(place["lon"], place["lat"])
    return np.array([(x + dx, y, rent, flats) for dx, rent, flats in rows])


def test_census_file_is_read_with_decimal_commas():
    text = (
        "GITTER_ID_100m;x_mp_100m;y_mp_100m;durchschnMieteQM;AnzahlWohnungen;werterlaeuternde_Zeichen\n"
        "a;4341150;2691750;6,26;3;\nb;4341250;2691750;-;3;\nc;4341350;2691750;12,50;10;KLAMMERN\n"
    )
    cells = prices.read_census(text.splitlines())
    assert cells.tolist() == [[4341150, 2691750, 6.26, 3], [4341350, 2691750, 12.5, 10]]


def test_rent_is_weighted_by_flats():
    cells = cells_around(HOME, [(0, 10, 90), (100, 20, 10), (9000, 99, 999)])
    assert prices.census_rents([HOME], cells)[1] == {"rent": 11.0, "rent_flats": 100, "rent_radius": 900}


def test_rent_looks_further_out_when_few_flats_are_near():
    cells = cells_around(HOME, [(0, 10, 20), (1200, 10, 50)])
    assert prices.census_rents([HOME], cells)[1]["rent_radius"] == 1500
    assert prices.census_rents([HOME], cells[:1]) == {}


def square(lon, lat, size):
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [lon - size, lat - size],
                [lon + size, lat - size],
                [lon + size, lat + size],
                [lon - size, lat + size],
                [lon - size, lat - size],
            ]
        ],
    }


def test_land_value_uses_the_zone_of_the_place_and_ignores_dense_blocks():
    zones = {
        "year": 2026,
        "zones": [
            {"eur": 300, "gfz": None, "geometry": square(13.1, 52.4, 0.005)},
            {"eur": 900, "gfz": None, "geometry": square(13.11, 52.4, 0.002)},
            {"eur": 5000, "gfz": 2.5, "geometry": square(13.1, 52.4, 0.005)},
        ],
    }
    c = {"id": "x", "land_values": "berlin-brandenburg"}
    assert prices.land_values(c, [HOME], zones) == {1: {"land": 300, "land_year": 2026}}
    assert prices.land_values(c, [{**HOME, "city": True}], zones)[1]["land"] == 600
    assert prices.land_values({"id": "y", "land_values": None}, [HOME], zones) == {}


@pytest.mark.parametrize("sep", [",", ";"])
def test_own_prices(sep):
    text = "town,place,rent_eur_m2,house_eur,note\nMarkt,,14.50,,\nMarkt,Dorf,,750000,seen in May\n"
    own = prices.read_own(text.replace(",", sep).splitlines())
    assert own == {
        ("markt", ""): {"own_rent": 14.5},
        ("markt", "dorf"): {"own_house": 750000, "own_note": "seen in May"},
    }


def test_own_prices_name_the_bad_line():
    with pytest.raises(core.Problem, match="line 2"):
        prices.read_own(["town,place,rent_eur_m2,house_eur,note", "Markt,,about 14,,"])
