"""Work anywhere in Germany: look an address up, and describe the area around it that has to be set up."""

import datetime
import math
import re

import requests
from shapely.geometry import Polygon, shape

from . import core
from .core import Problem

SEARCH_URL = "https://nominatim.openstreetmap.org/search"
MAPS_INDEX_URL = "https://download.geofabrik.de/index-v1.json"
HEADERS = {"User-Agent": "wohnradius/0.2", "Accept-Language": "de"}

RADIUS_KM = 55
REUSE_KM = 15  # a workplace this close to the middle of an area that exists does not need its own


def _town(address):
    keys = ("city", "town", "village", "municipality", "hamlet", "county", "state")
    return next((address[k] for k in keys if address.get(k)), "")


def read_hits(hits, text):
    """The search service's answer as the page needs it; only places in Germany, each street address once."""
    wants_number = bool(re.search(r"[A-Za-zäöüß.]\s*\d+\s*[a-zA-Z]?\b", re.sub(r"\b\d{5}\b", "", text)))
    out, seen = [], set()
    for h in hits:
        a = h.get("address") or {}
        if a.get("country_code") != "de":
            continue
        town = _town(a)
        street = " ".join(x for x in (a.get("road"), a.get("house_number")) if x)
        county = a.get("county") if a.get("county") != town else None
        first = street or h.get("name") or town
        key = (first, town, a.get("postcode"))
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "name": first,
                "detail": ", ".join(x for x in (f"{a.get('postcode', '')} {town}".strip(), county) if x),
                "town": town,
                "state": a.get("state") or town,
                "region": a.get("ISO3166-2-lvl4") or "",
                "lat": round(float(h["lat"]), 5),
                "lon": round(float(h["lon"]), 5),
                "exact": bool(a.get("house_number")) or not wants_number,
            }
        )
    return out


def find(text):
    """Up to four addresses that match. This is the one time an address leaves the computer."""
    text = str(text or "").strip()[:200]
    if len(text) < 4:
        raise Problem("Enter a street, number and town.")
    params = {"q": text, "format": "jsonv2", "addressdetails": 1, "countrycodes": "de", "limit": 4}
    try:
        r = requests.get(SEARCH_URL, params=params, headers=HEADERS, timeout=20)
        r.raise_for_status()
        hits = read_hits(r.json(), text)
    except (requests.RequestException, ValueError, KeyError):
        raise Problem("The address search at OpenStreetMap did not answer. Try again in a minute.") from None
    if not hits:
        raise Problem("That address was not found in Germany. Check the spelling, or leave out the house number.")
    return hits


# --------------------------------------------------------------- areas
def around(lat, lon, km):
    """west, south, east, north of a square reaching this far in every direction."""
    dlat, dlon = km / 110.57, km / (111.32 * math.cos(math.radians(lat)))
    return [round(lon - dlon, 3), round(lat - dlat, 3), round(lon + dlon, 3), round(lat + dlat, 3)]


def existing(lat, lon):
    """The closest area whose middle is near enough, or None."""
    near = [(core.km(lat, lon, *core.city(cid)["centre"]), cid) for cid in core.city_ids()]
    near = [x for x in near if x[0] <= REUSE_KM]
    return min(near)[1] if near else None


def _maps_index():
    path = core.DOWNLOADS / "maps-index.json"
    if not path.exists():
        r = requests.get(MAPS_INDEX_URL, headers=HEADERS, timeout=60)
        r.raise_for_status()
        core.save_json(r.json(), path)
    return core.load_json(path)


def map_sources(lat, lon, index):
    """The smallest regional map files that together cover the area, as paths below europe/germany."""
    props = {f["properties"]["id"]: f for f in index["features"]}

    def german(i):
        while i:
            if i == "germany":
                return True
            i = props[i]["properties"].get("parent") if i in props else None
        return False

    inside = {i: f for i, f in props.items() if i != "germany" and german(i)}
    parents = {f["properties"].get("parent") for f in inside.values()}
    west, south, east, north = around(lat, lon, RADIUS_KM + 3)
    circle = [
        (
            (west + east) / 2 + math.cos(math.radians(a)) * (east - west) / 2,
            (south + north) / 2 + math.sin(math.radians(a)) * (north - south) / 2,
        )
        for a in range(0, 360, 10)
    ]
    area = Polygon(circle)
    found = [
        f["properties"]["urls"]["pbf"].split("/europe/germany/")[1].removesuffix("-latest.osm.pbf")
        for i, f in inside.items()
        if i not in parents and shape(f["geometry"]).intersects(area)
    ]
    if "brandenburg" in found and "berlin" in found:
        found.remove("berlin")  # the file for Brandenburg already holds it
    return sorted(found)


def create(hit):
    """Describe the area around an address and save it; returns its id."""
    lat, lon = hit["lat"], hit["lon"]
    if not (47.2 <= lat <= 55.1 and 5.8 <= lon <= 15.1):
        raise Problem("Wohnradius covers Germany only.")
    data_bbox = around(lat, lon, RADIUS_KM + 13)
    try:
        sources = map_sources(lat, lon, _maps_index())
    except (requests.RequestException, ValueError):
        raise Problem("The list of map files could not be fetched. Check the connection and try again.") from None
    base = core.slugify(hit["town"] or "area")
    cid, n = base, 2
    while cid in core.city_ids() or cid in ("dl", "areas"):
        cid, n = f"{base}-{n}", n + 1
    core.save_json(
        {
            "name": hit["town"] or "Workplace",
            "centre": [lat, lon],
            "state": hit["state"],
            "holiday_region": hit["region"] or "DE-BY",
            "osm_sources": sources,
            "data_bbox": data_bbox,
            "map_bounds": around(lat, lon, RADIUS_KM + 8),
            "radius_km": RADIUS_KM,
            "land_values": "berlin-brandenburg" if hit["state"] in ("Berlin", "Brandenburg") else None,
            "examples": [],
            "created": datetime.date.today().isoformat(),
        },
        core.areas_dir() / f"{cid}.json",
        indent=1,
    )
    return cid


def outlook(hit):
    """What setting this address up would mean: {area, name, ready, download_mb}."""
    cid = existing(hit["lat"], hit["lon"])
    if cid and core.city_dir(cid, "base.json").exists():
        return {"area": cid, "name": core.city(cid)["name"], "ready": True, "download_mb": 0}
    from .prepare import FEED_URL, OSM_URL, size_of

    if cid:
        sources = core.city(cid)["osm_sources"]
    else:
        try:
            sources = map_sources(hit["lat"], hit["lon"], _maps_index())
        except (requests.RequestException, ValueError):
            sources = []
    urls = [OSM_URL.format(s) for s in sources if not (core.DOWNLOADS / f"{s.split('/')[-1]}.osm.pbf").exists()]
    if not (core.DOWNLOADS / "germany-gtfs.zip").exists():
        urls.append(FEED_URL)
    sizes = [size_of(url) for url in urls]
    total = sum(sizes) if all(sizes) else None
    return {
        "area": cid,
        "name": core.city(cid)["name"] if cid else hit["town"],
        "ready": False,
        "download_mb": round(total / 1e6) if total is not None else None,
    }
