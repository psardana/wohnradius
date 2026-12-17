"""Command line: set up a city, compute commutes, show the map."""

import argparse
import os
import signal
import sys
import threading
import time

from . import commute, core, places, prepare, routing, server, site


def say(text, part=None):
    core.say(text)


def ensure_base(cid, rebuild=False):
    if rebuild or not core.city_dir(cid, "base.json").exists():
        say("working out neighbourhoods and stations")
        places.build(cid)


def cmd_cities(a):
    for cid in core.city_ids():
        c = core.city(cid)
        state = "ready" if core.city_dir(cid, "base.json").exists() else "not set up"
        print(f"{cid:12} {c['name']:12} {state:12} {len(core.workplaces(cid))} workplaces")


def cmd_prepare(a):
    prepare.prepare(a.city, only_timetable=a.timetable)
    ensure_base(a.city, rebuild=a.rebuild or a.timetable)
    site.update(a.city)
    say("next: wohnradius add " + a.city + ' "Street 1, Town"')


def compute(cid, w):
    say(f"computing every trip to {w['label']}")
    day = commute.compute(cid, w["slug"], progress=say)
    site.update(cid)
    say(f"done, for {day}")


def cmd_add(a):
    c = core.city(a.city)
    if a.at:
        try:
            lat, lon = (float(x) for x in a.at.split(","))
        except ValueError:
            raise core.Problem("Write --at as latitude,longitude, for example 48.1402,11.5600") from None
        label = a.address or a.at
    else:
        if not a.address:
            raise core.Problem("Give an address, or a position with --at.")
        with routing.motis(a.city):
            hit = routing.geocode(a.address, c["centre"])
        if not hit:
            raise core.Problem("That address was not found. Try street, number and town, or use --at.")
        lat, lon, label = hit["lat"], hit["lon"], hit["name"]
        say(f"found: {label}")
    if core.km(lat, lon, *c["centre"]) > c["radius_km"]:
        raise core.Problem(f"That is more than {c['radius_km']} km from the centre of {c['name']}.")
    compute(a.city, core.add_workplace(a.city, a.label or label, lat, lon))


def cmd_compute(a):
    for w in core.workplaces(a.city):
        if a.workplace in (None, w["slug"]):
            compute(a.city, w)


def cmd_examples(a):
    c = core.city(a.city)
    have = {w["slug"]: w for w in core.workplaces(a.city)}
    with routing.motis(a.city):
        for e in c["examples"]:
            w = have.get(e["slug"]) or core.add_workplace(a.city, e["label"], e["lat"], e["lon"], e["slug"], True)
            compute(a.city, w)


def cmd_demo(a):
    target, n = site.demo(a.folder)
    say(f"{n} example workplaces written to {target}")


def cmd_serve(a):
    server.serve(a.port, a.folder, show=not a.no_open)


def _end_with_parent():
    parent = os.getppid()
    while os.getppid() == parent:
        time.sleep(2)
    os.kill(os.getpid(), signal.SIGTERM)


def cmd_job(a):
    """Started by the page: works one workplace out and reports into a file."""
    w, path = core.workplace(a.city, a.workplace), core.DATA / "job.json"
    core.now = core.Progress(prepare.STEPS, path, city=a.city, slug=a.workplace, label=w["label"])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    threading.Thread(target=_end_with_parent, daemon=True).start()
    try:
        prepare.complete(a.city, a.workplace, refresh=a.refresh)
    except Exception as e:
        unexpected = f"Something unexpected went wrong ({type(e).__name__}). Details are in data/job.log."
        core.now.about["error"] = str(e) if isinstance(e, core.Problem) else unexpected
        core.now.write()
        raise
    finally:
        routing.stop_motis()


def parser():
    p = argparse.ArgumentParser(
        prog="wohnradius",
        description="Rank places to live by the commute to your workplace. Without a command, the map opens.",
    )
    sub = p.add_subparsers(dest="command", metavar="command")

    def command(name, run, text, city=False):
        s = sub.add_parser(name, help=text, description=text)
        s.set_defaults(run=run)
        if city:
            s.add_argument("city", help="for example munich or berlin")
        return s

    command("cities", cmd_cities, "list the cities and what is set up")
    command("install-motis", lambda a: prepare.install_motis(), "download the public-transport router")
    s = command("prepare", cmd_prepare, "download a city's open data and build its routing data (once)", city=True)
    s.add_argument("--timetable", action="store_true", help="only fetch a new timetable")
    s.add_argument("--rebuild", action="store_true", help="work out the neighbourhood figures again")
    s = command("add", cmd_add, "add your workplace and compute every commute to it", city=True)
    s.add_argument("address", nargs="?", help="street, number and town")
    s.add_argument("--at", help="latitude,longitude instead of an address")
    s.add_argument("--label", help="name to show on the map")
    s = command("compute", cmd_compute, "compute saved workplaces again", city=True)
    s.add_argument("workplace", nargs="?", help="only this one")
    command("examples", cmd_examples, "compute the example workplaces used by the demo", city=True)
    s = command("demo", cmd_demo, "write a static site with the example workplaces")
    s.add_argument("folder", nargs="?", default="site")
    s = command("serve", cmd_serve, "show the map on this computer")
    s.add_argument("--port", type=int, default=8712)
    s.add_argument("--folder", help="serve a demo folder instead, without the parts that need this program")
    s.add_argument("--no-open", action="store_true", help="do not open the browser")
    s = sub.add_parser("job")
    s.set_defaults(run=cmd_job)
    s.add_argument("city")
    s.add_argument("workplace")
    s.add_argument("--refresh", action="store_true")
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    a = parser().parse_args(argv or ["serve"])
    try:
        if os.name == "nt":
            raise core.Problem("On Windows, install WSL and start Wohnradius inside it; see the README.")
        a.run(a)
    except core.Problem as e:
        sys.exit(f"wohnradius: {e}")
    except KeyboardInterrupt:
        routing.stop_motis()
        sys.exit(130)


if __name__ == "__main__":
    main()
