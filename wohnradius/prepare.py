"""One-time set-up of a city: fetch the open inputs and turn them into what the routing engines and the map need.

Every step is skipped when its result is already there, so an interrupted run can simply be started again.
"""

import datetime
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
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


def say(text):
    print("·", text, flush=True)


def tool(name, hint):
    path = shutil.which(name)
    if not path:
        raise Problem(f"'{name}' is needed and was not found. {hint}")
    return path


def download(url, target):
    if target.exists():
        return
    say(f"downloading {url}")
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with requests.get(url, stream=True, timeout=60) as r:
        if r.status_code != 200:
            raise Problem(f"{url} answered {r.status_code}")
        with open(part, "wb") as f:
            for block in r.iter_content(1 << 20):
                f.write(block)
    os.replace(part, target)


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
    parts = []
    for source in c["osm_sources"]:
        whole = core.DOWNLOADS / f"{source.split('/')[-1]}.osm.pbf"
        download(OSM_URL.format(source), whole)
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
    if feed.exists() and refresh:
        age = datetime.datetime.now() - datetime.datetime.fromtimestamp(feed.stat().st_mtime)
        if age > datetime.timedelta(days=FEED_MAX_AGE_DAYS):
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
            port=routing.PORT,
        )
    )
    say("importing the timetable into the router (a few minutes)")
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
    say("building the road network (a few minutes)")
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
    c = core.city(cid)
    install_motis()
    if not only_timetable:
        map_extract(c)
    timetable(c, refresh=only_timetable)
    if not only_timetable:
        if not core.city_dir(cid, "osm", "roads.json.gz").exists():
            say("reading places, shops, schools and nature from the map")
            say(str(osm.extract(c)))
        basemap(c)
        roads(c)
    router(c, refresh=only_timetable)
    say(f"{c['name']} is ready")
