"""Where files live, the travel day, and small helpers shared by every step."""

import datetime
import json
import math
import os
import re
from pathlib import Path

import requests

ROOT = Path(os.environ.get("WOHNRADIUS_HOME", Path(__file__).resolve().parent.parent))
CITIES = ROOT / "cities"
DATA = ROOT / "data"  # downloads, routing data and everything personal; never in git
DOWNLOADS = DATA / "dl"
TOOLS = ROOT / "tools"
WEB = ROOT / "web"


class Problem(Exception):
    """Something the user can fix; shown without a traceback."""


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(obj, path, **kw):
    """Write through a temporary file, so a reader never sees half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, **kw)
    os.replace(tmp, path)


def save_compact(obj, path):
    save_json(obj, path, separators=(",", ":"))


# ------------------------------------------------------------------ cities
def city_ids():
    return sorted(p.stem for p in CITIES.glob("*.json"))


def city(cid):
    c = load_json(CITIES / f"{cid}.json") if cid in city_ids() else None
    if not c:
        raise Problem(f"Unknown city '{cid}'. Available: {', '.join(city_ids())}.")
    c["id"] = cid
    return c


def city_dir(cid, *more):
    return DATA.joinpath(cid, *more)


def web_dir(cid, *more):
    return WEB.joinpath("data", cid, *more)


# -------------------------------------------------------------- workplaces
def workplace_dir(cid, slug, *more):
    return city_dir(cid, "workplaces", slug, *more)


def workplaces(cid):
    """Every saved workplace of a city, oldest first."""
    found = [load_json(p) for p in city_dir(cid, "workplaces").glob("*/workplace.json")]
    return sorted((w for w in found if w), key=lambda w: (w.get("created", ""), w["slug"]))


def workplace(cid, slug):
    w = load_json(workplace_dir(cid, slug, "workplace.json")) if re.fullmatch(r"[a-z0-9-]+", slug or "") else None
    if not w:
        raise Problem(f"Unknown workplace '{slug}' in {cid}.")
    return w


def add_workplace(cid, label, lat, lon, slug=None, example=False):
    base = slug or slugify(label)
    slug, n = base, 2
    while workplace_dir(cid, slug).exists():
        slug, n = f"{base}-{n}", n + 1
    w = {
        "slug": slug,
        "label": label,
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "example": example,
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    save_json(w, workplace_dir(cid, slug, "workplace.json"), indent=1)
    return w


def slugify(text):
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.lower().replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:40].strip("-") or "workplace"


# ---------------------------------------------------------------- geometry
def km(lat1, lon1, lat2, lon2):
    """Straight-line distance; a flat approximation that is good to a few metres at city scale."""
    dx = (lon2 - lon1) * 111.32 * math.cos(math.radians((lat1 + lat2) / 2))
    dy = (lat2 - lat1) * 110.57
    return math.hypot(dx, dy)


# -------------------------------------------------------------- local time
def utc_offset(day):
    """Hours ahead of UTC in Germany on a date (daylight saving runs between the last Sundays of March and October)."""

    def last_sunday(month):
        d = datetime.date(day.year, month, 31)
        return d - datetime.timedelta(days=(d.weekday() + 1) % 7)

    return 2 if last_sunday(3) <= day < last_sunday(10) else 1


def parse_utc(iso):
    return datetime.datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")


def local_hm(iso):
    """UTC timestamp -> local HH:MM."""
    d = parse_utc(iso)
    return (d + datetime.timedelta(hours=utc_offset(d.date()))).strftime("%H:%M")


def utc_iso(day, hhmm, plus_days=0):
    """Local day (a date) and HH:MM -> UTC timestamp."""
    h, m = map(int, hhmm.split(":"))
    d = datetime.datetime.combine(day + datetime.timedelta(days=plus_days), datetime.time(h, m))
    return (d - datetime.timedelta(hours=utc_offset(d.date()))).strftime("%Y-%m-%dT%H:%M:%SZ")


# -------------------------------------------------------------- travel day
def school_holidays(region):
    """School holidays of a state as (first, last) ISO dates, cached for a month."""
    path = DATA / f"holidays-{region}.json"
    cache = load_json(path)
    today = datetime.date.today()
    if cache and cache["fetched"] >= (today - datetime.timedelta(days=30)).isoformat():
        return cache["ranges"]
    try:
        r = requests.get(
            "https://openholidaysapi.org/SchoolHolidays",
            params={
                "countryIsoCode": "DE",
                "subdivisionCode": region,
                "validFrom": today.isoformat(),
                "validTo": (today + datetime.timedelta(days=400)).isoformat(),
            },
            timeout=30,
        )
        ranges = [[h["startDate"], h["endDate"]] for h in r.json()]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return cache["ranges"] if cache else []
    save_json({"fetched": today.isoformat(), "ranges": ranges}, path)
    return ranges


def school_tuesday(holidays, first, last):
    """The first Tuesday from `first` to `last` outside the holidays, or None."""
    d = first
    while d <= last:
        if d.weekday() == 1 and not any(a <= d.isoformat() <= b for a, b in holidays):
            return d
        d += datetime.timedelta(days=1)
    return None


def travel_day(c):
    """A normal working Tuesday that the imported timetable covers."""
    m = load_json(city_dir(c["id"], "motis", "imported.json"))
    if not m:
        raise Problem(f"{c['name']} has no timetable yet. Run: wohnradius prepare {c['id']}")
    start = datetime.date.fromisoformat(m["first_day"])
    end = start + datetime.timedelta(days=m["num_days"] - 2)
    first = max(start, datetime.date.today()) + datetime.timedelta(days=1)
    day = school_tuesday(school_holidays(c["holiday_region"]), first, end)
    if not day:
        raise Problem(f"The timetable has run out. Run: wohnradius prepare {c['id']} --timetable")
    return day
