import datetime
import subprocess

import pytest

from wohnradius import commute, core, routing

DAY = datetime.date(2026, 6, 2)  # summer time: 9:00 is 7:00 UTC


def trip(start, end, minutes, changes=0):
    return {
        "startTime": f"2026-06-02T{start}:00Z",
        "endTime": f"2026-06-02T{end}:00Z",
        "duration": minutes * 60,
        "transfers": changes,
        "legs": [
            {"mode": "WALK", "duration": 20, "from": {"name": "START"}, "to": {"name": "A"}},
            {
                "mode": "SUBURBAN",
                "duration": minutes * 60,
                "routeShortName": "S1",
                "from": {"name": "A"},
                "to": {"name": "B"},
            },
        ],
    }


def test_morning_takes_the_fastest_trip_that_arrives_in_the_hour(monkeypatch):
    trips = [
        trip("05:00", "05:20", 20),
        trip("06:00", "06:40", 40),
        trip("06:10", "06:45", 35),
        trip("06:50", "07:05", 15),
    ]
    monkeypatch.setattr(routing, "plan", lambda *a, **k: trips)
    best = routing.morning((0, 0), (1, 1), DAY)
    assert (best["t"], best["dep"], best["arr"]) == (35, "08:10", "08:45")
    assert best["legs"] == [{"m": "SUBURBAN", "line": "S1", "from": "A", "to": "B", "min": 35}]  # no zero-minute walk


def test_morning_falls_back_to_an_earlier_arrival(monkeypatch):
    monkeypatch.setattr(routing, "plan", lambda *a, **k: [trip("04:00", "05:00", 60)])
    assert routing.morning((0, 0), (1, 1), DAY)["t"] == 60
    monkeypatch.setattr(routing, "plan", lambda *a, **k: [])
    assert routing.morning((0, 0), (1, 1), DAY) is None


MUNICH = (48.14, 11.57)


def hit(name, number, town, lat, lon, score=-30.0, postcode="80331", kind="ADDRESS", district="Landkreis München"):
    areas = [{"name": district}, {"name": town, "default": True}]
    return {
        "type": kind,
        "name": f"{name} {number}".strip(),
        "houseNumber": number,
        "zip": postcode,
        "lat": lat,
        "lon": lon,
        "score": score,
        "areas": areas,
    }


def test_an_address_needs_its_own_town_and_number():
    hits = [
        hit("Rosenheimer Straße", "52", "München", 48.129, 11.593, -39),
        hit("Rosenheimer Straße", "5", "Aying", 47.943, 11.795, -36),
        hit("Rosenheimer Straße", "5", "München", 48.131, 11.591, -34),
    ]
    assert routing.pick("Rosenheimer Straße 5, München", hits, MUNICH)["name"] == "Rosenheimer Straße 5, München"
    assert routing.pick("Rosenheimer Str. 5, Aying", hits, MUNICH)["name"] == "Rosenheimer Straße 5, Aying"
    assert routing.pick("Rosenheimer Straße 5, Hamburg", hits, MUNICH) is None
    assert routing.pick("Rosenheimer Straße 7, München", hits, MUNICH) is None


def test_a_postcode_decides_between_streets_of_the_same_name():
    hits = [
        hit("Bahnhofstraße", "1", "Moosburg", 48.471, 11.931, postcode="85368", district="Landkreis Freising"),
        hit("Bahnhofstraße", "1", "Freising", 48.4, 11.742, postcode="85354", district="Landkreis Freising"),
    ]
    assert routing.pick("Bahnhofstraße 1, 85354 Freising", hits, MUNICH)["name"] == "Bahnhofstraße 1, Freising"
    assert routing.pick("Bahnhofstraße 1, Freising", hits, MUNICH)["name"] == "Bahnhofstraße 1, Freising"


def test_weak_and_far_matches_are_refused():
    weak = hit("Giggenbachstraße", "", "Augsburg", 48.383, 10.878, score=41.5)
    far = hit("Marienplatz", "8", "Görlitz", 51.15, 14.98)
    assert routing.pick("Gibtsnichtstraße 999, Nirgendwo", [weak], MUNICH) is None
    assert routing.pick("Gibtsnichtstraße 999", [weak], MUNICH) is None
    assert routing.pick("Marienplatz 8", [far], MUNICH) is None


def test_stations_are_found_without_a_number():
    stop = hit("Garching, Forschungszentrum", "", "Garching bei München", 48.265, 11.671, kind="STOP")
    assert routing.pick("Garching-Forschungszentrum", [stop], MUNICH)["lat"] == 48.265


def test_park_and_ride_prefers_a_station_with_parking():
    with_lot, without = {"name": "Lot", "pr_lots": 1}, {"name": "None", "pr_lots": 0}
    best = commute.park_and_ride([(with_lot, 5, 4, 30), (without, 4, 3, 30)])
    assert best == {"t": 44, "st": "Lot", "drive": 6, "km": 4, "train": 30}
    assert commute.park_and_ride([(with_lot, 1, 0.5, 30)]) is None  # close enough to walk


def test_a_number_in_the_street_name_is_not_the_house_number():
    street = hit("Straße des 17. Juni", "", "Berlin", 52.514, 13.35, postcode="10623")
    house = hit("Straße des 17. Juni", "135", "Berlin", 52.512, 13.327, -20, postcode="10623")
    berlin = (52.52, 13.4)
    assert routing.pick("Straße des 17. Juni 135, Berlin", [street, house], berlin)["lat"] == 52.512
    assert routing.pick("Straße des 17. Juni 135, 10623 Berlin", [street], berlin) is None
    assert routing.pick("Straße des 17. Juni, Berlin", [street, house], berlin)["lat"] == 52.514


def test_house_number_ranges():
    hits = [hit("Musterstraße", "12-14", "München", 48.13, 11.59)]
    assert routing.pick("Musterstraße 12, München", hits, MUNICH)
    assert routing.pick("Musterstraße 12-14, München", hits, MUNICH)
    assert routing.pick("Musterstraße 13, München", hits, MUNICH) is None


def test_a_silent_router_is_a_failure_and_not_a_missing_connection(monkeypatch):
    monkeypatch.setattr(routing, "_url", lambda: "http://127.0.0.1:9")
    monkeypatch.setattr(routing.time, "sleep", lambda s: None)
    with pytest.raises(core.Problem, match="did not answer"):
        commute.to_point({}, MUNICH, (48.2, 11.6), datetime.date(2026, 12, 22))
    with pytest.raises(core.Problem, match="did not answer"):
        routing.geocode("Marienplatz 8, München", MUNICH)


def test_a_reused_process_number_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    other = subprocess.Popen(["sleep", "30"])
    try:
        core.save_json({"pid": other.pid, "city": "munich"}, tmp_path / "motis.pid")
        assert routing.running_city() is None
        routing.stop_motis()
        assert other.poll() is None
    finally:
        other.kill()


def test_the_packed_line_and_the_main_roads():
    assert routing.decode("_izlhA~rlgdF_{geC~ywl@_kwzCn`{nI") == [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]]
    steps = [
        {"length": 2.0},
        {"street_names": ["Landsberger Straße", "B 2"], "length": 1.4},
        {"street_names": ["A 96"], "length": 20.2},
        {"street_names": ["E 54", "A 96"], "length": 3.0},
        {"street_names": ["B 17"], "length": 0.3},
    ]
    assert routing.main_roads(steps) == [["B 2", 1], ["A 96", 23]]
