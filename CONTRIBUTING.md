# Contributing

Useful contributions, roughly in order:

1. **A wrong time or a wrong place.** Open an issue with the city, the place, the workplace area, and what your transport app says for the same trip.
2. **Open land values for another state.** Several states publish them. A new source is one function in `wohnradius/prices.py`.
3. **A ready-made city** for the demo. See [docs/add-a-city.md](docs/add-a-city.md).

## Working on the code

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
node --test tests/rank.test.mjs
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

The page has no build step: edit the files in `web/` and reload.

| File | Does |
| --- | --- |
| `wohnradius/areas.py` | address search, and the area around a workplace |
| `wohnradius/prepare.py` | downloads and one-time set-up of an area |
| `wohnradius/osm.py`, `gtfs.py`, `prices.py` | read the open data |
| `wohnradius/phone.py` | lets phones in the same network open the map, with a code |
| `wohnradius/asking.py` | reads public price pages, for private use |
| `wohnradius/places.py` | neighbourhood figures and marks per place |
| `wohnradius/routing.py`, `commute.py` | trips to a workplace |
| `wohnradius/site.py`, `server.py`, `cli.py` | page files, local server, commands |
| `web/rank.mjs` | filters and ranking, without any page code |
| `web/app.mjs` | the map and its panel |
| `web/setup.mjs` | the screens that add a workplace |

## Two rules

- **No data in this repository**, and open data only in the demo. Nothing taken from listing portals, price pages or commercial map services, not even by hand into a file here.
- **Nothing personal.** `data/`, `web/data/` and `site/` are ignored by git because they hold people's workplaces. Please do not put your own address in an issue.
