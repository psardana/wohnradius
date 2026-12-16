"""Door-to-door times from every place to one workplace."""

import datetime
from concurrent.futures import ThreadPoolExecutor

from . import core, routing
from .core import Problem, km

PARK_MIN = 8  # find a space, walk to the platform, wait
MAX_FAILED = 10  # unanswered questions to the router before a whole run is given up
LOCAL_FACTOR = 1.2  # short drives to a station at rush hour, against empty roads
STATION_WALK_MIN = 7  # largest walk inside and around a station when changing from the car
PARK_RIDE_MIN_KM = 1.2


def base(cid):
    b = core.load_json(core.city_dir(cid, "base.json"))
    if not b:
        raise Problem(f"{cid} has no place data yet. Run: wohnradius prepare {cid}")
    return b


def park_and_ride(candidates):
    """Best station to drive to. Each candidate: (station, drive minutes on empty roads, km, train minutes)."""
    best = None
    for s, drive, dist, train in candidates:
        if dist < PARK_RIDE_MIN_KM:
            continue
        local = round(drive * LOCAL_FACTOR)
        total = local + PARK_MIN + train
        rank = total + (0 if s["pr_lots"] else 4)  # a station without mapped parking has to be clearly faster
        if best is None or rank < best[0]:
            best = (rank, {"t": total, "st": s["name"], "drive": local, "km": round(dist, 1), "train": train})
    return best[1] if best else None


def compute(cid, slug, progress=None):
    """Write data/<city>/workplaces/<slug>/times.json."""
    c, w = core.city(cid), core.workplace(cid, slug)
    work = (w["lat"], w["lon"])
    b = base(cid)
    places, stations = b["places"], b["stations"]
    day = core.travel_day(c)
    driving = routing.Driving(cid)
    tell = progress or (lambda text, part=None: None)
    failed = routing.failures()

    def check(pool):
        """A router that stops answering must not end up as 'no connection' on the map."""
        if routing.failures() - failed > MAX_FAILED:
            pool.shutdown(wait=False, cancel_futures=True)
            raise Problem("The timetable router stopped answering, so nothing was saved. Try again.")

    with routing.motis(cid), ThreadPoolExecutor(12) as pool:
        tell(f"{len(stations)} stations")
        trains = dict(
            zip(
                (s["name"] for s in stations),
                pool.map(lambda s: routing.morning((s["lat"], s["lon"]), work, day, STATION_WALK_MIN), stations),
                strict=True,
            )
        )
        check(pool)
        if not any(trains.values()):
            raise Problem(f"No trips to {w['label']} were found on {day}. Is the workplace near public transport?")
        tell(f"{len(places)} places")

        def ride(p):
            at = (p["lat"], p["lon"])
            return (routing.morning(at, work, day), routing.evening(at, work, day), routing.last_home(at, work, day))

        rides = []
        for n, r in enumerate(pool.map(ride, places), 1):
            rides.append(r)
            check(pool)
            if n % 20 == 0:
                tell(f"{n} of {len(places)} places", n / len(places))

    tell("drive times")
    out = {}
    for p, (am, pm, last) in zip(places, rides, strict=True):
        at = (p["lat"], p["lon"])
        near = (
            []
            if p["city"]
            else sorted(
                (s for s in stations if trains[s["name"]] and km(*at, s["lat"], s["lon"]) <= 20),
                key=lambda s: km(*at, s["lat"], s["lon"]),
            )[:10]
        )
        drives = driving.times(at, [work] + [(s["lat"], s["lon"]) for s in near])
        candidates = [(s, d[0], d[1], trains[s["name"]]["t"]) for s, d in zip(near, drives[1:], strict=True) if d]
        out[str(p["id"])] = {
            "pt": am,
            "pm": pm,
            "last": last,
            "pr": park_and_ride(candidates),
            "car": {"free": round(drives[0][0]), "km": round(drives[0][1], 1)} if drives[0] else None,
        }
    core.save_compact(
        {"day": day.isoformat(), "computed": datetime.datetime.now().isoformat(timespec="minutes"), "places": out},
        core.workplace_dir(cid, slug, "times.json"),
    )
    return day


def to_point(c, work, at, day):
    """Morning and evening trip for a single address; the router must be running."""
    failed = routing.failures()
    trip = {"am": routing.morning(at, work, day), "pm": routing.evening(at, work, day), "day": day.isoformat()}
    if routing.failures() > failed:
        raise Problem("The timetable router did not answer. Try again in a minute.")
    return trip
