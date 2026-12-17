# Wohnradius

**Where could I live, if I work here?** Enter a workplace anywhere in Germany. Wohnradius ranks every town, village and city quarter within 55 km: by the real door-to-door commute, by what a flat or house costs there, and by what it is like to live there.

Listing sites start from a flat and tell you how far it is. This starts from your workplace and shows you the places you might not have thought of, before you look at a single listing.

**[Try the demo](https://psardana.github.io/wohnradius/)** with 15 example workplaces in Berlin, Hamburg, Munich and Stuttgart.

![Map of Hamburg with ranked places and the trip from one of them](docs/screenshot.jpg)

- **Door-to-door times for every place**, not circles on a map: walking, waiting, changes, park and ride, and driving at rush hour. Every trip is drawn to scale, so you see at a glance whether 35 minutes are one train or three changes.
- **Your budget.** Set the rent you can pay for the flat you need, or the price of a house, and see what fits, what is a stretch, and the taxes and fees on top.
- **A neighbourhood check** for each place: supermarket, schools, childcare, cafés, forest, lakes, distance to motorway and railway.
- **Your priorities decide the order.** Six sliders, and the ranking follows at once.
- **Runs on your own computer.** Your workplace and the listings you save stay there. No account, no keys, no running costs.

## Quick start

It runs on Macs with Apple silicon and on Linux. On Windows, use it inside [WSL](https://learn.microsoft.com/windows/wsl/install), Windows' built-in Linux; this has not been tested yet, and opening the map on a phone may need extra network settings there. For Macs with an Intel processor there is no ready-made timetable router; you would have to build [MOTIS](https://github.com/motis-project/motis) yourself.

You need Python 3.12 or newer, about 10 GB of free disk space, and two small tools: [osmium-tool](https://osmcode.org/osmium-tool/) and [pmtiles](https://github.com/protomaps/go-pmtiles/releases) (macOS: `brew install osmium-tool pmtiles`; Debian and Ubuntu: `sudo apt install osmium-tool`, and pmtiles from its download page).

```bash
git clone https://github.com/psardana/wohnradius.git
cd wohnradius
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/wohnradius
```

The last command opens the page in your browser and asks where you work. This repository holds no data: your computer downloads the map and timetables for your area, a few hundred megabytes to about 1.5 GB, and prepares them. Most of the first set-up is downloading, and the free map server is sometimes slow, so allow about an hour. It can be interrupted and continues where it stopped. A second workplace in the same area takes a minute or two.

To look at the map on your phone, choose "Open on my phone" under Workplaces and scan the code. The phone has to be in the same Wi-Fi and the computer has to stay on. Only browsers that scanned the code get in, but the connection is not encrypted, so use it at home and not in a public Wi-Fi.

The free timetable covers about a month. To fetch a new one, use "Update timetable and prices" under Workplaces.

It is developed on macOS. The parts it uses also exist for Linux, where it should work but has not been tried yet. On Windows, use WSL.

## What it cannot tell you

- **What one flat costs.** Prices are averages per town or district. There is no open data on asking prices in Germany, so your copy can read a few public price pages for your own use, if you leave that switched on ([which ones, and how](DATA.md#asking-prices)). Without them you see what existing tenants paid in the 2022 census: good for comparing places, too low for planning a budget.
- **Delays.** Times come from the published timetable, with a few spare minutes at every change. Long-distance trains such as ICE and IC are left out.
- **Traffic.** Rush hour is the empty-road time multiplied by a factor you can set.

You can add prices you have found yourself: copy [prices.example.csv](prices.example.csv) to `data/<area>/prices.csv`, fill it in, and run `wohnradius prepare <area>`. Your figures come before all others and stay on your computer.

## How it works

| Step | Tool | Data |
| --- | --- | --- |
| Public transport | [MOTIS](https://github.com/motis-project/motis), running locally | Germany timetable from [gtfs.de](https://gtfs.de) / DELFI |
| Driving | [Valhalla](https://github.com/valhalla/valhalla), running locally | [OpenStreetMap](https://www.openstreetmap.org) |
| Shops, schools, nature, noise | this project | OpenStreetMap |
| Rents and house prices | this project | [Zensus 2022](https://www.zensus2022.de), land values of Berlin and Brandenburg, public price pages |
| Map | [MapLibre](https://maplibre.org), [Protomaps](https://protomaps.com) | OpenStreetMap |

The method, with every assumption, is in [docs/method.md](docs/method.md). Everything the page does can also be done from the terminal: see `wohnradius --help`.

`wohnradius demo` writes a static site with public example workplaces and open data only, which any web host can serve. See [docs/demo.md](docs/demo.md).

## Licences

The code is under the [MIT licence](LICENSE). The data is not: each source has its own terms and needs its credit, also in anything you publish from it. See [DATA.md](DATA.md).

Contributions are welcome: [CONTRIBUTING.md](CONTRIBUTING.md).
