"""Write the files the page reads. `demo=True` leaves out everything that belongs to one person."""

import datetime
import shutil

from . import core, osm, prices
from .commute import LOCAL_FACTOR, PARK_MIN, base
from .routing import TRANSFER_MARGIN_MIN

OPEN_PRICES = {"rent", "rent_flats", "rent_radius", "land", "land_year"}


def city_file(c, out, demo=False):
    """City data that is the same for every workplace: places, stations and rail lines."""
    b = base(c["id"])
    own = {} if demo else prices.own_prices(c["id"], b["places"])
    places = [{**p, "price": {**p["price"], **own.get(p["id"], {})}} for p in b["places"]]
    if demo:  # asking prices belong to the sites they were read from; only open data may be published
        places = [{**p, "price": {k: v for k, v in p["price"].items() if k in OPEN_PRICES}} for p in places]
    core.save_compact(
        {
            "id": c["id"],
            "name": c["name"],
            "centre": c["centre"],
            "bounds": c["map_bounds"],
            "state": c["state"],
            "hub": bool(c.get("admin")),
            "built": b["built"],
            "has_land": any("land" in p["price"] for p in places),
            "has_own": bool(own),
            "places": places,
            "assume": {"park_min": PARK_MIN, "local_factor": LOCAL_FACTOR, "margin_min": TRANSFER_MARGIN_MIN},
        },
        out / c["id"] / "city.json",
    )

    def collection(features):
        return {"type": "FeatureCollection", "features": features}

    rail = []
    for r in osm.load(c["id"], "rail"):
        cls = next((k for k in ("sbahn", "ubahn", "regional") if k in r["cls"]), None)
        if cls:
            rail.append(
                {
                    "type": "Feature",
                    "properties": {"cls": cls},
                    "geometry": {"type": "LineString", "coordinates": r["pts"]},
                }
            )
    core.save_compact(collection(rail), out / c["id"] / "rail.geojson")
    roads = [
        {
            "type": "Feature",
            "properties": {"ref": (r["ref"] or "").split(";")[0].strip()},
            "geometry": {"type": "LineString", "coordinates": r["pts"]},
        }
        for r in osm.load(c["id"], "roads")
    ]
    core.save_compact(collection(roads), out / c["id"] / "roads.geojson")
    core.save_compact(
        collection(
            [
                {
                    "type": "Feature",
                    "properties": {
                        "name": s["name"],
                        "lines": ", ".join(s["lines"]),
                        "urban": s["urban"],
                        "peak": s["peak"],
                        "off": s["off"],
                        "lots": s["pr_lots"],
                        "spaces": s["pr_spaces"],
                        "charging": s.get("charging", 0),
                    },
                    "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
                }
                for s in b["stations"]
            ]
        ),
        out / c["id"] / "stations.geojson",
    )


def workplace_file(cid, w, out):
    t = core.load_json(core.workplace_dir(cid, w["slug"], "times.json"))
    if not t:
        return False
    core.save_compact(
        {"workplace": {k: w[k] for k in ("slug", "label", "lat", "lon", "example")}, **t},
        out / cid / f"work-{w['slug']}.json",
    )
    return True


def index_file(out, demo=False):
    """The list of cities and workplaces the page offers."""
    cities = []
    for cid in core.city_ids():
        if not (out / cid / "city.json").exists():
            continue
        ready = [w for w in core.workplaces(cid) if (out / cid / f"work-{w['slug']}.json").exists()]
        offered = [{k: w[k] for k in ("slug", "label", "example")} for w in ready]
        cities.append({"id": cid, "name": core.city(cid)["name"], "workplaces": offered})
    core.save_json({"demo": demo, "built": datetime.date.today().isoformat(), "cities": cities}, out / "index.json")


def update(cid):
    """Refresh what the local page shows for one city."""
    out = core.WEB / "data"
    city_file(core.city(cid), out)
    known = {f"work-{w['slug']}.json" for w in core.workplaces(cid) if workplace_file(cid, w, out)}
    for stale in (out / cid).glob("work-*.json"):
        if stale.name not in known:
            stale.unlink()
    index_file(out)


def demo(target):
    """A static site with the example workplaces only, ready for any web host."""
    target = core.ROOT / target
    if target.exists():
        if not (target / ".wohnradius-demo").exists():
            raise core.Problem(f"{target} exists and was not made by this command; choose another folder.")
    part = target.with_name(target.name + ".part")  # an earlier demo stays until the new one is complete
    shutil.rmtree(part, ignore_errors=True)
    data = part / "data"
    made = 0
    for cid in core.city_ids():
        c = core.city(cid)
        wanted = {e["slug"] for e in c["examples"]}
        ready = [w for w in core.workplaces(cid) if w["example"] and w["slug"] in wanted]
        if not ready or not core.city_dir(cid, "base.json").exists():
            continue
        city_file(c, data, demo=True)
        made += sum(workplace_file(cid, w, data) for w in ready)
        (part / "tiles").mkdir(exist_ok=True)
        shutil.copy(core.WEB / "tiles" / f"{cid}.pmtiles", part / "tiles")
    if not made:
        raise core.Problem("No example workplace has been computed yet. Run: wohnradius examples <city>")
    index_file(data, demo=True)
    for item in core.WEB.iterdir():
        if item.name in ("data", "tiles") or item.name.startswith("."):
            continue
        (shutil.copytree if item.is_dir() else shutil.copy)(item, part / item.name)
    (part / ".nojekyll").touch()
    (part / ".wohnradius-demo").touch()
    if target.exists():
        shutil.rmtree(target)
    part.rename(target)
    return target, made
