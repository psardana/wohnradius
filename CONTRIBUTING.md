# Contributing

Useful contributions, roughly in order:

1. **A new city.** See [docs/add-a-city.md](docs/add-a-city.md).
2. **Open land values for another state.** Several states publish them. A new source is one function in `wohnradius/prices.py`.
3. **A wrong time or a wrong place.** Open an issue with the city, the place, the workplace area, and what your transport app says for the same trip.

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
| `wohnradius/prepare.py` | one-time set-up of a city |
| `wohnradius/osm.py`, `gtfs.py`, `prices.py` | read the open data |
| `wohnradius/places.py` | neighbourhood figures and marks per place |
| `wohnradius/routing.py`, `commute.py` | trips to a workplace |
| `wohnradius/site.py`, `server.py`, `cli.py` | page files, local server, commands |
| `web/rank.mjs` | filters and ranking, without any page code |
| `web/app.mjs` | the page |

## Two rules

- **Open data only.** Nothing taken from listing portals or commercial map services, not even by hand into a file here.
- **Nothing personal.** `data/`, `web/data/` and `site/` are ignored by git because they hold people's workplaces. Please do not put your own address in an issue.
