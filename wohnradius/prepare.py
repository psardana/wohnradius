"""One-time set-up of a city: fetch the open inputs and turn them into what the routing engines and the map need.

Every step is skipped when its result is already there, so an interrupted run can simply be started again.
"""

import datetime
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

import requests

from . import core, gtfs, osm, routing
from .core import Problem

FEED_URL = "https://download.gtfs.de/germany/free/latest.zip"
OSM_URL = "https://download.geofabrik.de/europe/germany/{}-latest.osm.pbf"
BASEMAP_URL = "https://build.protomaps.com/{}.pmtiles"
MOTIS_VERSION = "v2.11.4"
MOTIS_URL = "https://github.com/motis-project/motis/releases/download/{}/{}"
FEED_MAX_AGE_DAYS = 21


STEPS = [
    ("tools", "Route planner"),
    ("map", "Map of the area"),
    ("timetable", "Train and bus timetable"),
    ("read", "Places, shops, schools and nature"),
    ("basemap", "Map background"),
    ("roads", "Roads"),
    ("router", "Connections"),
    ("places", "Neighbourhoods"),
    ("prices", "Rents and prices"),
    ("trips", "Every trip to your workplace"),
]


def say(text, part=None):
    core.now.tell(text, part)


def missing_tools():
    """Programs that have to be installed first, with the command that does it."""
    need = {"osmium": "osmium-tool", "pmtiles": "pmtiles"}
    gone = [package for name, package in need.items() if not shutil.which(name)]
    return (
        {"tools": gone, "command": "brew install " + " ".join(gone) if shutil.which("brew") else ""} if gone else None
    )


def tool(name, hint):
    path = shutil.which(name)
    if not path:
        raise Problem(f"'{name}' is needed and was not found. {hint}")
    return path


def size_of(url):
    """Bytes behind an address, or 0 if the server does not say."""
    try:
        r = requests.head(url, timeout=15, allow_redirects=True)
        return int(r.headers.get("Content-Length") or 0) if r.status_code == 200 else 0
    except requests.RequestException:
        return 0


def time_left(seconds):
    minutes = math.ceil(seconds / 60)
    return f", about {minutes} min left" if minutes > 1 else ", nearly there"


def download(url, target, before=0, total=0):
    """Fetch a file, going on where an earlier try stopped. `before` and `total` count several files as one."""
    if target.exists():
        return
    print("· downloading", url, flush=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    tag = target.with_name(target.name + ".tag")  # which version of the file the part belongs to
    for attempt in range(4):
        have = part.stat().st_size if part.exists() and tag.exists() else 0
        headers = {"Accept-Encoding": "identity"}  # sizes have to mean the file itself
        if have:
            headers |= {"Range": f"bytes={have}-", "If-Range": tag.read_text()}
        try:
            with requests.get(url, stream=True, timeout=60, headers=headers) as r:
                if r.status_code == 416:  # the part is already longer than the file
                    part.unlink()
                    continue
                if r.status_code not in (200, 206):
                    raise Problem(f"{url} answered {r.status_code}. Try again later.")
                if r.status_code == 200:
                    have = 0
                    tag.unlink(missing_ok=True)
                    version = r.headers.get("ETag") or r.headers.get("Last-Modified")
                    if version and not version.startswith("W/"):
                        tag.write_text(version)
                length = int(r.headers.get("Content-Length") or 0)  # some servers do not say
                size = have + length if length else 0
                everything, done, began = max(total, before + size) if size else 0, have, time.time()
                with open(part, "ab" if have else "wb") as f:
                    for block in r.iter_content(1 << 18):
                        f.write(block)
                        done += len(block)
                        if not everything:
                            say(f"{done / 1e6:.0f} MB", 0)
                            continue
                        spent, left = time.time() - began, everything - before - done
                        note = time_left(left * spent / (done - have)) if spent > 8 else ""
                        said = f"{(before + done) / 1e6:.0f} of {everything / 1e6:.0f} MB{note}"
                        say(said, (before + done) / everything)
                if done < size:
                    raise requests.ConnectionError("the connection ended early")
            break
        except requests.RequestException:
            if attempt == 3:
                raise Problem(
                    f"The download from {url.split('/')[2]} stopped. Check the connection, then continue; "
                    "what has arrived is kept."
                ) from None
            time.sleep(3 * (attempt + 1))
    else:
        raise Problem(f"{url} could not be downloaded.")
    os.replace(part, target)
    tag.unlink(missing_ok=True)


def install_motis():
    folder = core.TOOLS / "motis"
    if (folder / "motis").exists() or (folder / "motis.exe").exists():
        say("MOTIS is already installed")
        return
    system, arm = platform.system(), platform.machine().lower() in ("arm64", "aarch64")
    name = {
        ("Darwin", True): "motis-macos-arm64.tar.bz2",
        ("Linux", True): "motis-linux-arm64.tar.bz2",
        ("Linux", False): "motis-linux-amd64.tar.bz2",
        ("Windows", False): "motis-windows.zip",
    }.get((system, arm))
    if not name:
        raise Problem(
            "There is no ready-made MOTIS for this computer. Build it from "
            "https://github.com/motis-project/motis and put it in tools/motis/."
        )
    archive = core.DOWNLOADS / name
    download(MOTIS_URL.format(MOTIS_VERSION, name), archive)
    part = folder.with_name("motis.part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(part)
    else:
        with tarfile.open(archive) as t:
            t.extractall(part, filter="data")
    if folder.exists():
        raise Problem(f"{folder} exists but holds no MOTIS. Move it away and try again.")
    part.rename(folder)
    say(f"MOTIS {MOTIS_VERSION} installed")


def map_extract(c):
    out = core.city_dir(c["id"], "region.osm.pbf")
    if out.exists():
        return
    osmium = tool("osmium", "Install osmium-tool (macOS: brew install osmium-tool, Debian: apt install osmium-tool).")
    out.parent.mkdir(parents=True, exist_ok=True)
    files = [(OSM_URL.format(x), core.DOWNLOADS / f"{x.split('/')[-1]}.osm.pbf") for x in c["osm_sources"]]
    sizes = {url: size_of(url) for url, whole in files if not whole.exists()}
    parts, before = [], 0
    for url, whole in files:
        download(url, whole, before, sum(sizes.values()))
        before += sizes.get(url, 0)
    for _, whole in files:
        part = out.with_name(f"part-{whole.name}")
        say(f"cutting {whole.name} to the region")
        subprocess.run(
            [
                osmium,
                "extract",
                "-b",
                ",".join(map(str, c["data_bbox"])),
                "-s",
                "smart",
                "-S",
                "types=multipolygon,boundary",
                whole,
                "-o",
                part,
                "--overwrite",
                "--no-progress",
            ],
            check=True,
        )
        parts.append(part)
    merged = out.with_name("merged.osm.pbf")
    if len(parts) == 1:
        os.replace(parts[0], merged)
    else:
        subprocess.run([osmium, "merge", *parts, "-o", merged, "--overwrite", "--no-progress"], check=True)
        for p in parts:
            p.unlink()
    os.replace(merged, out)


def timetable(c, refresh=False):
    out = gtfs.region_file(c["id"])
    if out.exists() and not refresh:
        return
    feed = core.DOWNLOADS / "germany-gtfs.zip"
    if feed.exists():
        age = datetime.datetime.now() - datetime.datetime.fromtimestamp(feed.stat().st_mtime)
        if age > datetime.timedelta(days=1 if refresh else FEED_MAX_AGE_DAYS):
            feed.unlink()
    download(FEED_URL, feed)
    say("cutting the Germany timetable to the region")
    part = out.with_name("gtfs.part.zip")
    gtfs.cut(feed, part, c["data_bbox"])
    os.replace(part, out)


MOTIS_CONFIG = """\
osm: {osm}
server:
  host: 127.0.0.1
  port: {port}
timetable:
  first_day: {first}
  num_days: {days}
  with_shapes: false
  adjust_footpaths: true
  link_stop_distance: 100
  datasets:
    region:
      path: {gtfs}
street_routing: true
osr_footpath: true
geocoding: true
reverse_geocoding: false
"""


def router(c, refresh=False):
    folder = core.city_dir(c["id"], "motis")
    done = folder / "imported.json"
    if done.exists() and not refresh:
        return
    binary = routing.motis_binary()
    if routing.running_city() == c["id"]:
        routing.stop_motis()
    folder.mkdir(parents=True, exist_ok=True)
    done.unlink(missing_ok=True)
    today = datetime.date.today()
    first, days = today.isoformat(), (gtfs.last_day(gtfs.region_file(c["id"])) - today).days
    if days < 7:
        raise Problem(f"The timetable has run out. Run: wohnradius prepare {c['id']} --timetable")
    (folder / "config.yml").write_text(
        MOTIS_CONFIG.format(
            osm=core.city_dir(c["id"], "region.osm.pbf"),
            gtfs=gtfs.region_file(c["id"]),
            first=first,
            days=days,
            port=8180,
        )
    )
    say("joining timetable, streets and paths")
    with open(folder / "import.log", "w") as log:
        if subprocess.run([binary, "import"], cwd=folder, stdout=log, stderr=subprocess.STDOUT).returncode:
            raise Problem(f"The timetable import failed; see {folder / 'import.log'}")
    core.save_json({"first_day": first, "num_days": days}, done)


def roads(c):
    folder = core.city_dir(c["id"], "valhalla")
    config = folder / "valhalla.json"
    if config.exists():
        return
    import valhalla

    folder.mkdir(parents=True, exist_ok=True)
    tiles = folder / "tiles"
    tiles.mkdir(exist_ok=True)
    settings = valhalla.get_config(tile_extract="", tile_dir=str(tiles))
    settings["mjolnir"].update(concurrency=max(1, (os.cpu_count() or 2) // 2), admin="", timezone="")
    settings["service_limits"]["auto"]["max_matrix_distance"] = 400000
    draft = folder / "draft.json"
    draft.write_text(json.dumps(settings))
    say("building the road network")
    scripts = Path(sys.executable).parent  # the build tool looks itself up on PATH
    env = {**os.environ, "PATH": f"{scripts}{os.pathsep}{os.environ.get('PATH', '')}"}
    with open(folder / "build.log", "w") as log:
        ok = subprocess.run(
            [scripts / "valhalla_build_tiles", "-c", draft, core.city_dir(c["id"], "region.osm.pbf")],
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
        )
    if ok.returncode:
        raise Problem(f"Building the road network failed; see {folder / 'build.log'}")
    os.replace(draft, config)


def basemap(c):
    out = core.WEB / "tiles" / f"{c['id']}.pmtiles"
    if out.exists():
        return
    pmtiles = tool("pmtiles", "Install it from https://github.com/protomaps/go-pmtiles (macOS: brew install pmtiles).")
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    bbox = ",".join(map(str, c["map_bounds"]))
    say("fetching the base map")
    for back in range(1, 8):
        day = (datetime.date.today() - datetime.timedelta(days=back)).strftime("%Y%m%d")
        r = subprocess.run(
            [pmtiles, "extract", BASEMAP_URL.format(day), part, f"--bbox={bbox}", "--maxzoom=12"], capture_output=True
        )
        if r.returncode == 0 and part.exists():
            os.replace(part, out)
            return
    raise Problem("Could not fetch the base map from build.protomaps.com.")


def prepare(cid, only_timetable=False):
    """Everything up to the routing data. Steps whose result is there are skipped."""
    c, step = core.city(cid), core.now.start
    step("tools")
    install_motis()
    if not only_timetable:
        step("map")
        map_extract(c)
    step("timetable")
    timetable(c, refresh=only_timetable)
    if not only_timetable:
        step("read")
        if not core.city_dir(cid, "osm", "roads.json.gz").exists():
            say("reading the map")
            osm.extract(c)
        step("basemap")
        basemap(c)
        step("roads")
        roads(c)
    step("router")
    router(c, refresh=only_timetable)


def run_out(c):
    """The free timetable covers about a month; after that an area needs the current one."""
    if not core.city_dir(c["id"], "motis", "imported.json").exists():
        return False
    try:
        return not core.travel_day(c)
    except Problem:
        return True


def complete(cid, slug, refresh=False):
    """From nothing to a finished map for one workplace."""
    from . import commute, places, site

    ready = core.city_dir(cid, "base.json").exists()
    prepare(cid, only_timetable=ready and (refresh or run_out(core.city(cid))))
    if refresh or not core.city_dir(cid, "base.json").exists():
        core.now.start("places")
        places.build(cid, tell=core.now.start, refresh=refresh)
    core.now.start("trips")
    commute.compute(cid, slug, progress=say)
    site.update(cid)
    core.now.finish()
