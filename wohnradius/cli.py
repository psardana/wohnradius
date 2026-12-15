"""Command line: set up a city, compute commutes, show the map."""

import argparse
import sys

from . import commute, core, places, prepare, routing, server, site


def say(text):
    print("·", text, flush=True)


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
    server.serve(a.port, a.folder)


def parser():
    p = argparse.ArgumentParser(prog="wohnradius", description="Rank places to live by the commute to your workplace.")
    sub = p.add_subparsers(dest="command", required=True)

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
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        a.run(a)
    except core.Problem as e:
        sys.exit(f"wohnradius: {e}")
    except KeyboardInterrupt:
        routing.stop_motis()
        sys.exit(130)


if __name__ == "__main__":
    main()
