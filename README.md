# Estonia road icing map

An hourly map of icing conditions on 18,100 km of Estonian main roads, made with PostGIS, Python and open data. It updates itself.

**[Open the map](https://bitossu.github.io/estonia-road-icing/)** or [an icy month, December 2026](https://bitossu.github.io/estonia-road-icing/?december-2026)

[![Website](https://github.com/bitossu/estonia-road-icing/actions/workflows/website.yml/badge.svg)](https://github.com/bitossu/estonia-road-icing/actions/workflows/website.yml)

![The website on 16 December 2026 at 10:00. Icing conditions were likely on the magenta roads and possible on the pink ones. Old ice or snow was possible on the brown ones.](docs/map.png)

For every hour the map answers two questions. Did rain or snow just fall on a road that was probably frozen? And could ice or snow from the last day still be there? It grew out of a university project about one county and one hour. The new version covers the whole country, takes in new weather by itself, and uses a rule that was tested on real road sensors and police records.

It is a study project, not a road warning. It was built with the help of Claude, an AI assistant.

## How well it works

Estonian weather stations measure the air, not the road, so the rule was compared with two kinds of road observations.

**Estonian police records.** After a crash with injured people the police write down the state of the road. The rule worked out the condition for 2,194 winter crashes on state roads, from 2012 to 2026:

| The rule said | Crashes | Ice or snow on the road |
|---|---|---|
| Icing conditions likely | 322 | 89% |
| Icing conditions possible | 117 | 66% |
| Old ice or snow possible | 356 | 69% |
| Cold and dry | 364 | 38% |
| No sign of icing | 1,035 | 14% |

Crashes were also about twice as frequent in "likely" hours as in hours with no sign of icing, at the same place, weekday and time of day.

The records also improved the map. When it forgot rain and snow after three hours, it flagged 40% of the crashes on ice or snow. With the class "old ice", which looks back 24 hours, it flags 68%. The 24 hours were chosen on the winters 2012 to 2018 and worked as well in the seven later ones.

**Finnish road stations** measure the road surface as well as the air. Four places were hidden, and their weather was estimated from other places 26 to 28 km away. Nine tenths of Estonia's main roads are closer than that to a rain gauge.

| The method said | Road was frozen | Rain or snow fell | Both |
|---|---|---|---|
| Icing conditions likely | 91% | 74% | 68% |
| Icing conditions possible | 35% | 77% | 27% |
| Old ice or snow possible | 86% | 12% | 9% |
| Cold and dry | 90% | 6% | 5% |
| No sign of icing | 5% | 32% | 1% |

Rain and snow are counted over the last three hours here. In the "old ice" hours they had fallen within 24 hours in 79% of the cases.

The rule replaces the one from the university project, which warned whenever something fell and the air was between −2 and +2 °C. Both were tested on 115,947 Finnish hours with rain or snow, with the weather measured at the road itself:

| | First rule | This map |
|---|---|---|
| Road was frozen when the rule warned | 58% | 93% |
| Frozen hours that the rule caught | 50% | 93% |

Most of that gain is simple: a plain limit, warning whenever the air is at or below +0.5 °C, would reach 92% and 91%. The mean of the last three days helps after a cold spell, when milder rain falls on roads that are still frozen. There the plain limit caught 51% of the frozen hours, and this rule 94%.

Three checks used Estonia's own weather of December 2026:

- Weather stations were hidden one at a time. The temperature was typically 0.4 °C off, and the answer about rain or snow was right in 88% of the hours.
- Weather sensors sent 27 hourly reports of freezing rain. With the reporting station hidden, the map said "likely" in 12 of the 14 cases where another rain gauge was within 30 km.
- Official ice warnings were compared with the map, which does not use them. Where and when a warning was in force, the map flagged 78% of the main roads as likely, possible or old ice, and 24% in all other hours. It missed one of the six warnings.

All tests are explained in [research/FINDINGS.md](research/FINDINGS.md).

## How it works

1. **Collect.** `weather.py` saves the hourly temperature and precipitation of every Estonian weather station, one CSV file per day.
2. **Estimate.** PostGIS divides the country into 1,800 hexagons. Each takes its temperature from the five nearest thermometers, and the three nearest rain gauges vote on whether anything fell in the last 3 and the last 24 hours. Freezing rain reported by a weather sensor counts even if the gauge is dry.
3. **Decide.** One SQL function turns the temperature now and the mean of the last three days into the chance that the road is frozen.
4. **Show.** Roads are cut at the hexagon edges, and every part takes the result of its own hexagon. The website and the API read the same results.
5. **Repeat.** GitHub does all of this again by itself: it starts with an empty database, loads the map, collects the new weather, works out the last 31 days and publishes the website. This should happen every hour from October to April and once a day in summer, but GitHub's timer often starts hours late. A change in the code goes the same way. Nothing goes online unless all tests pass.

December 2026 had a lot of ice, so it stays on the website as an example. It opens by itself when the last 31 days had none.

| File | What it does |
|---|---|
| `load_map.py` | Builds the database: counties, towns, roads, hexagons. Run once |
| `update.py` | Collects the weather, runs the rule and writes the website files. Run every hour or day |
| `.github/workflows/website.yml` | Does all of this again and again on GitHub's computers |
| `.github/workflows/clock.yml` | Can start the updates on time, because GitHub's own timer is often late. It needs one setting, described in the file |
| `api.py` | Serves the website and the API |
| `sql/03_rule.sql` | The rule. This is the only place where it is written |
| `site/` | The website, with the example month. It also works on its own on any web server, without the database |
| `weather/` | The weather of December 2026. `update.py` adds newer days |
| `research/` | Where the rule comes from, and the tests |
| `tests/` | Automatic checks |

## Run it

You need Python 3.12 and PostgreSQL 14 with PostGIS 3.4 and GEOS 3.12, or newer versions. The Windows installer of PostGIS 3.6 includes GEOS.

1. Create an empty database called `icing`, for example in pgAdmin.
2. In PowerShell, in this folder:

```powershell
python -m pip install -r requirements.txt
$env:ICING_DB = "dbname=icing user=postgres password=YOUR_PASSWORD"
python load_map.py                          # about 240 MB to download
python update.py 2026-12-01 2026-12-27      # about two minutes, December's weather is already in this folder
python -m uvicorn api:app
```

3. Open <http://127.0.0.1:8000> for the map and <http://127.0.0.1:8000/docs> for the API.

`python update.py` without dates brings in the last two days. It reads one page every 10 seconds, as the weather site asks, so the first run takes about 20 minutes. Later runs only read the new hours.

Run the checks with `python -m pytest`. In QGIS, connect to the database and open `icing.road_now`, with `part_id` as the feature ID.

## API

| Address | Answer |
|---|---|
| `/api/hours?days=2` | Kilometres of road in each condition, hour by hour |
| `/api/counties?time=2026-12-08T23:00` | The same by county, for one hour |
| `/api/roads/2` | One numbered road, here Tallinn to Tartu |
| `/api/point?lon=26.72&lat=58.38` | The estimate for any place |
| `/api/stations` | What every weather station measured |
| `/api/counties/Tartu/roads.geojson` | The roads of one county as a map layer |

Leave out `time` to get the newest hour. Times are Estonian.

## What it cannot see

- **Salt and ploughs.** The map shows where ice can form, not whether it did. In one snapshot, 49 Finnish road stations had rain or snow on a road at or below 0 °C. Fifteen reported snow, 33 a wet road, and none ice.
- **Frost and older ice.** If nothing fell for a day, the map never says more than "cold and dry". In the police records, 16% of the crashes on ice or snow happened in such hours.
- **Cold spots.** Bridges, shaded bends and hollows freeze first, but a hexagon is about 5 km wide.

Road sensors would show the first two, at the places where they stand. The next step is to add the Estonian road stations of the Tark Tee service.

## Data

- Weather: Estonian Environment Agency (Keskkonnaagentuur), [ilmateenistus.ee](https://www.ilmateenistus.ee), and for the old winters its archive at `keskkonnaandmed.envir.ee`. The agency asks to be named as the source wherever its data are published
- Roads and towns: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL, prepared by [Geofabrik](https://download.geofabrik.de/europe/estonia.html)
- Counties: Maa- ja Ruumiamet, 9 November 2026
- Crashes: Estonian [Transport Administration](https://andmed.eesti.ee/datasets/inimkannatanutega-liiklusonnetuste-andmed), collected by the police, CC BY 3.0
- Finnish road measurements: Traficom, in a [data set by Karsisto and Horttanainen](https://fmi.b2share.csc.fi/records/nha1n-paf80), Finnish Meteorological Institute, 2022, CC BY 4.0

## Licence

The code is free to use under the [MIT licence](LICENSE). The data keep the licences of the sources above. The road files in `site/` are made from OpenStreetMap and stay under the ODbL.
