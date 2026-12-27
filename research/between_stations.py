"""Test the whole method of the map on roads that have no weather station of their own.

fit_rule.py tests the rule with the weather measured at the road itself. The map has to estimate
that weather from stations farther away. So here the weather of one Finnish place is hidden and
estimated from the other places, in the same way as sql/03_rule.sql does it. The answer is then
compared with what the hidden place measured: was its road frozen, and did rain or snow fall there?

    python research/between_stations.py    takes half a minute, downloads the data if fit_rule.py has not

Writes research/between_stations.json. Data: CC BY 4.0, https://fmi.b2share.csc.fi/records/nha1n-paf80
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

from fit_rule import HERE, LIKELY, POSSIBLE, WINTERS, fetch, fit, hourly, places, predict

LIMIT = 30                                        # kilometres: beyond this the map says "no data"
GROUPS = {"near": (0, 10), "far": (10, LIMIT)}    # how far away the nearest other place is


def distances(path, place_of):
    """Kilometres between every two places."""
    spot = {}
    with open(path, encoding="utf-8", errors="replace") as file:
        for row in csv.DictReader(file):
            place = place_of[int(row["stationID"].split("_")[0])]
            spot.setdefault(place, (float(row["longitude"]), float(row["latitude"])))
    lon, lat = np.radians(np.array([spot[place] for place in sorted(spot)])).T
    half = (np.sin((lat - lat[:, None]) / 2) ** 2
            + np.cos(lat) * np.cos(lat[:, None]) * np.sin((lon - lon[:, None]) / 2) ** 2)
    return 2 * 6371 * np.arcsin(np.sqrt(half))


def last_hours(values, first, last):
    """Sum and number of known values from `first` to `last` hours before every hour."""
    known = ~np.isnan(values)
    total, count = (np.concatenate([[0], np.cumsum(x)]) for x in (np.where(known, values, 0), known))
    hour = np.arange(len(values))
    start, end = np.maximum(hour - first, 0), np.maximum(hour - last + 1, 0)
    return total[end] - total[start], count[end] - count[start]


def fell(rain, hours, enough):
    """Did rain or snow fall in the last hours? 1, 0, or unknown if not enough of the hours are known."""
    total, known = last_hours(rain, hours - 1, 0)
    return np.where(total > 0, 1, np.where(known >= enough, 0, np.nan))


def winter_table(stations, place_of, order):
    """Air, mean air of the 72 hours before, rain or snow in the last 3 and in the last 24 hours, and road.

    One row per place and one column per hour.
    """
    begin = min(min(hours) for hours in stations.values() if hours)
    length = max(max(hours) for hours in stations.values() if hours) - begin + 1
    table = np.full((5, len(order), length), np.nan)
    best = np.zeros(len(order))
    for station, hours in stations.items():
        air, road, rain = np.full((3, length), np.nan)
        for hour, (total, readings, minutes, air_now, road_now) in hours.items():
            if minutes <= 15:
                air[hour - begin] = np.nan if air_now is None else air_now
                road[hour - begin] = np.nan if road_now is None else road_now
            if readings >= 4:
                rain[hour - begin] = round(total / readings, 1)
        place, complete = order.index(place_of[station]), (~np.isnan(air + road + rain)).sum()
        if complete <= best[place]:    # some places have several stations: use the most complete one
            continue
        best[place] = complete
        warmth, known = last_hours(air, 72, 1)
        table[:, place] = (air, np.where(known >= 54, warmth / np.maximum(known, 1), np.nan),
                           fell(rain, 3, 3), fell(rain, 24, 18), road)
    return table


def nearest(values, distance, how_many, power):
    """Weighted mean of the nearest places that have a value, and how far the nearest one is."""
    known = ~np.isnan(values)
    use = known & (np.cumsum(known, axis=0) <= how_many)    # the rows are sorted by distance
    weight = use / distance[:, None] ** power
    mean = (weight * np.nan_to_num(values)).sum(0) / np.maximum(weight.sum(0), 1e-12)
    return mean, np.where(known, distance[:, None], np.inf).min(0)


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "downloads" / "finland"
    place_of = places(fetch(folder, "coordinates.txt"))
    order, distance = sorted(set(place_of.values())), distances(folder / "coordinates.txt", place_of)
    tables = [winter_table(hourly(fetch(folder, name)), place_of, order) for name in WINTERS.values()]
    measured = [p for p in range(len(order)) if any((~np.isnan(table[:, p])).any() for table in tables)]
    tables, distance = [table[:, measured] for table in tables], distance[np.ix_(measured, measured)]

    results = {}
    for group, (closest, farthest) in GROUPS.items():
        # The other places from near to far, leaving out the ones that are too close for this group.
        neighbours = {p: [q for q in np.argsort(distance[p]) if q != p and distance[p, q] >= closest]
                      for p in range(len(measured))}
        first_km = {p: float(distance[p, others[0]]) for p, others in neighbours.items()
                    if distance[p, others[0]] <= farthest}

        # Fit the formula again without the tested places, so that they are new to it.
        rest = [np.delete(table, list(first_km), axis=1).reshape(5, -1) for table in tables]
        air, mean72, wet, _, road = np.concatenate(rest, axis=1)
        use = (wet == 1) & ~np.isnan(air + mean72 + road)
        formula = fit(air[use], mean72[use], road[use] <= 0)

        rows = []
        for table in tables:
            thermometer = np.where(np.isnan(table[0] + table[1]), np.nan, table[:2])    # needs both values
            for place in first_km:
                others = neighbours[place]
                km = distance[place, others]
                air, thermometer_km = nearest(thermometer[0, others], km, 5, 2)
                mean72, _ = nearest(thermometer[1, others], km, 5, 2)
                vote, gauge_km = nearest(table[2, others], km, 3, 1)
                vote_day, _ = nearest(table[3, others], km, 3, 1)
                own_air, _, own_wet, own_wet_day, own_road = table[:, place]
                use = (np.maximum(thermometer_km, gauge_km) <= LIMIT) & ~np.isnan(own_air + own_wet + own_road)
                rows.append(np.array([predict(formula, air, mean72), abs(air - own_air), vote >= 0.5, vote_day >= 0.5,
                                      own_road <= 0, own_wet == 1, own_wet_day == 1])[:, use])
        chance, error, *answers = np.concatenate(rows, axis=1)
        wet, wet_day, frozen, own_wet, own_wet_day = (answer > 0 for answer in answers)

        classes = {"likely": wet & (chance >= LIKELY),
                   "possible": wet & (chance >= POSSIBLE) & (chance < LIKELY),
                   "old ice": ~wet & wet_day & (chance >= 0.5),
                   "cold and dry": ~wet & ~wet_day & (chance >= 0.5)}
        classes["no sign"] = ~np.any(list(classes.values()), axis=0)
        icing = own_wet & frozen
        share = lambda inside, what: round(float(what[inside].mean()), 4)
        results[group] = {
            "places": len(first_km), "hours": len(chance),
            "nearest_km": [round(min(first_km.values()), 1), round(max(first_km.values()), 1)],
            "typical_temperature_error": round(float(error.mean()), 2),
            "classes": {name: {"hours": int(inside.sum()), "road_frozen": share(inside, frozen),
                               "rain_or_snow_there": share(inside, own_wet), "both": share(inside, icing),
                               "rain_or_snow_in_24_hours_there": share(inside, own_wet_day),
                               "share_of_icing_hours": share(icing, inside)}
                        for name, inside in classes.items()}}
    text = json.dumps(results, indent=2)
    (HERE / "between_stations.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
