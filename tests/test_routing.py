import datetime

from wohnradius import commute, routing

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
