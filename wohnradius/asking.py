"""Current asking prices, read from public price pages onto this computer only.

There is no open data on what flats and houses cost today. These pages publish averages per town or district, so
each person's own copy reads the few that cover their area: one page per district and source, slowly, under its own
name, and only where the site's robots.txt allows it. The figures stay in data/, and the demo leaves them out.
"""

import datetime
import html
import re
import time
import urllib.parse
import urllib.robotparser

import requests

from . import core

HEADERS = {"User-Agent": "wohnradius/0.2 (reads a few pages for private use)", "Accept-Language": "de"}
PAUSE_S = 1.0
MAX_AGE_DAYS = 30
MIN_LISTINGS = 15  # below this a town's average says little, so it is drawn towards its district's

RENT = "https://www.miet-check.de"
LAND = "https://www.aktuelle-grundstueckspreise.de"
HOUSE = "https://www.ohne-makler.net"
PLAUSIBLE = {"rent": (4, 45), "land": (10, 10000), "house": (500, 20000)}


# ------------------------------------------------------------ fetching
class Reader:
    """Fetches pages one at a time, with a pause, and only what robots.txt allows."""

    def __init__(self):
        self.robots, self.last = {}, 0.0

    def get(self, url):
        parts = urllib.parse.urlsplit(url)
        site = f"{parts.scheme}://{parts.netloc}"
        if site not in self.robots:
            rules = urllib.robotparser.RobotFileParser()
            text, status = self._fetch(site + "/robots.txt")
            # no such file means no rules; a file that cannot be read means hands off
            rules.parse((text if status == 200 else "" if status == 404 else "User-agent: *\nDisallow: /").splitlines())
            self.robots[site] = rules
        if not self.robots[site].can_fetch("wohnradius", url):
            return None
        return self._fetch(url)[0]

    def _fetch(self, url):
        time.sleep(max(0.0, self.last + PAUSE_S - time.time()))
        try:
            r = requests.get(url, headers=HEADERS, timeout=40)
            return (r.content.decode("utf-8", "replace") if r.status_code == 200 else None), r.status_code
        except requests.RequestException:
            return None, 0
        finally:
            self.last = time.time()


# -------------------------------------------------------------- reading
def number(text):
    return float(text.replace(".", "").replace(",", "."))


def plausible(kind, value):
    low, high = PLAUSIBLE[kind]
    return value if low <= value <= high else None


def read_rents(page):
    """{town: (€ per m², listings)} and the district's average from a district page."""
    towns = {}
    pattern = (
        r'fw-semibold text-dark[^>]*>([^<]+)</div>\s*<div class="text-primary[^>]*>\s*([\d.,]+)\s*€/m²</div>'
        r"\s*<div[^>]*>\s*([\d.,]+)\s*Einträge"
    )
    for name, value, n in re.findall(pattern, page):
        if plausible("rent", number(value)):
            towns[html.unescape(name).strip()] = (number(value), int(re.sub(r"\D", "", n)))
    m = re.search(r"<title>[^<]*?([\d.]*\d,\d\d)\s*€", page)
    average = plausible("rent", number(m[1])) if m else None
    if not average and towns:
        total = sum(n for _, n in towns.values())
        average = sum(v * n for v, n in towns.values()) / total if total else None
    return towns, average


def read_quarters(page):
    """{quarter: € per m²} and the city's average from a city page."""
    found = re.findall(
        r'mietpreise-stadtteil/[^"]+">([^<]+)</a>.*?mc-stv-wert">\s*([\d.,]+)(?:&nbsp;|\s)*€', page, re.S
    )
    quarters = {html.unescape(n).strip(): number(v) for n, v in found if plausible("rent", number(v))}
    m = re.search(r"liegt bei\s*(?:<[^>]+>\s*)*([\d.]*\d,\d\d)\s*€", page)
    return quarters, plausible("rent", number(m[1])) if m else None


def read_land(page):
    """{town: € per m²} and the district's average."""
    rows = re.findall(
        r'<td><a href="/deutschland/[^"]+"[^>]*>(?:<!--.*?-->)*([^<]+)(?:<!--.*?-->)*</a>.*?<td>\s*([\d.]+)\s*€', page
    )
    towns = {html.unescape(n).strip(): number(v) for n, v in rows if plausible("land", number(v))}
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
    m = re.search(r"(?:Vorjahr Grundstückspreise|im Mittel bei) ([\d.]+) ?€ ?/ ?m²", text)
    if m:
        return towns, plausible("land", number(m[1]))
    m = re.search(r"im Mittel zwischen ([\d.]+) ?€ ?/ ?m² und ([\d.]+) ?€ ?/ ?m²", text)
    return towns, plausible("land", (number(m[1]) + number(m[2])) / 2) if m else None


def read_house(page):
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
    m = re.search(r"bei ([\d.]+) ?€/m² für ein Haus", text)
    return plausible("house", number(m[1])) if m else None


# ------------------------------------------------------------- matching
SMALL_WORDS = {"landkreis", "kreis", "stadt", "land", "landeshauptstadt", "am", "an", "der", "die", "im", "in", "bei",
               "dem", "den", "und", "b", "i", "d", "a", "bodensee"}  # fmt: skip


def key(name):
    """The words that tell places apart, so "Landkreis Landsberg am Lech" meets "kreis-landsberg-lech"."""
    words = re.sub(r"[^a-z0-9]+", " ", core.slugify_long(re.sub(r"\(.*?\)", "", name)).replace("-", " ")).split()
    return frozenset(w for w in words if w not in SMALL_WORDS) or frozenset(words)


def match(name, links, city=False):
    """The link whose last part names this district. Where a city and the district around it share a name, the
    links end in -stadt and -land."""
    wanted, best = key(name), None
    for link in links:
        slug = link.rstrip("/").rsplit("/", 1)[-1].lower()
        if key(slug) != wanted:
            continue
        ending = "stadt" if re.search(r"-(stadt|landeshauptstadt)$", slug) else "land" if slug.endswith("-land") else ""
        if ending == ("land" if city else "stadt"):
            continue
        if best is None or ending:
            best = link
    return best


def clean(name):
    return core.slugify_long(re.sub(r"\(.*?\)", "", name))


def look_up(table, *names):
    """A town's figure; a longer name that starts with it also counts if it is the only one ("Garching b. München")."""
    by_key = {clean(k): v for k, v in table.items()}
    for name in names:
        if clean(name) in by_key:
            return by_key[clean(name)]
    for name in names:
        longer = [v for k, v in by_key.items() if k.startswith(clean(name) + "-") or clean(name).startswith(k + "-")]
        if len(longer) == 1:
            return longer[0]
    return None


# ------------------------------------------------------------- an area
def _links(page, pattern):
    return sorted(set(re.findall(pattern, page or "")))


def collect(places, tell=None, reader=None):
    """Read the pages for every district and big city the places lie in."""
    reader = reader or Reader()
    own = {(p["city_name"] or p["district"], p["state"]) for p in places}
    towns = big_towns(places) | {p["city_name"] for p in places if p["city"]}
    cities = sorted(x for x in own if x[0] in towns)
    districts = sorted(x for x in own if x[0] not in towns)
    out = {"fetched": datetime.date.today().isoformat(), "districts": {}, "cities": {}}
    rent_links = _links(
        reader.get(RENT + "/sitemap-mietspiegel-kreise.xml"), r"<loc>([^<]+/mietspiegel/kreis/[^<]+)</loc>"
    )
    states = sorted({s for _, s in [*cities, *districts]})
    land_links, house_links = {}, {}
    for s in states:
        slug = core.slugify_long(s)
        page = reader.get(f"{LAND}/deutschland/{slug}")
        land_links[s] = [LAND + x for x in _links(page, rf'href="(/deutschland/{slug}/[a-z0-9-]+)"')]
        slug = "baden-wurttemberg" if slug == "baden-wuerttemberg" else slug
        page = reader.get(f"{HOUSE}/immobilienpreise/{slug}/")
        house_links[s] = [HOUSE + x for x in _links(page, rf'href="(/immobilienpreise/{slug}/kreis-[^"]+)"')]
    for n, (name, state) in enumerate(districts, 1):
        if tell:
            tell(name, n / (len(districts) + len(cities)))
        rec = {"state": state}
        url = match(name, rent_links)
        page = url and reader.get(url)
        if page:
            towns, average = read_rents(page)
            rec["rent"] = {"url": url, "towns": towns, "average": average}
        url = match(name, land_links[state])
        page = url and reader.get(url)
        if page:
            towns, average = read_land(page)
            rec["land"] = {"url": url, "towns": towns, "average": average}
        url = match(name, house_links[state])
        page = url and reader.get(url)
        if page:
            rec["house"] = {"url": url, "average": read_house(page)}
        out["districts"][name] = rec
    for name, state in cities:
        if tell:
            tell(name)
        rec = {"state": state}
        url = f"{RENT}/mietspiegel/{core.slugify_long(name)}/"
        page = reader.get(url)
        if page:
            quarters, average = read_quarters(page)
            rec["rent"] = {"url": url, "towns": quarters, "average": average}
        # city states have one land page of their own
        url = match(name, land_links[state], city=True) or f"{LAND}/deutschland/{core.slugify_long(name)}"
        page = reader.get(url)
        if page:
            rec["land"] = {"url": url, "towns": {}, "average": read_land(page)[1]}
        url = match(name, house_links[state], city=True)
        page = url and reader.get(url)
        if page:
            rec["house"] = {"url": url, "average": read_house(page)}
        out["cities"][name] = rec
    return out


def big_towns(places):
    """Towns with district rights: the district's name is the town's, so their figures are on city pages."""
    return {p["district"] for p in places if not p["city"] and p["town"] == p["district"]}


def figures(p, data):
    """What is known for one place: {ask_rent, ask_rent_for, ask_rent_url, ask_land..., ask_house...}."""
    rec = data["cities"].get(p["city_name"] or p["district"]) or data["districts"].get(p["district"])
    if not rec:
        return {}
    out = {}
    wider = p["city_name"] if p["city"] else p["district"]
    names = [p["name"], p["town"]] if p["city"] else [p["town"]]
    for kind in ("rent", "land", "house"):
        src = rec.get(kind)
        if not src:
            continue
        found, average = look_up(src.get("towns") or {}, *names), src.get("average")
        if isinstance(found, (list, tuple)):
            value, listings = found
            if average and listings < MIN_LISTINGS:
                value = (value * listings + average * (MIN_LISTINGS - listings)) / MIN_LISTINGS
            out["ask_rent_n"] = listings
            found = value
        value = found if found is not None else average
        if value:
            out[f"ask_{kind}"] = round(value, 2) if kind == "rent" else round(value)
            out[f"ask_{kind}_for"] = (p["name"] if p["city"] else p["town"]) if found is not None else wider
            out[f"ask_{kind}_wide"] = found is None
            out[f"ask_{kind}_url"] = src["url"]
    return out


def _off(cid):
    return core.city_dir(cid, "no-asking-prices")


def switched_on(cid):
    return not _off(cid).exists()


def switch(cid, on):
    _off(cid).parent.mkdir(parents=True, exist_ok=True)
    _off(cid).unlink(missing_ok=True) if on else _off(cid).touch()


def for_area(cid, places, tell=None, refresh=False):
    """{place id: figures}, read again after a month. {} if the person does not want these pages read."""
    if not switched_on(cid):
        return {}
    path = core.city_dir(cid, "asking-prices.json")
    data = core.load_json(path)
    oldest = (datetime.date.today() - datetime.timedelta(days=MAX_AGE_DAYS)).isoformat()
    if not data or refresh or data["fetched"] < oldest:
        new = collect(places, tell)
        if any(r.get("rent") or r.get("land") for r in [*new["districts"].values(), *new["cities"].values()]):
            core.save_json(new, path, indent=1)
            data = new
    return {p["id"]: figures(p, data) for p in places} if data else {}
