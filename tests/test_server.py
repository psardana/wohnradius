import json
import threading
import urllib.error
import urllib.request

import pytest

from wohnradius import core, server, site


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "WEB", tmp_path / "web")
    monkeypatch.setattr(core, "DATA", tmp_path / "data")
    monkeypatch.setattr(core, "ROOT", tmp_path)
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "file.bin").write_bytes(bytes(range(100)))
    (tmp_path / "secret.txt").write_text("no")
    return tmp_path


@pytest.fixture
def url(home):
    httpd = server.make_server(0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def call(url, body=None, **headers):
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        headers.setdefault("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers)) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_byte_ranges(url):
    assert call(url + "/file.bin", Range="bytes=10-19") == (206, bytes(range(10, 20)))
    assert call(url + "/file.bin", Range="bytes=90-") == (206, bytes(range(90, 100)))
    assert call(url + "/file.bin", Range="bytes=200-300")[0] == 416


def test_files_outside_the_page_are_not_served(url):
    assert call(url + "/../secret.txt")[0] == 404


def test_other_websites_cannot_use_the_server(url):
    assert call(url + "/api/status", Host="evil.example")[0] == 403
    assert call(url + "/api/pins/remove", {"city": "munich", "id": 1}, Origin="https://evil.example")[0] == 403
    assert call(url + "/api/pins/remove", {"city": "munich", "id": 1}, **{"Content-Type": "text/plain"})[0] == 403


def test_bad_requests_get_a_message(url):
    assert "Search for the address" in json.loads(call(url + "/api/workplaces", {"id": "7"})[1])["error"]
    assert "street" in json.loads(call(url + "/api/find", {"address": "x"})[1])["error"]
    assert call(url + "/api/workplaces/resume", {"city": "../x", "slug": "y"})[0] == 400
    assert call(url + "/api/pins?city=../x")[0] == 400
    assert call(url + "/api/nothing", {})[0] == 404


def test_pins_are_saved_and_removed(url, home):
    core.save_json([{"id": 1}, {"id": 2}], home / "data" / "munich" / "pins.json")
    assert call(url + "/api/pins/remove", {"city": "munich", "id": 1})[0] == 200
    assert json.loads(call(url + "/api/pins?city=munich")[1]) == [{"id": 2}]


def test_a_removed_workplace_takes_its_times_along(url, home):
    core.add_workplace("munich", "Office", 48.1, 11.5)
    core.save_json([{"id": 1, "times": {"office": {"pm": 5}, "other": {}}}], home / "data" / "munich" / "pins.json")
    assert call(url + "/api/workplaces/remove", {"city": "munich", "slug": "office"})[0] == 200
    assert json.loads(call(url + "/api/pins?city=munich")[1]) == [{"id": 1, "times": {"other": {}}}]


def test_the_demo_holds_nothing_personal(home):
    place = {"id": 7, "name": "Dorf", "town": "Markt", "price": {"rent": 10}}
    core.save_json({"built": "2026-01-01", "places": [place], "stations": []}, home / "data" / "munich" / "base.json")
    osm_dir = home / "data" / "munich" / "osm"
    osm_dir.mkdir()
    import gzip

    for layer in ("rail", "roads"):
        with gzip.open(osm_dir / f"{layer}.json.gz", "wt") as f:
            f.write("[]")
    (home / "data" / "munich" / "prices.csv").write_text(
        "town,place,rent_eur_m2,house_eur,note\nMarkt,,99,,secret note\n"
    )
    (home / "web" / "tiles").mkdir()
    (home / "web" / "tiles" / "munich.pmtiles").write_bytes(b"x")
    example = core.city("munich")["examples"][0]
    core.add_workplace("munich", example["label"], example["lat"], example["lon"], example["slug"], True)
    core.add_workplace("munich", "My secret employer", 48.1, 11.5)
    for w in core.workplaces("munich"):
        core.save_json({"day": "2026-01-13", "places": {}}, core.workplace_dir("munich", w["slug"], "times.json"))
    site.update("munich")
    assert "secret" in (home / "web" / "data" / "munich" / "city.json").read_text()

    target, made = site.demo("site")
    text = " ".join(p.read_text() for p in target.rglob("*json"))
    assert made == 1 and "secret" not in text and "99" not in text
    assert len(list((target / "data" / "munich").glob("work-*.json"))) == 1


def test_the_demo_does_not_overwrite_a_strange_folder(home):
    (home / "precious").mkdir()
    with pytest.raises(core.Problem):
        site.demo("precious")


def test_a_failed_demo_keeps_the_old_one(home):
    old = home / "site"
    old.mkdir()
    (old / ".wohnradius-demo").touch()
    with pytest.raises(core.Problem):
        site.demo("site")
    assert (old / ".wohnradius-demo").exists()


def test_a_path_is_not_a_city(home):
    (home / "web" / "x.json").write_text('{"name": "x"}')
    with pytest.raises(core.Problem, match="Unknown city"):
        core.city("../web/x")


def test_oversized_bodies_are_refused(url):
    assert call(url + "/api/pins", {"city": "munich", "address": "x" * 30000})[0] == 413
