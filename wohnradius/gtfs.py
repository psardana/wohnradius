"""Cut the Germany-wide timetable to one region, and count the trains at its stations."""

import collections
import csv
import datetime
import io
import re
import statistics
import zipfile

from . import core

TABLES = ("trips.txt", "stops.txt", "routes.txt", "agency.txt", "calendar.txt", "calendar_dates.txt")


# Trains that commuter tickets do not cover. The feed files them under regional trains, so only the name tells.
LONG_DISTANCE = re.compile(r"(ICE?|ECE?|FLX|RJX?|NJ|EN|TGV|THA|EST|WB|D)\s*\d*")
SAME_STATION_KM = 0.3


def rows(z, name):
    with z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))


def cut(source, target, bbox):
    """Keep every trip that stops at least once inside (west, south, east, north), with all its stops."""
    west, south, east, north = bbox
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zout:

        def write(name, keep):
            n = 0
            with zin.open(name) as f:
                header = next(csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig", newline="")))
            with zout.open(name, "w", force_zip64=True) as raw:
                out = io.TextIOWrapper(raw, encoding="utf-8", newline="")
                w = csv.DictWriter(out, fieldnames=header, lineterminator="\n")
                w.writeheader()
                for r in rows(zin, name):
                    if keep(r):
                        w.writerow(r)
                        n += 1
                out.flush()
                out.detach()
            return n

        def inside(s):
            try:
                return west <= float(s["stop_lon"]) <= east and south <= float(s["stop_lat"]) <= north
            except ValueError:
                return False

        names = set(zin.namelist())
        in_box = {s["stop_id"] for s in rows(zin, "stops.txt") if inside(s)}
        fast = {r["route_id"] for r in rows(zin, "routes.txt") if is_long_distance(r)}
        skip = {t["trip_id"] for t in rows(zin, "trips.txt") if t["route_id"] in fast}
        trips = {t["trip_id"] for t in rows(zin, "stop_times.txt") if t["stop_id"] in in_box} - skip
        stops, routes, services, agencies = set(), set(), set(), set()

        def keep_time(r):
            if r["trip_id"] not in trips:
                return False
            stops.add(r["stop_id"])
            return True

        def keep_trip(r):
            if r["trip_id"] not in trips:
                return False
            routes.add(r["route_id"])
            services.add(r["service_id"])
            return True

        def keep_route(r):
            if r["route_id"] not in routes:
                return False
            agencies.add(r.get("agency_id", ""))
            return True

        write("stop_times.txt", keep_time)
        count = write("trips.txt", keep_trip)
        stops |= {
            s["parent_station"] for s in rows(zin, "stops.txt") if s["stop_id"] in stops and s.get("parent_station")
        }
        write("stops.txt", lambda r: r["stop_id"] in stops)
        write("routes.txt", keep_route)
        write("agency.txt", lambda r: r.get("agency_id", "") in agencies)
        for name in ("calendar.txt", "calendar_dates.txt"):
            if name in names:
                write(name, lambda r: r["service_id"] in services)
        for name in ("feed_info.txt", "attributions.txt"):
            if name in names:
                zout.writestr(name, zin.read(name))
    return count


def _active(z, day):
    ymd, weekday = day.strftime("%Y%m%d"), day.strftime("%A").lower()
    on = set()
    if "calendar.txt" in z.namelist():
        on = {
            c["service_id"]
            for c in rows(z, "calendar.txt")
            if c[weekday] == "1" and c["start_date"] <= ymd <= c["end_date"]
        }
    if "calendar_dates.txt" in z.namelist():
        for c in rows(z, "calendar_dates.txt"):
            if c["date"] == ymd:
                (on.add if c["exception_type"] == "1" else on.discard)(c["service_id"])
    return on


def last_day(path):
    """Last date with a full service; the free feed covers about a month and thins out at the end."""
    with zipfile.ZipFile(path) as z:
        first = None
        if "calendar.txt" in z.namelist():
            first = min((c["start_date"] for c in rows(z, "calendar.txt")), default=None)
        if "calendar_dates.txt" in z.namelist():
            first = min([first or "9", *(c["date"] for c in rows(z, "calendar_dates.txt"))])
        day = datetime.datetime.strptime(first, "%Y%m%d").date()
        counts = {}
        for n in range(0, 120, 7):  # compare the same weekday with itself
            d = day + datetime.timedelta(days=n)
            counts[d] = len(_active(z, d))
    full = [d for d, n in counts.items() if n >= 0.6 * max(counts.values())]
    return max(full) + datetime.timedelta(days=6)


def is_rail(route_type):
    """Trains and underground: basic types 1 and 2, or the extended 100 and 400 series that split them into kinds."""
    t = int(route_type or 0)
    return t in (1, 2) or 100 <= t < 200 or 400 <= t < 500


def is_long_distance(route):
    return is_rail(route["route_type"]) and bool(LONG_DISTANCE.fullmatch(route["route_short_name"].strip()))


def station_name(name):
    """Plain name: without the platform, the S-Bahn sign and the word for station."""
    name = re.sub(r"\s+(Gl\.?|Gleis)\s*\d+.*$", "", name.strip())
    name = re.sub(r"^([SU]\+?U?\s+(?=\w)|Bahnhof,\s*)", "", name)
    return re.sub(r"(\s+Bhf|\s+Bahnhof|\s*\(b Berlin\))$", "", name)


def merge(found):
    """One entry per station: operators name the same one differently. The busiest entry gives the name."""
    out = []
    for s in sorted(found, key=lambda s: -(s["peak"] + s["off"])):
        near = [o for o in out if core.km(s["lat"], s["lon"], o["lat"], o["lon"]) <= SAME_STATION_KM]
        if not near:
            out.append({**s, "name": station_name(s["name"])})
            continue
        o = near[0]
        o["lines"] = [*o["lines"], *(x for x in s["lines"] if x not in o["lines"])]
        o["urban"] = o["urban"] or s["urban"]
        o["peak"], o["off"] = round(o["peak"] + s["peak"], 1), round(o["off"] + s["off"], 1)
    seen = collections.Counter(o["name"] for o in out)
    for o, original in ((o, o["name"]) for o in out):
        if seen[original] > 1:  # two towns, one name: keep them apart
            seen[original] -= 1
            o["name"] = f"{original} ({seen[original] + 1})"
    return sorted(out, key=lambda s: s["name"])


def seconds(hhmmss):
    h, m, s = hhmmss.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def stations(path, day, in_city=None):
    """Rail stations outside the city with trains into it, or every station and train if no city is given.

    in_city(lat, lon) says whether a point lies inside the city. Returns name, position, lines and trains per hour
    towards the city (6:30-9:00 and 10:00-15:00).
    """
    with zipfile.ZipFile(path) as z:
        on = _active(z, day)
        lines = {
            r["route_id"]: r["route_short_name"].strip() for r in rows(z, "routes.txt") if is_rail(r["route_type"])
        }
        trips = {
            t["trip_id"]: lines[t["route_id"]]
            for t in rows(z, "trips.txt")
            if t["route_id"] in lines and t["service_id"] in on
        }
        stops = {
            s["stop_id"]: (s["stop_name"], float(s["stop_lat"]), float(s["stop_lon"]))
            for s in rows(z, "stops.txt")
            if s["stop_lat"] and s["stop_lon"]
        }
        calls = collections.defaultdict(list)
        for t in rows(z, "stop_times.txt"):
            if t["trip_id"] in trips and t["stop_id"] in stops:
                calls[t["trip_id"]].append(
                    (int(t["stop_sequence"]), t["stop_id"], t["departure_time"] or t["arrival_time"])
                )
    used = {sid for c in calls.values() for _, sid, _ in c}
    city_stops = {sid for sid in used if in_city(stops[sid][1], stops[sid][2])} if in_city else set()

    found = {}
    for tid, sequence in calls.items():
        sequence.sort()
        last_city = max((i for i, (_, sid, _) in enumerate(sequence) if sid in city_stops), default=-1)
        # nobody can leave from the last stop of a train
        for _, sid, dep in sequence[: last_city + 1] if in_city else sequence[:-1]:
            if sid in city_stops:
                continue
            name, lat, lon = stops[sid]
            s = found.setdefault(name, {"lat": [], "lon": [], "lines": collections.Counter(), "peak": 0, "off": 0})
            s["lat"].append(lat)
            s["lon"].append(lon)
            s["lines"][trips[tid]] += 1
            t = seconds(dep)
            s["peak"] += 6.5 * 3600 <= t < 9 * 3600
            s["off"] += 10 * 3600 <= t < 15 * 3600

    out = []
    for name, s in found.items():
        regular = [line for line, n in s["lines"].most_common() if n >= 4]  # leave out the odd diverted train
        if regular:
            out.append(
                {
                    "name": name,
                    "lat": round(statistics.median(s["lat"]), 5),
                    "lon": round(statistics.median(s["lon"]), 5),
                    "lines": regular,
                    "urban": any(re.fullmatch(r"[SU]\s?\d+", x) for x in regular),
                    "peak": round(s["peak"] / 2.5, 1),
                    "off": round(s["off"] / 5, 1),
                }
            )
    return merge(out)


def region_file(cid):
    return core.city_dir(cid, "gtfs.zip")
