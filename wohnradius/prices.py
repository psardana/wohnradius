"""What is openly known about prices: census rents everywhere, official land values where a state publishes them,
and figures you add yourself."""

import csv
import io
import os
import statistics
import zipfile

import numpy as np
import requests
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

from . import core

CENSUS_URL = (
    "https://www.destatis.de/static/DE/zensus/gitterdaten/Durchschnittliche_Nettokaltmiete_und_Anzahl_der_Wohnungen.zip"
)
BERLIN_WFS = "https://gdi.berlin.de/services/wfs/brw{year}"
BRANDENBURG_API = "https://ogc-api.geobasis-bb.de/boris/collections/br_bodenrichtwert/items"

RENT_RADII_M = (900, 1500, 2500)
MIN_FLATS = 60  # a smaller sample says little about a neighbourhood
LAND_RADIUS_DEG = 0.02  # roughly 1.5 km
HOUSE_FLOOR_RATIO = 0.8  # floor area per plot area up to which a zone is taken as land for houses


# ------------------------------------------------------------ census rents
def _census_cells():
    """x, y (EPSG:3035), rent per m2 and number of rented flats for every 100 m cell in Germany."""
    cached = core.DATA / "census-rents.npz"
    if cached.exists():
        with np.load(cached) as f:
            return f["cells"]
    from .prepare import download

    archive = core.DOWNLOADS / "census-rents.zip"
    download(CENSUS_URL, archive)
    with zipfile.ZipFile(archive) as z:
        name = next(n for n in z.namelist() if n.endswith("100m-Gitter.csv"))
        with z.open(name) as f:
            cells = read_census(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))
    part = cached.with_name("census-rents.part.npz")
    np.savez_compressed(part, cells=cells)
    os.replace(part, cached)
    return cells


def read_census(lines):
    out = []
    for r in csv.DictReader(lines, delimiter=";"):
        try:
            out.append(
                (
                    float(r["x_mp_100m"]),
                    float(r["y_mp_100m"]),
                    float(r["durchschnMieteQM"].replace(",", ".")),
                    float(r["AnzahlWohnungen"]),
                )
            )
        except ValueError:  # a withheld value
            continue
    return np.array(out)


def census_rents(places, cells=None):
    """{place id: {rent, rent_flats, rent_radius}}: the average over the rented flats around a place's centre."""
    cells = _census_cells() if cells is None else cells
    to_grid = Transformer.from_crs(4326, 3035, always_xy=True)
    order = cells[np.argsort(cells[:, 0])]
    out = {}
    for p in places:
        x, y = to_grid.transform(p["lon"], p["lat"])
        widest = RENT_RADII_M[-1]
        a, b = np.searchsorted(order[:, 0], [x - widest, x + widest])
        near = order[a:b]
        dist = np.hypot(near[:, 0] - x, near[:, 1] - y)
        for radius in RENT_RADII_M:
            hit = near[dist <= radius]
            flats = hit[:, 3].sum()
            if flats >= MIN_FLATS:
                out[p["id"]] = {
                    "rent": round(float((hit[:, 2] * hit[:, 3]).sum() / flats), 2),
                    "rent_flats": int(flats),
                    "rent_radius": radius,
                }
                break
    return out


# ------------------------------------------------------------- land values
def _get_json(url, **params):
    r = requests.get(url, params=params, timeout=180)
    r.raise_for_status()
    return r.json()


def _berlin(year):
    base = {"service": "WFS", "version": "2.0.0"}
    for layer in (f"brw{year}:brw{year}_vector", f"brw{year}:brw_{year}_vector"):
        try:
            d = _get_json(
                BERLIN_WFS.format(year=year),
                **base,
                request="GetFeature",
                typeNames=layer,
                outputFormat="application/json",
                srsName="EPSG:4326",
            )
        except (requests.RequestException, ValueError):
            continue
        return [
            {"eur": f["properties"]["brw"], "gfz": f["properties"].get("gfz"), "geometry": f["geometry"]}
            for f in d["features"]
            if (f["properties"].get("nutzung") or "").startswith("W")
        ]
    return []


def _brandenburg(year, bbox):
    zones, offset, size = [], 0, 1000
    while True:
        d = _get_json(
            BRANDENBURG_API,
            f="json",
            limit=size,
            offset=offset,
            stichtag=f"{year}-01-01",
            bbox=",".join(map(str, bbox)),
        )
        for f in d["features"]:
            p = f["properties"]
            use = str((p.get("nutzung") or {}).get("art") or "")
            # 11xx is residential land, 1200-1219 mixed land, which is what old village centres are;
            # development state 1000 is land that may be built on now
            if p.get("entwicklungszustand") == "1000" and (use.startswith("11") or use.startswith(("120", "121"))):
                gfz = p.get("geschossflaechenzahl") or [None]
                zones.append({"eur": p["bodenrichtwert"], "gfz": gfz[0], "geometry": f["geometry"]})
        offset += size
        if len(d["features"]) < size:
            return zones


def _land_zones(c):
    cached = core.city_dir(c["id"], "land-values.json")
    zones = core.load_json(cached)
    if zones:
        return zones
    import datetime

    for year in (datetime.date.today().year, datetime.date.today().year - 1):
        berlin, around = _berlin(year), _brandenburg(year, c["data_bbox"])
        if berlin and around:
            zones = {"year": year, "zones": berlin + around}
            core.save_compact(zones, cached)
            return zones
    raise core.Problem("The official land values could not be fetched; try again later.")


def land_values(c, places, zones=None):
    """{place id: {land, land_year}}: the middle value of the zones for houses around a place's centre."""
    if c.get("land_values") != "berlin-brandenburg":
        return {}
    zones = zones or _land_zones(c)
    usable = [z for z in zones["zones"] if z["eur"] and (z["gfz"] is None or z["gfz"] <= HOUSE_FLOOR_RATIO)]
    geoms = [shape(z["geometry"]) for z in usable]
    tree = STRtree(geoms)
    out = {}
    for p in places:
        here = Point(p["lon"], p["lat"])
        inside = [usable[i]["eur"] for i in tree.query(here, predicate="within")]
        around = [usable[i]["eur"] for i in tree.query(here, predicate="dwithin", distance=LAND_RADIUS_DEG)]
        values = inside if inside and not p["city"] else around
        if values:
            out[p["id"]] = {"land": round(statistics.median(values)), "land_year": zones["year"]}
    return out


# -------------------------------------------------------- your own figures
OWN_FIELDS = {"rent_eur_m2": "own_rent", "house_eur": "own_house"}


def read_own(lines):
    """{(town, place): record} from a CSV with the columns town, place, rent_eur_m2, house_eur, note.

    An empty place means the whole town.
    """
    lines = list(lines)
    delimiter = ";" if lines and ";" in lines[0] else ","  # German spreadsheets save CSV with semicolons
    out = {}
    for n, r in enumerate(csv.DictReader(lines, delimiter=delimiter), 2):
        rec = {}
        for column, key in OWN_FIELDS.items():
            text = (r.get(column) or "").strip()
            if text:
                try:
                    rec[key] = float(text)
                except ValueError:
                    raise core.Problem(
                        f"prices.csv, line {n}: '{text}' is not a number (write 14.50, without thousands separators)"
                    ) from None
        if (r.get("note") or "").strip():
            rec["own_note"] = r["note"].strip()
        if rec:
            out[((r.get("town") or "").strip().lower(), (r.get("place") or "").strip().lower())] = rec
    return out


def own_prices(cid, places):
    """Your figures per place, from data/<city>/prices.csv if you made one."""
    path = core.city_dir(cid, "prices.csv")
    if not path.exists():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        own = read_own(f)
    found = {}
    for p in places:
        town = p["town"].lower()
        rec = {**own.get((town, ""), {}), **own.get((town, p["name"].lower()), {})}
        if rec:
            found[p["id"]] = rec
    return found
