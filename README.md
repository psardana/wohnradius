# Wohnradius

**Where could I live, if I work here?** Wohnradius takes one workplace and ranks every town, village and city quarter around it: by the real door-to-door commute, and by what it is like to live there.

Listing sites start from a flat and tell you how far it is. This starts from your workplace and shows you the places you might not have thought of, before you look at a single listing.

![Map of Munich with ranked places](docs/screenshot.jpg)

- **Door-to-door times for every place**, not circles on a map: walking, waiting, changes, park and ride, and driving at rush hour.
- **A neighbourhood check** for each place: supermarket, schools, childcare, forest, lakes, distance to motorway and railway.
- **Your priorities decide the order.** Six sliders, and the ranking follows at once.
- **Runs on your own computer.** Your workplace and the listings you save never leave it. No account, no keys, no running costs.
- **Open data only**, with the method written down in [docs/method.md](docs/method.md).

Munich and Berlin are included. [Adding another German city](docs/add-a-city.md) takes one small file.

## Quick start

You need Python 3.11 or newer, about 10 GB of free disk space while setting up, and two small tools: [osmium-tool](https://osmcode.org/osmium-tool/) and [pmtiles](https://github.com/protomaps/go-pmtiles/releases).

```bash
git clone https://github.com/psardana/wohnradius.git
cd wohnradius
python3 -m venv .venv
.venv/bin/pip install -e .
```

Download a city's open data and build its routing data. You do this once per city.

```bash
.venv/bin/wohnradius prepare munich
```

Add your workplace. Your computer then works out every trip to it, which takes about a minute on a recent Mac.

```bash
.venv/bin/wohnradius add munich "Marienplatz 1, München"
```

Open the map at http://localhost:8712:

```bash
.venv/bin/wohnradius serve
```

More workplaces can be added on the page itself. The free timetable covers about a month, so before you compute again later, fetch a new one with `wohnradius prepare munich --timetable`.

It is developed on macOS. The parts it uses also exist for Linux, where it should work but has not been tried yet. On Windows, use WSL.

## What it cannot tell you

- **What a flat costs today.** There is no open data on current asking prices in Germany. Rents shown are what existing tenants paid in the 2022 census: good for comparing places, too low for planning a budget. For houses, Berlin and Brandenburg publish land values, which gives a rough estimate; Bavaria does not, so buying around Munich is ranked without prices.
- **Delays.** Times come from the published timetable, with a few spare minutes at every change. Long-distance trains such as ICE and IC are left out.
- **Traffic.** Rush hour is the empty-road time multiplied by a factor you can set.

You can add prices you have found yourself: copy [prices.example.csv](prices.example.csv) to `data/<city>/prices.csv`, fill it in, and run `wohnradius prepare <city>` again. The ranking uses them once there are at least five. That file stays on your computer.

## How it works

| Step | Tool | Open data |
| --- | --- | --- |
| Public transport | [MOTIS](https://github.com/motis-project/motis), running locally | Germany timetable from [gtfs.de](https://gtfs.de) / DELFI |
| Driving | [Valhalla](https://github.com/valhalla/valhalla), running locally | [OpenStreetMap](https://www.openstreetmap.org) |
| Shops, schools, nature, noise | this project | OpenStreetMap |
| Rents | this project | [Zensus 2022](https://www.zensus2022.de) |
| Land values | this project | Geoportal Berlin, LGB Brandenburg |
| Map | [MapLibre](https://maplibre.org), [Protomaps](https://protomaps.com) | OpenStreetMap |

`wohnradius demo` writes a static site with the example workplaces only, which any web host can serve. See [docs/demo.md](docs/demo.md).

## Licences

The code is under the [MIT licence](LICENSE). The data is not: each source has its own terms and needs its credit, also in anything you publish from it. See [DATA.md](DATA.md).

Contributions are welcome, new cities most of all: [CONTRIBUTING.md](CONTRIBUTING.md).
