from wohnradius import asking

DISTRICT = """<title>Mietspiegel Landkreis Dorfen 2026 - Ø 12,87 €/m²</title>
<div class="fw-semibold text-dark mb-1">Markt a. d. Au</div> <div class="text-primary fw-bold">14,32 €/m²</div>
<div class="text-muted" style="x">1,574 Einträge</div>
<div class="fw-semibold text-dark mb-1">Weiler</div> <div class="text-primary fw-bold">20,00 €/m²</div>
<div class="text-muted" style="x">5 Einträge</div>"""

LAND = """<tr><td><a href="/deutschland/bayern/dorfen/markt"><!--[-->Markt a. d. Au<!--]--></a><!----></td><!---->
<td>1.576€ </td><td>0 m² </td></tr><p>liegen aktuell im Mittel zwischen <b>754 €/m²</b> und <b>1.130 €/m²</b></p>"""


def place(name, town, district, **more):
    return {
        "name": name,
        "town": town,
        "district": district,
        "city": False,
        "city_name": None,
        "state": "Bayern",
    } | more


def test_pages_are_read():
    towns, average = asking.read_rents(DISTRICT)
    assert towns["Markt a. d. Au"] == (14.32, 1574) and average == 12.87
    assert asking.read_land(LAND.replace("\n", "")) == ({"Markt a. d. Au": 1576.0}, 942.0)
    assert asking.read_house("<p>bei <b>3.912 €/m² für ein Haus</b></p>") == 3912
    assert asking.read_rents("<html></html>") == ({}, None)


def test_odd_figures_are_ignored():
    assert asking.read_house("bei 12 €/m² für ein Haus") is None


def test_districts_find_their_page():
    links = [f"https://x/kreis-{n}" for n in ("landsberg-lech", "muenchen-land", "muenchen-landeshauptstadt")]
    assert asking.match("Landkreis Landsberg am Lech", links).endswith("landsberg-lech")
    assert asking.match("Landkreis München", links).endswith("muenchen-land")
    assert asking.match("München", links, city=True).endswith("landeshauptstadt")
    assert asking.match("Landkreis Passau", links) is None


def test_figures_say_what_they_stand_for():
    towns, average = asking.read_rents(DISTRICT)
    data = {
        "districts": {"Landkreis Dorfen": {"rent": {"url": "u", "towns": towns, "average": average}}},
        "cities": {},
    }
    own = asking.figures(place("Markt an der Au", "Markt a. d. Au", "Landkreis Dorfen"), data)
    assert (own["ask_rent"], own["ask_rent_wide"]) == (14.32, False)
    wide = asking.figures(place("Anderswo", "Anderswo", "Landkreis Dorfen"), data)
    assert (wide["ask_rent"], wide["ask_rent_for"], wide["ask_rent_wide"]) == (12.87, "Landkreis Dorfen", True)
    # five adverts say little, so the figure moves towards the district's
    few = asking.figures(place("Weiler", "Weiler", "Landkreis Dorfen"), data)
    assert 12.87 < few["ask_rent"] < 16
    assert asking.figures(place("X", "X", "Landkreis Fern"), data) == {}


def test_towns_with_district_rights():
    places = [place("Mitte", "Rosenheim", "Rosenheim"), place("Bernau", "Bernau", "Barnim")]
    assert asking.big_towns(places) == {"Rosenheim"}


def test_pages_a_site_does_not_allow_are_left_alone(monkeypatch):
    fetched = []

    def fetch(self, url):
        fetched.append(url)
        if url == "https://down.example/robots.txt":
            return None, 503
        return ("User-agent: *\nDisallow: /private/" if url.endswith("robots.txt") else "page"), 200

    monkeypatch.setattr(asking.Reader, "_fetch", fetch)
    reader = asking.Reader()
    assert reader.get("https://x.example/private/a") is None
    assert reader.get("https://x.example/open") == "page"
    assert reader.get("https://down.example/open") is None
    assert fetched[:2] == ["https://x.example/robots.txt", "https://x.example/open"]
