import pytest

from wohnradius import areas, asking, core, server


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path / "data")
    monkeypatch.setattr(core, "DOWNLOADS", tmp_path / "data" / "dl")
    return tmp_path


def square(name, parent, west, south, east, north):
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    url = f"https://download.geofabrik.de/europe/germany/{name}-latest.osm.pbf"
    return {
        "type": "Feature",
        "properties": {"id": name.split("/")[-1], "parent": parent, "urls": {"pbf": url}},
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }


INDEX = {
    "features": [
        square("germany", "europe", 5, 47, 15, 55),
        square("bayern", "germany", 9, 47, 14, 51),
        square("bayern/franken", "bayern", 9, 49, 14, 51),
        square("bayern/sueden", "bayern", 9, 47, 14, 49),
        square("hessen", "germany", 7, 49, 9, 51),
        square("tirol", "austria", 9, 46, 14, 47.5),
    ]
}


def test_only_the_needed_regional_maps_are_taken():
    assert areas.map_sources(50, 11.5, INDEX) == ["bayern/franken"]
    assert areas.map_sources(49, 9.2, INDEX) == ["bayern/franken", "bayern/sueden", "hessen"]
    assert areas.map_sources(47.6, 11.5, INDEX) == ["bayern/sueden"]


def hit(**more):
    address = {"road": "Hauptstraße", "house_number": "5", "town": "Markt", "postcode": "80000", "country_code": "de"}
    address["county"] = "Landkreis Dorfen"
    return {"lat": "50.0", "lon": "11.5", "address": {**address, "state": "Bayern", "ISO3166-2-lvl4": "DE-BY"} | more}


def test_addresses():
    found = areas.read_hits([hit(), hit(), hit(country_code="at", road="Anders")], "Hauptstraße 5, Markt")
    assert len(found) == 1
    assert (found[0]["name"], found[0]["detail"], found[0]["exact"]) == (
        "Hauptstraße 5",
        "80000 Markt, Landkreis Dorfen",
        True,
    )
    assert not areas.read_hits([hit(house_number=None)], "Hauptstraße 5, Markt")[0]["exact"]
    assert areas.read_hits([hit(house_number=None)], "Hauptstraße, 80000 Markt")[0]["exact"]


def test_an_area_is_made_once(home, monkeypatch):
    monkeypatch.setattr(areas, "_maps_index", lambda: INDEX)
    place = areas.read_hits([hit()], "Hauptstraße 5")[0]
    assert areas.existing(place["lat"], place["lon"]) is None
    cid = areas.create(place)
    c = core.city(cid)
    assert cid == "markt" and c["osm_sources"] == ["bayern/franken"] and c["holiday_region"] == "DE-BY"
    assert areas.existing(50.05, 11.55) == "markt"
    assert areas.existing(50.5, 11.5) is None
    assert areas.create({**place, "lat": 49.5}) == "markt-2"
    with pytest.raises(core.Problem):
        areas.create({**place, "lat": 41.9, "lon": 12.5})


def test_asking_prices_can_be_switched_off(home):
    assert asking.switched_on("markt")
    asking.switch("markt", False)
    assert not asking.switched_on("markt") and asking.for_area("markt", []) == {}
    assert asking.switched_on("other")
    asking.switch("markt", True)
    assert asking.switched_on("markt")


def test_unfinished_workplaces_are_offered_again(home, monkeypatch):
    core.add_workplace("munich", "Office", 48.1, 11.5)
    assert [w["label"] for w in server.status()["unfinished"]] == ["Office"]


def test_progress():
    p = core.Progress([("a", "A"), ("b", "B"), ("c", "C")])
    p.start("b")
    p.tell("5 of 10 MB", 0.5)
    assert [(s["state"], s["part"]) for s in p.steps] == [("done", None), ("now", 0.5), ("waiting", None)]
    p.finish()
    assert {s["state"] for s in p.steps} == {"done"}
