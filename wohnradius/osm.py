"""Read places, shops, schools, nature, stations and rail lines out of a city's OpenStreetMap extract."""

import gzip
import json
import math
import re
import shutil

import osmium
import shapely
from shapely import wkb

from . import core

POI = {
    ("shop", "supermarket"): "supermarket",
    ("shop", "bakery"): "bakery",
    ("amenity", "cafe"): "cafe",
    ("amenity", "ice_cream"): "cafe",
    ("amenity", "restaurant"): "restaurant",
    ("amenity", "biergarten"): "restaurant",
    ("amenity", "pub"): "restaurant",
    ("amenity", "pharmacy"): "pharmacy",
    ("amenity", "doctors"): "doctor",
    ("amenity", "kindergarten"): "kita",
    ("amenity", "childcare"): "kita",
    ("leisure", "playground"): "playground",
    ("leisure", "water_park"): "pool",
    ("amenity", "public_bath"): "pool",
    ("amenity", "charging_station"): "charging",
}
# old buildings that give a centre its character; wayside crosses, memorials and boundary stones are left out
HISTORIC = {
    "castle",
    "manor",
    "monastery",
    "city_gate",
    "citywalls",
    "church",
    "building",
    "tower",
    "fort",
    "farm",
    "mill",
    "town_hall",
    "house",
    "palace",
    "ruins",
    "yes",
}
NOT_A_LAKE = {
    "basin",
    "wastewater",
    "reservoir",
    "river",
    "canal",
    "stream",
    "ditch",
    "lock",
    "moat",
    "fish_pass",
    "harbour",
}
PLACES = {"city", "town", "village", "suburb", "quarter"}
KEYS = (
    "place",
    "shop",
    "amenity",
    "leisure",
    "landuse",
    "natural",
    "boundary",
    "railway",
    "route",
    "highway",
    "historic",
    "heritage",
)


def school_kind(tags):
    """Primary or secondary school; None for everything else (vocational, music, driving schools ...)."""
    text = " ".join((tags.get(k) or "").lower() for k in ("name", "school:de", "school"))
    level = {x.strip() for x in (tags.get("isced:level") or "").replace(",", ";").split(";")}
    if any(w in text for w in ("förder", "berufs", "musik", "fahrschul", "volkshoch", "fachschule", "fachober")):
        return None
    if "grundschule" in text or "volksschule" in text or "1" in level:
        return "primary"
    if any(
        w in text
        for w in (
            "gymnasium",
            "realschule",
            "oberschule",
            "gesamtschule",
            "sekundarschule",
            "mittelschule",
            "gemeinschaftsschule",
            "stadtteilschule",
        )
    ) or level & {"2", "3"}:
        return "secondary"
    return None


def categories(tags):
    """Every category a mapped object counts for."""
    out = []
    if tags.get("heritage") or tags.get("historic") in HISTORIC:
        out.append("historic")
    if tags.get("amenity") == "school":
        kind = school_kind(tags)
        return out + [kind] if kind else out
    return out + [cat for (k, v), cat in POI.items() if tags.get(k) == v]


def _line(way):
    return [(round(n.lon, 5), round(n.lat, 5)) for n in way.nodes if n.location.valid()]


def extract(c):
    """Write data/<city>/osm/*.json.gz."""
    centre, reach = c["centre"], c["radius_km"]
    near = lambda lat, lon, extra=0: core.km(lat, lon, *centre) <= reach + extra  # noqa: E731
    factory = osmium.geom.WKBFactory()
    places, pois, parking, admin, nature, roads, routes = [], [], [], [], [], [], []
    rails = {}

    def add_object(tags, lat, lon):
        if not near(lat, lon, 15):
            return
        if tags.get("amenity") == "parking":
            if tags.get("park_ride", "no") not in ("no", ""):
                cap = tags.get("capacity") or ""
                parking.append([round(lat, 5), round(lon, 5), int(cap) if cap.isdigit() else 0])
            return
        for cat in categories(tags):
            pois.append([cat, round(lat, 5), round(lon, 5)])

    def add_area(tags, area):
        admin_level = tags.get("admin_level") if tags.get("boundary") == "administrative" else None
        kind = None
        if tags.get("landuse") == "forest" or tags.get("natural") == "wood":
            kind = "forest"
        elif tags.get("natural") == "water" and tags.get("water") not in NOT_A_LAKE:
            kind = "water"
        elif tags.get("leisure") == "nature_reserve" or tags.get("boundary") == "protected_area":
            kind = "protected"
        elif tags.get("leisure") == "park":
            kind = "park"
        is_object = any(k in tags for k in ("shop", "amenity", "leisure", "historic", "heritage"))
        if not (kind or is_object or (admin_level in ("4", "6", "8", "9", "10") and tags.get("name"))):
            return
        try:
            geom = wkb.loads(factory.create_multipolygon(area), hex=True)
        except (RuntimeError, shapely.errors.ShapelyError):
            return
        p = geom.representative_point()
        if admin_level and tags.get("name"):
            if admin_level == "4" or near(p.y, p.x, 55):
                admin.append(
                    {
                        "name": tags["name"],
                        "level": int(admin_level),
                        "ags": tags.get("de:amtlicher_gemeindeschluessel"),
                        "wkb": shapely.to_wkb(geom.simplify(0.0003), hex=True),
                    }
                )
            return
        if kind and near(p.y, p.x, 25):
            km2 = geom.area * 111.32 * 110.57 * math.cos(math.radians(p.y))
            if km2 >= 0.01:
                nature.append(
                    {
                        "kind": kind,
                        "name": tags.get("name"),
                        "km2": round(km2, 3),
                        "wkb": shapely.to_wkb(geom.simplify(0.0003), hex=True),
                    }
                )
        elif is_object:
            add_object(tags, p.y, p.x)

    def add_way(tags, way):
        railway, highway = tags.get("railway"), tags.get("highway")
        if railway in ("rail", "light_rail", "subway") and "service" not in tags:
            pts = _line(way)
            if len(pts) >= 2 and near(pts[0][1], pts[0][0], 30):
                rails[way.id] = {
                    "pts": pts,
                    "main": tags.get("usage") == "main",
                    "tunnel": tags.get("tunnel") == "yes",
                    "cls": set(),
                }
        elif highway in ("motorway", "trunk"):
            pts = _line(way)
            if len(pts) >= 2 and near(pts[0][1], pts[0][0], 30):
                roads.append({"pts": pts, "ref": tags.get("ref")})

    reader = (
        osmium.FileProcessor(str(core.city_dir(c["id"], "region.osm.pbf")))
        .with_locations()
        .with_areas()
        .with_filter(osmium.filter.KeyFilter(*KEYS))
    )
    for o in reader:
        tags = {t.k: t.v for t in o.tags}
        if o.is_node():
            lat, lon = o.location.lat, o.location.lon
            if tags.get("place") in PLACES and tags.get("name") and near(lat, lon, 5):
                pop = re.sub(r"\D", "", tags.get("population") or "")
                places.append(
                    {
                        "id": o.id,
                        "name": tags["name"],
                        "place": tags["place"],
                        "lat": round(lat, 5),
                        "lon": round(lon, 5),
                        "pop": int(pop) if pop else None,
                    }
                )
            add_object(tags, lat, lon)
        elif o.is_way():
            add_way(tags, o)
        elif o.is_relation():
            if tags.get("type") == "route" and tags.get("route") in ("train", "light_rail", "subway"):
                ways = [m.ref for m in o.members if m.type == "w"]
                routes.append((tags["route"], tags.get("ref") or "", tags.get("service"), ways))
        elif o.is_area():
            add_area(tags, o)

    for mode, ref, service, ways in routes:
        if mode == "subway" or (mode == "light_rail" and re.fullmatch(r"U\s?\d+", ref.strip())):
            cls = "ubahn"  # some light rail, as in Stuttgart, runs as U lines
        elif re.fullmatch(r"S\s?\d+", ref.strip()):
            cls = "sbahn"
        elif service in ("long_distance", "high_speed", "night", "car", "tourism"):
            cls = "long"
        else:
            cls = "regional"
        for w in ways:
            if w in rails:
                rails[w]["cls"].add(cls)
    for r in rails.values():
        r["cls"] = sorted(r["cls"])

    folder = core.city_dir(c["id"], "osm")
    part = folder.with_name("osm.part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    layers = {
        "places": places,
        "pois": pois,
        "parking": parking,
        "admin": admin,
        "nature": nature,
        "rail": list(rails.values()),
        "roads": roads,
    }
    for name, items in layers.items():
        with gzip.open(part / f"{name}.json.gz", "wt", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False)
    shutil.rmtree(folder, ignore_errors=True)
    part.rename(folder)  # only a complete set gets the final name
    return {k: len(v) for k, v in layers.items()}


def load(cid, name):
    with gzip.open(core.city_dir(cid, "osm", f"{name}.json.gz"), "rt", encoding="utf-8") as f:
        return json.load(f)
