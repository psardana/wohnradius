import datetime
import zipfile

import pytest

from wohnradius import gtfs

TUESDAY = datetime.date(2026, 6, 2)
FILES = {
    "agency.txt": "agency_id,agency_name\nA,Bahn\nB,Elsewhere\n",
    "routes.txt": "route_id,agency_id,route_short_name,route_type\ns1,A,S1,109\nre,A,RE5,2\nbus,A,200,3\nfar,B,RE9,2\n",
    "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
    "wk,1,1,1,1,1,0,0,20260601,20260705\nsun,0,0,0,0,0,0,1,20260601,20260705\n",
    "calendar_dates.txt": "service_id,date,exception_type\nwk,20260609,2\nsun,20260609,1\n",
    "stops.txt": "stop_id,stop_name,stop_lat,stop_lon,parent_station\n"
    "P,Dorf,48.30,11.50,\nd,Dorf,48.30,11.50,P\nc,Stadt,48.10,11.50,\nx,Weit,53.00,9.00,\ny,Weiter,53.10,9.00,\n",
    "trips.txt": "route_id,service_id,trip_id\n"
    + "".join(f"s1,wk,in{i}\n" for i in range(5))
    + "s1,wk,out\nre,sun,r1\nbus,wk,b1\nfar,wk,f1\n",
    "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
    + "".join(f"in{i},07:{i}0:00,07:{i}0:00,d,1\nin{i},07:{i}9:00,07:{i}9:00,c,2\n" for i in range(5))
    + "out,08:00:00,08:00:00,c,1\nout,08:20:00,08:20:00,d,2\n"
    + "r1,07:00:00,07:00:00,d,1\nr1,07:10:00,07:10:00,c,2\n"
    + "b1,07:00:00,07:00:00,d,1\nb1,07:30:00,07:30:00,c,2\n"
    + "f1,07:00:00,07:00:00,x,1\nf1,07:30:00,07:30:00,y,2\n",
}


@pytest.fixture
def feed(tmp_path):
    path = tmp_path / "feed.zip"
    with zipfile.ZipFile(path, "w") as z:
        for name, text in FILES.items():
            z.writestr(name, text)
    return path


def test_cut_keeps_whole_trips_and_drops_the_rest(feed, tmp_path):
    out = tmp_path / "cut.zip"
    assert gtfs.cut(feed, out, (11, 48, 12, 49)) == 8
    with zipfile.ZipFile(out) as z:
        ids = lambda name, key: {r[key] for r in gtfs.rows(z, name)}  # noqa: E731
        assert ids("stops.txt", "stop_id") == {"P", "d", "c"}  # the parent station stays
        assert ids("routes.txt", "route_id") == {"s1", "re", "bus"}
        assert ids("agency.txt", "agency_id") == {"A"}


def test_stations_count_only_trains_towards_the_city(feed):
    found = gtfs.stations(feed, TUESDAY, lambda lat, lon: 48.0 < lat < 48.2)
    assert [s["name"] for s in found] == ["Dorf"]
    assert found[0]["lines"] == ["S1"] and found[0]["urban"]
    assert found[0]["peak"] == 2.0  # five trains in 2.5 hours; the outbound one does not count
    assert found[0]["off"] == 0


def test_exceptions_change_the_service_of_a_day(feed):
    with zipfile.ZipFile(feed) as z:
        assert gtfs._active(z, TUESDAY) == {"wk"}
        assert gtfs._active(z, datetime.date(2026, 6, 9)) == {"sun"}


def test_last_day_is_inside_the_calendar_weeks(feed):
    assert datetime.date(2026, 6, 28) <= gtfs.last_day(feed) <= datetime.date(2026, 7, 6)


@pytest.mark.parametrize(
    "kind,rail",
    [
        ("2", True),
        ("109", True),
        ("1", True),
        ("402", True),
        ("3", False),
        ("0", False),
        ("700", False),
        ("900", False),
        ("", False),
    ],
)
def test_rail_types(kind, rail):
    assert gtfs.is_rail(kind) is rail


def test_long_distance_trains_are_recognised_by_name():
    rail = lambda name, kind="2": gtfs.is_long_distance({"route_short_name": name, "route_type": kind})  # noqa: E731
    assert all(map(rail, ["ICE 28", "IC 17", "FLX20", "RJ", "EC 95"]))
    assert not any(map(rail, ["RE1", "RB10", "S7", "U6", "ERB", "IRE 3"]))
    assert not rail("EN", "3")


def test_station_names_lose_their_decoration():
    names = ["S Bernau Bhf", "Falkensee Gl. 2", "Bernau(b Berlin)", "S+U Pankow", "Bahnhof, Halbe", "Ulm"]
    assert [gtfs.station_name(n) for n in names] == ["Bernau", "Falkensee", "Bernau", "Pankow", "Halbe", "Ulm"]


def test_one_station_with_two_names_is_merged():
    one = {"name": "S Bernau Bhf", "lat": 52.6755, "lon": 13.5918, "lines": ["S2"], "urban": True, "peak": 3, "off": 3}
    two = {"name": "Bernau(b Berlin)", "lat": 52.6754, "lon": 13.5919, "lines": ["RE3"], "urban": False}
    far = {"name": "Bernau", "lat": 47.8, "lon": 12.4, "lines": ["RE5"], "urban": False, "peak": 1, "off": 1}
    found = gtfs.merge([one, {**two, "peak": 2, "off": 2}, far])
    assert len(found) == 2 and len({s["name"] for s in found}) == 2
    assert {"S2", "RE3"} in [set(s["lines"]) for s in found]
