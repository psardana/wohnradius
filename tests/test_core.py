import datetime

import pytest

from wohnradius import core


def test_summer_time_changes_on_the_last_sunday():
    d = datetime.date
    assert core.utc_offset(d(2026, 3, 28)) == 1
    assert core.utc_offset(d(2026, 3, 29)) == 2
    assert core.utc_offset(d(2026, 10, 24)) == 2
    assert core.utc_offset(d(2026, 10, 25)) == 1


def test_local_and_utc_times_agree():
    day = datetime.date(2026, 7, 7)
    assert core.utc_iso(day, "09:00") == "2026-07-07T07:00:00Z"
    assert core.local_hm("2026-07-07T07:00:00Z") == "09:00"
    assert core.utc_iso(datetime.date(2026, 12, 1), "03:30", plus_days=1) == "2026-12-02T02:30:00Z"


def test_travel_day_skips_holidays():
    first, last = datetime.date(2026, 12, 23), datetime.date(2027, 1, 20)
    assert core.school_tuesday([["2026-12-24", "2027-01-08"]], first, last) == datetime.date(2027, 1, 12)
    assert core.school_tuesday([["2026-12-20", "2027-02-01"]], first, last) is None


def test_slugs_are_safe_folder_names():
    assert core.slugify("Straße der Einheit 5, Köln") == "strasse-der-einheit-5-koeln"
    assert core.slugify("../../etc") == "etc"
    assert core.slugify("!!!") == "workplace"


@pytest.mark.parametrize("slug", ["../x", "a/b", "", None, "A"])
def test_unsafe_workplace_names_are_refused(slug):
    with pytest.raises(core.Problem):
        core.workplace("munich", slug)


def test_distance():
    assert core.km(48.1372, 11.5755, 52.52, 13.405) == pytest.approx(504, abs=3)


def test_every_city_profile_is_complete():
    for cid in core.city_ids():
        c = core.city(cid)
        west, south, east, north = c["data_bbox"]
        for lat, lon in [c["centre"], c["airport"], *[(e["lat"], e["lon"]) for e in c["examples"]]]:
            assert south < lat < north and west < lon < east
        w, s, e, n = c["map_bounds"]
        assert w < e and s < n
        assert len({x["slug"] for x in c["examples"]}) == len(c["examples"])
