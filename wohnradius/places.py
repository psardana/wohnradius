"""Everything about a place that does not depend on where you work: district, shops, schools, nature, noise, prices."""

import collections
import datetime
import math

import numpy as np
import shapely
from pyproj import Transformer
from shapely import wkb
from shapely.geometry import LineString, Point
from shapely.ops import transform
from shapely.strtree import STRtree

from . import asking, core, gtfs, osm, prices
from .core import km
from .routing import Driving

WALK_M = 900  # about a quarter of an hour on foot and back; what counts as "in the neighbourhood"
BIG_CITY = 100_000
# the larger airports in and next to Germany; being near one is noisy
AIRPORTS = (
    (48.3538, 11.7861),
    (52.3667, 13.5033),
    (53.6304, 9.9882),
    (48.6899, 9.2220),
    (50.0379, 8.5622),
    (51.2895, 6.7668),
    (50.8659, 7.1427),
    (52.4611, 9.6850),
    (49.4987, 11.0781),
    (51.4239, 12.2364),
    (51.1328, 13.7672),
    (49.9487, 7.2639),
    (51.5183, 7.6122),
    (52.1346, 7.6848),
    (51.6141, 8.6163),
    (53.0475, 8.7867),
    (48.7794, 8.0805),
    (47.9888, 10.2395),
    (47.6713, 9.5115),
    (49.2146, 7.1095),
    (51.6024, 6.1422),
    (47.4582, 8.5555),
    (47.7933, 13.0043),
    (47.5896, 7.5299),
)
_metres = Transformer.from_crs(4326, 25832, always_xy=True)


def to_metres(geom):
    return transform(lambda x, y, z=None: _metres.transform(x, y), geom)


class Areas:
    """Finds the administrative area a point lies in."""

    def __init__(self, items):
        self.items = items
        self.tree = STRtree([a["geom"] for a in items])

    def at(self, lat, lon):
        hits = self.tree.query(Point(lon, lat), predicate="within")
        return self.items[min(hits, key=lambda i: self.items[i]["geom"].area)] if len(hits) else None


def _admin(c):
    areas = osm.load(c["id"], "admin")
    for a in areas:
        a["geom"] = wkb.loads(a["wkb"], hex=True)
    return areas


def _cities(c, areas):
    """Big cities, which are compared quarter by quarter: [{name, label, geom}].

    A ready-made city names its own. Around a workplace it is every city of at least 100,000 people.
    """
    if c.get("admin"):
        own = [a for a in areas if a["level"] == c["admin"]["level"] and a["name"] == c["admin"]["name"]]
        if not own:
            raise core.Problem(f"The map extract has no boundary called {c['admin']['name']}.")
        found = [{"name": c["admin"]["name"], "label": c["name"], "geom": max((a["geom"] for a in own), key=_size)}]
    else:
        found = []
        for p in osm.load(c["id"], "places"):
            if p["place"] != "city" or (p["pop"] or 0) < BIG_CITY:
                continue
            here = Point(p["lon"], p["lat"])
            own = [a for a in areas if a["name"] == p["name"] and a["level"] in (4, 6, 8) and a["geom"].contains(here)]
            if own:
                found.append({"name": p["name"], "label": p["name"], "geom": min((a["geom"] for a in own), key=_size)})
    for f in found:
        shapely.prepare(f["geom"])
    return found


def _size(geom):
    return geom.area


def _select(c, areas, cities):
    """The places to compare: quarters inside big cities; towns, villages and their parts around them."""
    of = lambda level: Areas([a for a in areas if a["level"] == level])  # noqa: E731
    states, districts, towns = of(4), of(6), of(8)
    boroughs = Areas(
        [
            a
            for a in areas
            if a["level"] == 9 and any(x["geom"].contains(a["geom"].representative_point()) for x in cities)
        ]
    )
    out = []
    for p in osm.load(c["id"], "places"):
        lat, lon = p["lat"], p["lon"]
        big = next((x for x in cities if x["geom"].contains(Point(lon, lat))), None)
        inside = big is not None
        wanted = ("suburb", "quarter") if inside else ("city", "town", "village", "suburb")
        if p["place"] not in wanted or km(lat, lon, *c["centre"]) > c["radius_km"]:
            continue
        town, district, state = towns.at(lat, lon), districts.at(lat, lon), states.at(lat, lon)
        borough = boroughs.at(lat, lon) if inside else None
        if inside:
            part_of, county = (borough or big)["name"], big["label"]
        else:
            if not (town or district):
                continue
            part_of, county = (town or district)["name"], (district or town)["name"]
        out.append(
            {
                "id": p["id"],
                "name": p["name"],
                "lat": lat,
                "lon": lon,
                "kind": p["place"],
                "pop": p["pop"],
                "city": inside,
                "town": part_of,
                "district": county,
                "city_name": big["name"] if inside else None,
                "state": state["name"] if state else c["state"],
            }
        )
    return out


class Nearby:
    """Counts and nearest distances for mapped objects, in metres."""

    def __init__(self, pois):
        groups = collections.defaultdict(list)
        for cat, lat, lon in pois:
            groups[cat].append((lat, lon))
        self.trees = {}
        for cat, pts in groups.items():
            a = np.array(pts)
            x, y = _metres.transform(a[:, 1], a[:, 0])
            self.trees[cat] = STRtree(shapely.points(x, y))

    def count(self, cat, point, radius):
        return len(self.trees[cat].query(point, predicate="dwithin", distance=radius)) if cat in self.trees else 0

    def metres(self, cat, point):
        if cat not in self.trees:
            return None
        return round(self.trees[cat].query_nearest(point, return_distance=True)[1][0])


def _nature(cid):
    items = osm.load(cid, "nature")
    for n in items:
        g = to_metres(wkb.loads(n.pop("wkb"), hex=True))
        n["geom"] = g if g.is_valid else g.buffer(0)
    return items, STRtree([n["geom"] for n in items])


def _nature_around(point, items, tree):
    circle = point.buffer(2000)
    cover = collections.defaultdict(list)
    for i in tree.query(circle):
        cover[items[i]["kind"]].append(items[i]["geom"].intersection(circle))
    share = {k: round(100 * shapely.union_all(g).area / circle.area) for k, g in cover.items()}
    lakes = [
        items[i]
        for i in tree.query(point.buffer(6000))
        if items[i]["kind"] == "water" and items[i]["km2"] >= 0.08 and items[i]["name"]
    ]
    lake = min(lakes, key=lambda n: n["geom"].distance(point), default=None)
    return {
        "forest_pct": share.get("forest", 0),
        "protected_pct": share.get("protected", 0),
        "park_pct": share.get("park", 0),
        "lake": lake["name"] if lake else None,
        "lake_m": round(lake["geom"].distance(point)) if lake else None,
    }


def _stations(c, cities, pois):
    """Stations outside the big cities. A ready-made city counts trains into it, an area around a workplace all."""

    def in_city(lat, lon):
        return any(x["geom"].contains(Point(lon, lat)) for x in cities)

    day = core.travel_day(c)
    parking = osm.load(c["id"], "parking")
    chargers = [p for p in pois if p[0] == "charging"]
    out = []
    for s in gtfs.stations(gtfs.region_file(c["id"]), day, in_city if c.get("admin") else None):
        if km(s["lat"], s["lon"], *c["centre"]) > c["radius_km"] + 10 or in_city(s["lat"], s["lon"]):
            continue
        s["charging"] = sum(km(p[1], p[2], s["lat"], s["lon"]) <= 0.45 for p in chargers)
        lots = [p for p in parking if km(p[0], p[1], s["lat"], s["lon"]) <= 0.45]
        out.append({**s, "pr_lots": len(lots), "pr_spaces": sum(p[2] for p in lots)})
    return out


def scores(nb, pop):
    """Five 0-100 marks for a neighbourhood. The recipe is spelled out in docs/method.md."""
    clamp = lambda x: max(0.0, min(1.0, x))  # noqa: E731

    def step(metres, *bands):
        return next((pts for limit, pts in bands if metres is not None and metres <= limit), 0)

    drive = nb["supermarket_drive"]
    if nb["supermarket_m"] is not None and nb["supermarket_m"] <= 1000:
        shops = 100
    elif drive is None or drive > 15:
        shops = 0
    else:
        shops = max(25, min(90, 90 - (drive - 2) * 5))
    nature = (
        clamp(nb["forest_pct"] / 35) * 45
        + clamp(nb["park_pct"] / 10) * 10
        + clamp(nb["protected_pct"] / 30) * 20
        + step(nb["lake_m"], (2000, 25), (5000, 13))
    )
    far = lambda metres, start, span: 1 if metres is None else clamp((metres - start) / span)  # noqa: E731
    size = 10 if pop is None else 20 if pop < 3000 else 14 if pop < 8000 else 8 if pop < 20000 else 3
    quiet = (
        far(nb["motorway_m"], 300, 2700) * 40
        + far(nb["rail_m"], 120, 900) * 22
        + clamp((nb["airport_km"] - 6) / 9) * 18
        + size
    )
    family = (
        (24 if nb["kita"] else 12 if nb["kita_2km"] else 0)
        + step(nb["primary_m"], (1200, 32), (3000, 16))
        + step(nb["secondary_m"], (4000, 26), (9000, 14))
        + min(nb["playground"], 3) * 4
        + step(nb["pool_m"], (6000, 6))
    )
    return {
        "shops": round(shops),
        "nature": round(min(nature, 100)),
        "quiet": round(quiet),
        "family": round(family),
        "historic": round(min(100, nb["historic"] * 5)),
    }


def build(cid, tell=None, refresh=False):
    """Write data/<city>/base.json."""
    c = core.city(cid)
    areas = _admin(c)
    cities = _cities(c, areas)
    pois = osm.load(cid, "pois")
    places = _select(c, areas, cities)
    stations = _stations(c, cities, pois)
    if not places or not stations:
        raise core.Problem(
            f"Found {len(places)} places and {len(stations)} stations around {c['name']}; "
            "the map extract or the timetable does not cover it."
        )
    nearby = Nearby(pois)
    nature, nature_tree = _nature(cid)
    roads = osm.load(cid, "roads")
    road_lines = [to_metres(LineString(r["pts"])) for r in roads]
    road_tree = STRtree(road_lines)
    rails = [
        to_metres(LineString(r["pts"]))
        for r in osm.load(cid, "rail")
        if not r["tunnel"] and (r["main"] or set(r["cls"]) - {"ubahn"})
    ]
    rail_tree = STRtree(rails)
    supermarkets = np.array([(lat, lon) for cat, lat, lon in pois if cat == "supermarket"])
    driving = Driving(cid)

    for p in places:
        here = Point(*_metres.transform(p["lon"], p["lat"]))
        near = supermarkets[
            np.argsort(
                (supermarkets[:, 0] - p["lat"]) ** 2
                + ((supermarkets[:, 1] - p["lon"]) * math.cos(math.radians(p["lat"]))) ** 2
            )[:3]
        ]
        drives = [d[0] for d in driving.times((p["lat"], p["lon"]), near.tolist()) if d]
        nb = {
            cat: nearby.count(cat, here, WALK_M)
            for cat in (
                "supermarket",
                "bakery",
                "cafe",
                "restaurant",
                "pharmacy",
                "doctor",
                "kita",
                "playground",
                "historic",
            )
        }
        nb |= {f"{cat}_m": nearby.metres(cat, here) for cat in ("supermarket", "primary", "secondary", "pool")}
        nb["kita_2km"] = nearby.count("kita", here, 2000)
        nb["supermarket_drive"] = round(min(drives), 1) if drives else None
        nb |= _nature_around(here, nature, nature_tree)
        if road_lines:
            i, d = road_tree.query_nearest(here, return_distance=True, all_matches=False)
            nb["motorway_m"], nb["motorway"] = round(d[0]), roads[i[0]]["ref"]
        else:
            nb["motorway_m"] = nb["motorway"] = None
        nb["rail_m"] = (
            round(rail_tree.query_nearest(here, return_distance=True, all_matches=False)[1][0]) if rails else None
        )
        nb["airport_km"] = round(min(km(p["lat"], p["lon"], *a) for a in AIRPORTS), 1)
        st = min(stations, key=lambda s: km(p["lat"], p["lon"], s["lat"], s["lon"]))
        p["station"], p["station_m"] = st["name"], round(km(p["lat"], p["lon"], st["lat"], st["lon"]) * 1000)
        p["type"] = (
            "city" if p["city"] else "village" if p["station_m"] > 1600 else "urban" if st["urban"] else "regional"
        )
        p["nb"], p["scores"] = nb, scores(nb, p["pop"])

    if tell:
        tell("prices")
    rents = prices.census_rents(places)
    land = prices.land_values(c, places)
    asked = asking.for_area(cid, places, core.now.tell, refresh)
    for p in places:
        p["price"] = {**rents.get(p["id"], {}), **land.get(p["id"], {}), **asked.get(p["id"], {})}
    core.save_compact(
        {"built": datetime.date.today().isoformat(), "places": places, "stations": stations},
        core.city_dir(cid, "base.json"),
    )
    return places, stations
