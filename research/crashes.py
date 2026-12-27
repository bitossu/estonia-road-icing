"""Test the rule on Estonian roads with 14 winters of police records.

After every crash with injured people the police write down the state of the road. Here the rule works
out the condition for the place and hour of each winter crash on a state road, and answers two questions:

1. When the rule says "likely", did the police find ice or snow on the road?
2. Do crashes happen more often in such hours? Every crash hour is compared with the same place, weekday
   and hour in the other weeks of the same month, so that traffic and season are about the same.

The old weather comes from the official archive. It has about 25 stations and the map uses 92, so this
is a harder test than the map of today. Reports of freezing rain are not in the archive.

This test showed that the map needs the class "old ice". Its 24 hours were chosen on the winters 2012 to 2018,
so the later winters are also shown on their own.

    python research/crashes.py    downloads about 80 MB the first time (three minutes), then takes ten seconds

Writes research/crashes.json. Data: crashes with injured people, Estonian Transport Administration,
CC BY 3.0, https://andmed.eesti.ee/datasets/inimkannatanutega-liiklusonnetuste-andmed
Weather: Estonian Environment Agency, https://keskkonnaandmed.envir.ee
"""
import csv
import json
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from between_stations import LIMIT, fell, last_hours, nearest
from fit_rule import HERE, LIKELY, POSSIBLE, predict

CRASHES = "https://pilv.transpordiamet.ee/s/Iiee4OAYFq4lT1v/download?path=%2F&files=lo_2011_2026.csv"
WEATHER = ("https://keskkonnaandmed.envir.ee/f_kliima_tund?aasta=eq.{}&kuu=eq.{}&element_kood=eq.{}"
           "&vaartus=not.is.null&select=jaam_nimi,aasta,kuu,paev,tund,vaartus&order=paev,tund,jaam_nimi")
WINTERS = range(2012, 2026)                       # November 2012 to March 2026
HOURS = 158 * 24                                  # from 28 October to the end of March
TALLINN, HOUR = ZoneInfo("Europe/Tallinn"), timedelta(hours=1)
CLASSES = ("likely", "possible", "old ice", "cold and dry", "no sign")
STATE_ROADS = ("Põhimaantee", "Tugimaantee", "Kõrvalmaantee", "Ühendustee", "Muu riigitee")
ICE_OR_SNOW = (                                   # the words of the police form that mean ice or snow
    "Töödeldud pinnaga jäätunud kate", "Töötlemata pinnaga jäätunud märg kate, jäide",
    "Töötlemata pinnaga jäätunud kuiv kate", "Kohev lahtine lumi", "Töödeldud pinnaga kinnisõidetud lumi",
    "Töötlemata pinnaga kinnisõidetud lumi", "Sõidujäljed puhtad, sõidujälgede vahe lumine",
    "Lumelörts, soolalumine segu", "Lumi, jää - tavalised libeduse põhjustajad")
SURFACES = {**dict.fromkeys(ICE_OR_SNOW, "ice or snow"), "Märg": "wet", "Kuiv": "dry", "Pori, saaste": "dry"}


def fetch(path, url):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        print("Downloading", path.name)
        request = urllib.request.Request(url, headers={"User-Agent": "estonia-icing-map/1.0", "Accept": "text/csv"})
        with urllib.request.urlopen(request, timeout=60) as answer:
            path.write_bytes(answer.read())
        time.sleep(0.5)
    return path


def estonian_grid(longitude, latitude):
    """Metres east and north in EPSG:3301, the grid that the police data uses (Lambert projection)."""
    e = (2 / 298.257222101 - 1 / 298.257222101 ** 2) ** 0.5
    lat, first, second, origin = np.radians(latitude), *np.radians([58, 59 + 1 / 3, 57 + 31 / 60 + 3.19415 / 3600])

    def m(x):
        return np.cos(x) / np.sqrt(1 - (e * np.sin(x)) ** 2)

    def t(x):
        return np.tan(np.pi / 4 - x / 2) / ((1 - e * np.sin(x)) / (1 + e * np.sin(x))) ** (e / 2)

    n = np.log(m(first) / m(second)) / np.log(t(first) / t(second))
    radius, radius_origin = (6378137 * m(first) / n * (t(x) / t(first)) ** n for x in (lat, origin))
    angle = n * np.radians(np.asarray(longitude) - 24)
    return 500000 + radius * np.sin(angle), 6375000 + radius_origin - radius * np.cos(angle)


def winter_weather(folder, winter, position):
    """Four tables, one row per station and one column per hour.

    Air, mean air of the 72 hours before, and "something fell" in the last 3 and in the last 24 hours (1, 0 or unknown).
    """
    begin = datetime(winter, 10, 28, tzinfo=timezone.utc)
    tables = {element: np.full((len(position), HOURS), np.nan) for element in ("TA", "PR1H")}
    for element, table in tables.items():
        for year, month in [(winter, m) for m in (10, 11, 12)] + [(winter + 1, m) for m in (1, 2, 3)]:
            url = WEATHER.format(year, month, element) + ("&paev=gte.28" if month == 10 else "")
            with open(fetch(folder / "weather" / f"{year}-{month:02}-{element}.csv", url), encoding="utf-8") as file:
                for row in csv.DictReader(file):
                    hour = datetime(year, month, int(row["paev"]), int(row["tund"]), tzinfo=timezone.utc)
                    table[position[row["jaam_nimi"]], (hour - begin) // HOUR] = float(row["vaartus"])
    mean72, wet, wet_day = np.full((3, len(position), HOURS), np.nan)
    for station in position.values():
        warmth, known = last_hours(tables["TA"][station], 72, 1)
        mean72[station] = np.where(known >= 54, warmth / np.maximum(known, 1), np.nan)
        wet[station], wet_day[station] = fell(tables["PR1H"][station], 3, 3), fell(tables["PR1H"][station], 24, 18)
    return begin, (tables["TA"], mean72, wet, wet_day)


def conditions(formula, km, air, mean72, wet, wet_day):
    """What the map would have said, and would the first rule have warned?"""
    near = np.argsort(km)
    air, mean72, wet, wet_day, km = air[near], mean72[near], wet[near], wet_day[near], np.maximum(km[near], 0.001)
    both = np.where(np.isnan(air + mean72), np.nan, 0)    # a thermometer needs both values
    temperature, thermometer_km = nearest(air + both, km, 5, 2)
    mean, _ = nearest(mean72 + both, km, 5, 2)
    (vote, gauge_km), (vote_day, _) = nearest(wet, km, 3, 1), nearest(wet_day, km, 3, 1)
    is_wet, chance = vote >= 0.5, predict(formula, temperature, mean)
    nothing_new = np.where(chance >= 0.5, np.where(vote_day >= 0.5, "old ice", "cold and dry"), "no sign")
    condition = np.where(is_wet, np.select([chance >= LIKELY, chance >= POSSIBLE], ["likely", "possible"], "no sign"), nothing_new)
    condition[np.maximum(thermometer_km, gauge_km) > LIMIT] = "no data"
    return condition, is_wet & (abs(temperature) <= 2)


def times_as_often(condition, is_crash, crash, day):
    """How many times as often do crashes happen as under "no sign"? With 95% ranges.

    A conditional logistic regression: every crash is compared only with its own other weeks. Crashes of
    one day share their weather, so the ranges count a day, not a crash, as one piece of evidence.
    """
    names = CLASSES[:-1]
    x = np.column_stack([condition == name for name in names]).astype(float)
    weights = np.zeros(len(names))

    def total(group, values):
        return np.column_stack([np.bincount(group, column) for column in values.T])

    for _ in range(30):
        risk = np.exp(x @ weights)
        share = risk / np.bincount(crash, risk)[crash]
        centred = x - total(crash, share[:, None] * x)[crash]
        information = (centred.T * share) @ centred
        weights += np.linalg.solve(information, (is_crash - share) @ x)
    surprise = total(day, (is_crash - share)[:, None] * x)
    inverse = np.linalg.inv(information)
    error = 1.96 * np.sqrt(np.diag(inverse @ surprise.T @ surprise @ inverse))
    return {name: {"times": round(float(np.exp(w)), 2), "range": [round(float(np.exp(w + side)), 2) for side in (-e, e)]}
            for name, w, e in zip(names, weights, error)}


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "downloads" / "crashes"
    values = json.loads((HERE / "rule_results.json").read_text(encoding="utf-8"))["formula"]
    formula = [values[name] for name in ("constant", "air", "mean_72h")]
    with open(HERE.parent / "weather" / "stations.csv", encoding="utf-8", newline="") as file:
        stations = list(csv.DictReader(file))
    position = {station["station_name"]: i for i, station in enumerate(stations)}
    east, north = estonian_grid(*np.array([(float(s["longitude"]), float(s["latitude"])) for s in stations]).T)

    crashes = {winter: [] for winter in WINTERS}
    with open(fetch(folder / "lo_2011_2026.csv", CRASHES), encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file, delimiter=";"):
            when = datetime.fromisoformat(row["Toimumisaeg"])
            winter = when.year if when.month > 6 else when.year - 1
            # Midnight is left out, because it is also written when the time is not known.
            if (when.month in (11, 12, 1, 2, 3) and winter in crashes and when.time() != datetime.min.time()
                    and row["Tee liik"] in STATE_ROADS and row["X koordinaat"]):
                crashes[winter].append((when, float(row["Y koordinaat"]), float(row["X koordinaat"]), row["Teekatte seisund"]))

    at_crash, compared = [], []
    for winter in WINTERS:
        begin, weather = winter_weather(folder, winter, position)
        for when, x, y, surface in crashes[winter]:
            # The last full hour before the crash, and the same weekday and hour in the rest of the month.
            hour = when.replace(minute=0, second=0)
            others = [hour + timedelta(days=7 * week) for week in range(-4, 5) if week]
            hours = [hour] + [other for other in others if other.month == hour.month]
            columns = [(time_there.replace(tzinfo=TALLINN) - begin) // HOUR for time_there in hours]
            km = np.hypot(east - x, north - y) / 1000
            condition, first_rule = conditions(formula, km, *(table[:, columns] for table in weather))
            if condition[0] != "no data":
                at_crash.append((condition[0], first_rule[0], SURFACES.get(surface, "unknown"), winter))
                compared += [(name, i == 0, len(at_crash), hour.toordinal()) for i, name in enumerate(condition) if name != "no data"]

    condition, first_rule, surface, winter = (np.array(column) for column in zip(*at_crash))
    known, icy = surface != "unknown", surface == "ice or snow"

    def summary(inside, among=True):
        """The state of the road at these crashes, and their part of all crashes on ice or snow."""
        found = surface[inside & among & known]
        return {"crashes": len(found), **{name: round(float((found == name).mean()), 4) for name in ("ice or snow", "wet", "dry")},
                "share_of_icy_crashes": round(float(inside[icy & among].mean()), 4)}

    results = {
        "winter_crashes": sum(map(len, crashes.values())), "with_weather_within_30_km": len(at_crash),
        "all": summary(known), **{name: summary(condition == name) for name in CLASSES},
        "likely or possible": summary(np.isin(condition, CLASSES[:2])),
        "likely, possible or old ice": summary(np.isin(condition, CLASSES[:3])),
        "first rule": summary(first_rule),
        "winters 2019 to 2025": {name: summary(condition == name, winter >= 2019) for name in CLASSES},
        "times_as_often_as_no_sign": times_as_often(*(np.array(column) for column in zip(*compared)))}
    text = json.dumps(results, indent=2)
    (HERE / "crashes.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
