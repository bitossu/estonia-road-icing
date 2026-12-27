# Can weather stations tell that a road is frozen?

Mostly yes, when rain or snow has just fallen. The air temperature now, plus the mean of the last three days, gave the right answer in 93 of 100 warnings on Finnish roads. Estonian police records agree: ice or snow was on the road at 89% of the winter crashes in hours that the rule calls "likely", and at 14% of those in hours with no sign of icing.

Two things are weak:

- **Rain and snow between the stations.** With weather from stations 26 to 28 km away, the road was still frozen in 91% of the "likely" hours, but rain or snow had fallen there in only 74%.
- **Frost and older ice.** If nothing fell for a day, the map cannot tell an icy road from a clean one. Of the winter crashes on ice or snow, 16% happened in hours that it calls "cold and dry".

## Why it was needed

Ice needs water and a road at or below 0 °C. Estonian weather stations measure the air and the rain, but not the road. The first version of this project, a university assignment about Tartu County, warned when something had fallen in the last three hours and the air was between −2 and +2 °C. Nobody had checked how often the road was frozen in those hours.

Finnish road stations measure the road surface as well, and three winters of their data are open. So the rule could be tested there.

## Test 1: the rule, with weather measured at the road

- **Data:** 33 stations at 22 places, October to March, 2018 to 2021. The five-minute readings were turned into hourly values like the Estonian ones.
- **Question for each hour with rain or snow in the last three hours:** was the road at or below 0 °C?
- **Fair test:** every hour was predicted by a rule that had seen neither that winter nor that place.

Results for 115,947 hours with rain or snow:

| Rule | Road was frozen when it warned | Frozen hours that it caught |
|---|---|---|
| First rule: air between −2 and +2 °C | 58% | 50% |
| Air at or below 0 °C | 96% | 78% |
| Air at or below the best limit, +0.5 °C | 92% | 91% |
| This map: air now and the mean of three days | 93% | 93% |

The first rule failed at both ends. Between +1 and +2 °C the road was frozen in only 15% of the hours, and below −2 °C it was frozen almost always but the rule stayed silent.

| Air temperature | Road frozen |
|---|---|
| −3 to −2 °C | 98% |
| −2 to −1 °C | 97% |
| −1 to 0 °C | 88% |
| 0 to +1 °C | 56% |
| +1 to +2 °C | 15% |
| +2 to +3 °C | 4% |

Most of the gain is therefore simple: drop the lower limit and warn up to about +0.5 °C. The three-day mean matters after a cold spell, because a road warms slowly. In 4,142 hours the air was between 0 and +2 °C after three days that averaged below −3 °C, and the road was still frozen in 76% of them. The plain limit caught 51% of these frozen hours, the formula 94%.

The formula is a logistic regression:

    chance = 1 / (1 + exp(-(0.8484 - 1.5246 * air now - 0.3258 * mean air of the last 72 hours)))

The map uses the chance like this:

| Map class | Chance | Road really frozen in the test |
|---|---|---|
| Icing conditions likely | 0.7 or more | 96% |
| Icing conditions possible | 0.3 to 0.7 | 52% |
| No sign, although something fell | under 0.3 | 3% |

On the 292,936 hours without rain or snow, the same formula was right in 93% of the hours when it called the road frozen. That is why the map can show "cold and dry".

## Test 2: the whole map, away from a weather station

The map has to estimate the weather of most roads from stations farther away. About half of Estonia's main road kilometres are more than 11 km from a thermometer and 14 km from a rain gauge. So the second test hid the weather of a Finnish place, estimated it from the other places in the same way as the map, and compared the answer with the hidden place.

Four places have another one 26 to 28 km away. Nine tenths of Estonia's main roads are closer than that to a rain gauge, so this is a hard version of the task. The formula was fitted again without these places.

| The method said | Hours | Road was frozen | Rain or snow fell | Both |
|---|---|---|---|---|
| Icing conditions likely | 3,788 | 91% | 74% | 68% |
| Icing conditions possible | 1,507 | 35% | 77% | 27% |
| Old ice or snow possible | 8,083 | 86% | 12% | 9% |
| Cold and dry | 9,713 | 90% | 6% | 5% |
| No sign of icing | 27,034 | 5% | 32% | 1% |

- With other places only 4 to 6 km away, the first row becomes 90%, 81% and 74%. So distance hardly matters for the road temperature, but it does for rain and snow.
- When rain or snow did fall on a frozen road, the method said "likely" in 59% of the hours, "possible" in 9%, "old ice" in 17%, "cold and dry" in 11% and "no sign" in 3%.
- "Rain or snow fell" means in the last three hours. In the "old ice" hours it had really fallen at the hidden place within 24 hours in 79% of the cases, and in the "cold and dry" hours in 28%.
- Better rain and snow data would therefore help the map most.

## Test 3: 14 winters of Estonian police records

After a crash with injured people the police write down the state of the road. For every such crash with a known time on a state road in November to March, from 2012 to 2026, the rule worked out the condition at that place in the last full hour before the crash. The weather came from the official archive. Of 2,618 crashes, 2,194 had weather stations within 30 km and a known state of the road.

| The rule said | Crashes | Ice or snow on the road | How often crashes happened |
|---|---|---|---|
| Icing conditions likely | 322 | 89% | 2.2 times as often (1.7 to 2.7) |
| Icing conditions possible | 117 | 66% | 1.9 times (1.4 to 2.4) |
| Old ice or snow possible | 356 | 69% | 1.1 times (0.9 to 1.3) |
| Cold and dry | 364 | 38% | 0.8 times (0.7 to 0.9) |
| No sign of icing | 1,035 | 14% | 1 |

The last column compares every crash hour with the same place, weekday and hour in the other weeks of that month, so traffic and season are about the same. "No sign" is the yardstick, and the brackets show the 95% range.

- "Likely", "possible" and "old ice" together covered 68% of the crashes on ice or snow, and 77% of the crashes in such hours were on ice or snow. The first rule covered 25%, and 69% of its warnings were right.
- "Ice or snow" includes slush.
- The records cannot show what the three-day mean adds. The plain limit of +0.5 °C did as well as the formula here, and only 32 crashes with rain or snow happened at 0 to +2 °C after a cold spell.
- Crashes happen more often where the road is slippery. The shares of ice and snow are therefore higher than on all roads in the same hours. The table shows that the classes are in the right order, not how many "likely" roads are icy.
- The archive has about 25 stations and no reports of freezing rain. The map now uses 92 stations, so it has more to go on.

**How the records changed the map.** At first the map looked back only three hours, a limit that came from the university project, and called every other hour below 0 °C "cold and dry". That one class held 43% of the crashes on ice or snow. The share of ice and snow in it fell steadily with time: 78% if something had fallen within the last 6 hours, 60% after 13 to 24 hours, and 22% after four dry days.

So the map now remembers 24 hours. The new class "old ice or snow possible" takes the hours with rain or snow in the last day, and the share of crashes on ice or snow that the map flags rose from 40% to 68%. The 24 hours were chosen on the winters 2012 to 2018. In the winters 2019 to 2025, which played no part in the choice, there was ice or snow at 68% of the "old ice" crashes and at 40% of the "cold and dry" ones, and the flagged share rose from 42% to 71%. Crashes were not clearly more frequent in "old ice" hours, though, so the map shows them as a weaker warning than "likely".

The comparison with the plain limit, the shares by hours since the last rain or snow, and two more checks were made outside the scripts. A second program, written separately, gave the same results. And when the weather of another day was used on purpose, the 2.2 times faded as it should: 1.2 with three days earlier or later, 1.0 and 1.1 with four days.

## Test 4: Estonian weather stations, hidden one at a time

Estonian stations do not measure the road, but they can show how well the weather is estimated between them. Every station was hidden in turn and estimated from the others, for every hour of 1 to 27 December 2026.

- **Temperature:** typically 0.4 °C off. The nearest other thermometer was usually 15 km away.
- **Rain or snow in the last three hours:** right in 88% of the hours at the 30 stations with another gauge within 30 km. When the estimate said that something fell, that was true in 84% of the hours, and it caught 83% of the wet hours.
- **Icing conditions likely:** when the map said this, the hidden station's own measurements agreed in 86% of the hours.

## Test 5: ice reports and official warnings in December 2026

**Freezing rain.** 24 Estonian stations have a sensor that reports the weather in words. In December they sent 27 hourly reports of freezing rain or freezing drizzle. For each report the station was hidden, so the map had to work from its neighbours. In 14 cases another gauge was within 30 km, and in 12 of the 14 the map said "likely". In the other two it said "old ice".

The same reports showed a gap in the rule. In 9 of the 27 cases the station's own gauge had measured nothing for three hours, probably because the rain was too light, so the map first called the place "cold and dry". A report of freezing rain now counts as rain. The data of Tests 1 to 3 has no such reports, so their results stay the same.

**Official ice warnings.** The Weather Service warns of ice by county and hour, and a news site quotes the warnings in its daily weather news. The map does not use them, so the two can be compared. From 1 to 27 December there were six ice warnings, four of them [for the night of 15 December](https://www.pistik.net/uudis/8627/tana-15-detsembril-2026-on-eestis-pilves-uksikute-selgimistega-ilm-sajab-lund). Together they covered 4% of all hours in all counties.

| Main roads, 1 to 27 December | With an ice warning | All other hours |
|---|---|---|
| Icing conditions likely | 40% | 9% |
| Icing conditions possible | 7% | 2% |
| Old ice or snow possible | 31% | 13% |
| These three together | 78% | 24% |
| No sign of icing | 14% | 67% |

- During four of the six warnings the map flagged 68 to 89% of the main roads. The islands were harder. In the night of 15 December it flagged 41% there. On 10 December it missed the warning: "no sign" on 91% of the main roads, because the air was between 0 and +3 °C.
- The map flags far more than the Weather Service warns of. Of all "likely" road hours, 72% had no ice or snow warning, most of them during the snowfall of 11 to 14 December. A warning is meant for dangerous weather, but the map marks every hour with new snow on a frozen road.

**Notices about slippery roads.** A news search found five notices by the Transport Administration and two newspaper reports from these weeks:

| Notice | Did the map show it? |
|---|---|
| [30 November, 18:10](https://virumaateataja.postimees.ee/8592878/kesk-ja-ida-eesti-teedel-on-jaiteoht): risk of ice in central and eastern Estonia, also at night | Partly. At 2:00 icing conditions were likely or possible on 22% of the main roads there, and 66% were "cold and dry" |
| [3 December, 23:16](https://www.postimees.ee/8595275/transpordiamet-teedel-on-libeduseoht): the road cools below 0 °C overnight, and wet roads freeze in places | Yes. "Old ice" on 44% of all main roads at 7:00 |
| [6 December, 8:38](https://virumaateataja.postimees.ee/8596300/transpordiamet-hoiatab-teed-on-libedad): frost makes roads slippery, and in the east the road is close to 0 °C | No. "No sign of icing" on 83% of the main roads in the five eastern counties |
| [9 December, 7:44](https://lounapostimees.postimees.ee/8598119/lahipaevil-on-oodata-keerulisi-teeolusid): slippery in places. Roads are damp and salted in the west and north, elsewhere wet and salted or snowy | Yes. Likely, possible or old ice on 21% of the main roads in the west and north, and on 81% elsewhere |
| [10 December, 9:23](https://jarvateataja.postimees.ee/8598924/transpordiamet-hoiatab-keskpaevane-lumi-ja-tuisk-muudavad-teeolud-keeruliseks): rain and sleet make cold roads slippery, first on the islands and by late evening at the eastern edge | Yes. Likely or possible on 56% of the main roads on the islands at 15:00, and on 64% at the eastern edge at 23:00 |
| [11 December, 18:09](https://tartu.postimees.ee/8600061/pildid-ettevaatust-tihe-lumesadu-muutis-maanteed-ja-tanavad-libedaks): after heavy snowfall the Tallinn–Tartu road is slippery | Yes. Likely on all of that road in Tartu County at 18:00 |
| [12 December](https://lounaeestlane.ee/ettevaatust-tallinn-tartu-tee-on-lumine/): the Tallinn–Tartu road is snowy and very slippery | Yes. "Old ice" on all of it at noon |

The second notice shows what the 24 hours are for. Nothing new fell near these roads for three hours, so a map that looks back three hours would have missed it. The third is the known weak point, frost. Notices only appear when roads are bad, so this list shows what the map misses, not how often it flags too much.

## The worst night

On 12 December at 22:00 the map showed icing conditions likely on 17,299 km of main road, almost everywhere with a rain gauge near enough. The first rule would have warned on 2,576 km, because most of the country was colder than −2 °C. The only official snow or ice warning at that hour was for Hiiu County, but a [newspaper](https://lounaeestlane.ee/ettevaatust-tallinn-tartu-tee-on-lumine/) wrote that day that the Tallinn–Tartu road was snowy and very slippery.

## What did not help

These came from separate trials that are not part of the scripts.

- **Sun height, wind and humidity** raised the share of right answers by less than half a percentage point.
- **Weather radar.** Hourly rain totals of the [European radar network](https://eumetnet.github.io/openradardata-documentation/) told wet hours from dry ones less well than the neighbouring gauges did: right in 84% of the hours against 89%. Using both added less than one percentage point, and 30 of 624 hours were missing. Radar could still help on the 816 km of road without a gauge within 30 km.
- **All words of the weather sensors.** When every report of rain or snow counted, not only freezing rain, the neighbours' votes agreed with a hidden gauge in 85% of the hours instead of 88%.
- **Frost on a dry road** (no rain or snow, road below 0 °C and below the dew point) could not be predicted from the air. The best attempt was right in 69% of its warnings and found only about one frosty hour in five. That needs sensors in the road.

## Limits

- The formula was learned on Finnish roads, and only for October to March. The police records suggest that it works in Estonia too, but they only cover places and hours with a crash.
- Test 2 has only four places, all near the south coast of Finland.
- The rule looks for frozen roads, not for slush. When rain or snow fell at 0 to +2 °C without a cold spell before, the police still found ice, snow or slush at 62% of 166 crashes.
- A frozen, wet road is not always icy, because salt can keep it wet below 0 °C. On 27 December 2026 at 19:13 UTC, 49 Finnish road stations reported rain or snow and a road at or below 0 °C. Their road sensors said snow at 15, wet at 33 (24 of them salted), dry at one and ice at none. Source: Fintraffic / digitraffic.fi, CC BY 4.0.

## Repeat it

    python research/fit_rule.py
    python research/between_stations.py
    python research/crashes.py
    psql -d icing -f research/hidden_stations.sql
    psql -d icing -f research/official_warnings.sql

The tests of the project check that the Python scripts and the map use the same rule. The two SQL files use the hours in the database. For the numbers above, run `python update.py 2026-12-01 2026-12-27` first.

Data:

- Finnish road weather: measured by Traficom, published by Virve Karsisto and Matti Horttanainen, Finnish Meteorological Institute, 2022, CC BY 4.0, <https://fmi.b2share.csc.fi/records/nha1n-paf80>
- Crashes: collected by the Police and Border Guard Board, published by the Estonian Transport Administration, CC BY 3.0, <https://andmed.eesti.ee/datasets/inimkannatanutega-liiklusonnetuste-andmed>
- Estonian weather: Estonian Environment Agency, <https://www.ilmateenistus.ee>, and for the old winters its archive at `keskkonnaandmed.envir.ee`
