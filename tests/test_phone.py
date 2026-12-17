import json
import urllib.error
import urllib.request

import pytest
from test_server import call, home, url  # noqa: F401 - fixtures

from wohnradius import core, phone


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


@pytest.fixture
def door(home):  # noqa: F811
    (home / "web" / "index.html").write_text("map")
    phone.start(0)
    saved = core.load_json(home / "data" / "phone.json")
    yield f"http://127.0.0.1:{saved['port']}", saved["code"]
    phone.stop()


def scan(base, code):
    try:
        urllib.request.build_opener(Stay).open(f"{base}/?code={code}")
    except urllib.error.HTTPError as e:
        return e.code, (e.headers.get("Set-Cookie") or "").split(";")[0]


def test_only_a_scanned_phone_gets_in(door):
    base, code = door
    for path in ("/", "/file.bin", "/api/status", "/api/pins?city=munich"):
        assert call(base + path)[0] == 403
        assert call(base + path, Cookie="wohnradius=wrong")[0] == 403
    assert scan(base, "wrong") == (403, "")
    status, cookie = scan(base, code)
    assert status == 303
    assert call(base + "/", Cookie=cookie) == (200, b"map")
    assert json.loads(call(base + "/api/status", Cookie=cookie)[1])["phone"]
    assert call(base + "/file.bin", Cookie=cookie, Range="bytes=1-2")[0] == 206


def test_a_phone_cannot_change_the_set_up_or_read_the_code(door):
    base, code = door
    cookie = scan(base, code)[1]
    for path in ("/api/workplaces/remove", "/api/workplaces", "/api/find", "/api/phone"):
        assert call(base + path, {"city": "munich"}, Cookie=cookie)[0] == 403
    assert call(base + "/api/phone", Cookie=cookie)[0] == 403
    pin = {"city": "munich", "id": 1}
    assert call(base + "/api/pins/remove", pin, Cookie=cookie)[0] == 200
    assert call(base + "/api/pins/remove", pin, Cookie=cookie, Origin="http://evil.example")[0] == 403
    assert call(base + "/api/pins/remove", pin)[0] == 403


def test_switching_it_off_and_on_needs_a_new_code(url, home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(phone, "_address", lambda: "192.168.1.5")
    assert json.loads(call(url + "/api/phone")[1]) == {"on": False}
    first = json.loads(call(url + "/api/phone", {"on": True})[1])
    assert first["on"] and first["svg"].startswith("<svg")
    code = core.load_json(home / "data" / "phone.json")["code"]
    assert json.loads(call(url + "/api/phone", {"on": False})[1]) == {"on": False}
    call(url + "/api/phone", {"on": True})
    assert core.load_json(home / "data" / "phone.json")["code"] != code
    phone.stop()
