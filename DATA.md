# Data sources and their licences

This repository contains no data, only the code that downloads it. The files in `data/` and `web/data/` that you build on your computer, and a demo site made from them, carry these terms.

| Source | Used for | Licence | Credit |
| --- | --- | --- | --- |
| [OpenStreetMap](https://www.openstreetmap.org/copyright), extracts by [Geofabrik](https://download.geofabrik.de) | places, boundaries, shops, schools, nature, roads, rail lines | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) | © OpenStreetMap contributors |
| [gtfs.de](https://gtfs.de/en/feeds/) free Germany feed, provided by [DELFI e.V.](https://www.delfi.de) | timetables | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | DELFI e.V., gtfs.de; cut to one region |
| [Zensus 2022](https://www.zensus2022.de/DE/Ergebnisse-des-Zensus/gitterzellen.html) grid data | net cold rent per m² | [dl-de/by-2-0](https://www.govdata.de/dl-de/by-2-0) | Ergebnisse des Zensus 2022, Statistische Ämter des Bundes und der Länder; averaged around each place |
| [Geoportal Berlin](https://gdi.berlin.de) Bodenrichtwerte | land values in Berlin | [dl-de/zero-2-0](https://www.govdata.de/dl-de/zero-2-0) | none required |
| [BORIS Brandenburg](https://geobasis-bb.de) Bodenrichtwerte | land values in Brandenburg | [dl-de/by-2-0](https://www.govdata.de/dl-de/by-2-0) | © GeoBasis-DE/LGB; middle value around each place |
| [Protomaps](https://protomaps.com) daily build | base map | ODbL 1.0 | Protomaps, © OpenStreetMap contributors |
| [OpenHolidays API](https://www.openholidaysapi.org) | school holidays, to pick a normal travel day | see their site | |

The place files mix OpenStreetMap data with the other sources. If you publish them, do so under the ODbL and keep every credit above. The page shows these credits under "About"; leave them there.

Included in this repository: MapLibre GL JS (BSD-3-Clause), PMTiles (BSD-3-Clause), Noto Sans (SIL Open Font License 1.1), the Protomaps map style (BSD-3-Clause) and map icons (MIT). See [web/vendor/LICENSES.md](web/vendor/LICENSES.md).

## Deliberately not used

Prices from listing portals, travel times from commercial map services, and answers scraped from transport-company websites. Their terms do not allow building a public project on them.
