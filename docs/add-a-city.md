# Adding a city

A city is one file: `cities/<id>.json`. Copy `cities/munich.json` and change these fields.

| Field | Meaning |
| --- | --- |
| `name` | name on the page |
| `centre` | latitude, longitude |
| `admin` | name and `admin_level` of the city's boundary in OpenStreetMap: 6 for most large cities, 4 for Berlin and Hamburg |
| `state` | federal state, in German |
| `holiday_region` | `DE-` and the state's code, for example `DE-HE` |
| `airport` | latitude, longitude of the airport whose noise matters |
| `osm_sources` | [Geofabrik](https://download.geofabrik.de/europe/germany.html) extracts that cover the region, such as `hessen` or `bayern/oberbayern` |
| `data_bbox` | west, south, east, north of the data to keep: about 65 km or more around the centre |
| `map_bounds` | west, south, east, north of the visible map |
| `radius_km` | how far from the centre places are compared |
| `land_values` | `null`, unless `prices.py` has a source for the state |
| `examples` | three to five public places for the demo: stations, campuses, business districts |

Then:

```bash
wohnradius prepare <id>
wohnradius examples <id>
wohnradius serve
```

Before you open a pull request, please compare five trips with the local transport app, including one with a tram and one from a village, and note the results in the pull request. Feeds differ from region to region, and this is where mistakes show.
