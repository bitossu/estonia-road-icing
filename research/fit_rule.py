"""Find and test a rule for "is this road at or below 0 C?" with Finnish road sensors.

Ice needs water and a road at or below 0 C. Estonian weather stations measure the air and the
rain, but not the road. Finnish road stations measure all three, and three winters are open data.

    python research/fit_rule.py        downloads about 180 MB the first time, then takes under a minute

Needs numpy. Writes research/rule_results.json. The rule itself is used in sql/03_rule.sql.
Data: CC BY 4.0, https://fmi.b2share.csc.fi/records/nha1n-paf80
"""
import csv
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SOURCE = "https://fmi.b2share.csc.fi/api/records/nha1n-paf80/files/{}/content"
WINTERS = {2018: "rws_data_2018_2019.txt", 2019: "rws_data_2019_2020.txt", 2020: "rws_data_2020_2021.txt"}
LIKELY, POSSIBLE = 0.7, 0.3           # chance limits of the map classes


def fetch(folder, name):
    path = folder / name
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        print("Downloading", name)
        unfinished = path.with_suffix(".part")    # so that an interrupted download is not taken for a whole file
        urllib.request.urlretrieve(SOURCE.format(name), unfinished)
        unfinished.replace(path)
    return path


def places(path):
    """Some station numbers are two lanes of one road. Give both the same place number."""
    found, place_of = {}, {}
    with open(path, encoding="utf-8", errors="replace") as file:
        for row in csv.DictReader(file):
            spot = round(float(row["longitude"]), 2), round(float(row["latitude"]), 2)
            place_of.setdefault(int(row["stationID"].split("_")[0]), found.setdefault(spot, len(found)))
    return place_of


def number(text):
    try:
        value = float(text)
    except ValueError:
        return None
    return value if -60 < value <= 100 else None


def hourly(path):
    """Turn 5-minute readings into one row per station and UTC hour, like the Estonian data."""
    stations, current = {}, None
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if line.startswith(("*", "-----")):
                continue
            parts = line.split()
            if len(parts) == 1:                       # a line with only the station number
                current = stations.setdefault(int(parts[0]), {})
                continue
            if len(parts) < 7 or current is None:
                continue
            stamp = parts[0]
            day = date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8])).toordinal()
            minute = day * 1440 + int(stamp[9:11]) * 60 + int(stamp[11:13])
            hour = -(-minute // 60)                   # 20:05 to 21:00 belongs to hour 21, as in Estonia
            row = current.setdefault(hour, [0.0, 0, 99, None, None])
            rain = number(parts[4])
            if rain is not None and rain >= 0:
                row[0] += rain
                row[1] += 1
            if hour * 60 - minute < row[2]:           # keep the reading closest to the full hour
                row[2:5] = hour * 60 - minute, number(parts[1]), number(parts[2])
    return stations


def load(folder):
    """Columns: winter, place, air, road, rain of 3 hours, mean air of the 72 hours before."""
    place_of, rows = places(fetch(folder, "coordinates.txt")), []
    for winter, name in WINTERS.items():
        for station, hours in hourly(fetch(folder, name)).items():
            for hour, row in hours.items():
                window = [hours.get(hour - i) for i in range(3)]
                if row[2] > 15 or row[3] is None or row[4] is None or any(w is None or w[1] < 4 for w in window):
                    continue
                before = [hours[h][3] for h in range(hour - 72, hour) if h in hours and hours[h][3] is not None]
                if len(before) >= 54:                 # at least three quarters of the 72 hours
                    rain = sum(round(w[0] / w[1], 1) for w in window)
                    rows.append((winter, place_of[station], row[3], row[4], rain, sum(before) / len(before)))
    return np.array(rows).T


def fit(air, mean72, frozen):
    """Logistic regression: chance = 1 / (1 + exp(-(a + b * air + c * mean72)))."""
    x = np.column_stack([np.ones(len(air)), air, mean72])
    weights = np.zeros(3)
    for _ in range(30):
        chance = 1 / (1 + np.exp(-np.clip(x @ weights, -30, 30)))
        step = np.linalg.solve((x.T * (chance * (1 - chance))) @ x, x.T @ (frozen - chance))
        weights += step
        if abs(step).max() < 1e-9:
            break
    return weights


def predict(weights, air, mean72):
    return 1 / (1 + np.exp(-(weights[0] + weights[1] * air + weights[2] * mean72)))


def best_limit(air, frozen):
    """The air temperature for which the plain rule "frozen at or below this" is right most often."""
    return max(np.arange(-20, 30) / 10, key=lambda limit: ((air <= limit) == frozen).mean())


def score(flagged, frozen):
    return {"hours": len(frozen), "flagged": int(flagged.sum()),
            "right_when_flagged": round(float(frozen[flagged].mean()), 3),
            "freezing_hours_caught": round(float(flagged[frozen].mean()), 3)}


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "downloads" / "finland"
    winter, place, air, road, rain, mean72 = load(folder)
    wet, frozen = rain > 0, road <= 0

    # Every hour is predicted by a rule that saw neither that winter nor that place.
    # The plain rule is there to show how much the formula adds to it.
    chance, plain, group = np.zeros(len(air)), np.zeros(len(air), bool), place % 5
    for w in WINTERS:
        for g in range(5):
            train, test = wet & (winter != w) & (group != g), (winter == w) & (group == g)
            chance[test] = predict(fit(air[train], mean72[train], frozen[train]), air[test], mean72[test])
            plain[test] = air[test] <= best_limit(air[train], frozen[train])

    near_zero = wet & (abs(air) <= 2)                 # the only hours the old rule could flag
    after_cold = wet & (air > 0) & (air <= 2) & (mean72 < -3)    # milder rain after three cold days
    final = fit(air[wet], mean72[wet], frozen[wet])
    classes = {"likely": wet & (chance >= LIKELY),
               "possible": wet & (chance >= POSSIBLE) & (chance < LIKELY),
               "too warm": wet & (chance < POSSIBLE)}
    results = {
        "source": "https://fmi.b2share.csc.fi/records/nha1n-paf80",
        "places": len(set(place)), "wet_hours": int(wet.sum()), "dry_hours": int((~wet).sum()),
        "formula": {"constant": round(float(final[0]), 4), "air": round(float(final[1]), 4),
                    "mean_72h": round(float(final[2]), 4)},
        "limits": {"likely": LIKELY, "possible": POSSIBLE},
        "old_rule": score(near_zero[wet], frozen[wet]),
        "new_rule": score(chance[wet] >= 0.5, frozen[wet]),
        "new_rule_near_zero": score(chance[near_zero] >= 0.5, frozen[near_zero]),
        "new_rule_dry_hours": score(chance[~wet] >= 0.5, frozen[~wet]),
        "air_at_or_below_0": score(air[wet] <= 0, frozen[wet]),
        "best_limit": float(best_limit(air[wet], frozen[wet])),
        "air_at_or_below_best_limit": score(plain[wet], frozen[wet]),
        "after_cold_spell": {"road_freezing": round(float(frozen[after_cold].mean()), 3),
                             "new_rule": score(chance[after_cold] >= 0.5, frozen[after_cold]),
                             "air_at_or_below_best_limit": score(plain[after_cold], frozen[after_cold])},
        "classes": {name: {"hours": int(inside.sum()), "road_freezing": round(float(frozen[inside].mean()), 3)}
                    for name, inside in classes.items()},
        "air_bands": [],
    }
    for low in range(-6, 5):
        inside = wet & (air > low) & (air <= low + 1)
        results["air_bands"].append({"from": low, "to": low + 1, "hours": int(inside.sum()),
                                     "road_freezing": round(float(frozen[inside].mean()), 3)})
    text = json.dumps(results, indent=2)
    (HERE / "rule_results.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
