"""Collect hourly weather from every Estonian station into weather/, one CSV file per day.

    python weather.py                          the last five days
    python weather.py 14                       the last 14 days
    python weather.py 2026-12-05 2026-12-09    these days, for example to fill a gap

Hours that are already saved are skipped, so the program can be stopped and started again.
Source: hourly table of the Estonian Environment Agency, https://www.ilmateenistus.ee
All saved times are UTC. The website itself uses Estonian local time.
"""
import csv
import gzip
import html
import http.client
import re
import sys
import time
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

FOLDER = Path(__file__).resolve().parent / "weather"
SITE = "https://www.ilmateenistus.ee"
TABLE = SITE + "/ilm/ilmavaatlused/vaatlusandmed/tunniandmed/?filter%5Bdate%5D={0:%d.%m.%Y}&filter%5Bhour%5D={0:%H}"
STATIONS = SITE + "/ilma_andmed/xml/observations.php"
COLUMNS = ["observed_at", "station_name", "air_temp_c", "humidity_pct", "wind_m_s", "precipitation_mm", "weather"]
TALLINN = ZoneInfo("Europe/Tallinn")
HOUR = timedelta(hours=1)
WAIT_SECONDS = 10    # the pause between pages that the site's robots.txt asks for
RECHECK_HOURS = 3    # some stations report late, so an hour that was read sooner than this is read again
GIVE_UP_AFTER = 3    # so many pages in a row without an answer mean that the site is down


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "estonia-icing-map/1.0", "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            content = answer.read()
            return gzip.decompress(content) if answer.headers.get("Content-Encoding") == "gzip" else content
    except (http.client.HTTPException, EOFError, zlib.error) as problem:
        raise OSError(f"the answer broke off: {problem!r}") from problem


def read_table(page):
    """Return the date and hour that the page says it shows, and one row per station."""
    shown = " ".join(re.findall(r'name="filter\[(?:date|hour)\]"[^>]*value="([^"]*)"', page))
    rows = []
    for table_row in re.findall(r"(?s)<tr.*?</tr>", page):
        cells = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", cell)).split())
                 for cell in re.findall(r"(?s)<t[dh].*?</t[dh]>", table_row)]
        if len(cells) != 13:     # the two heading rows are shorter
            continue
        air, humidity, wind, rain = (cells[i].replace(",", ".") for i in (1, 2, 6, 11))
        if air or rain:
            rows.append([cells[0], air, humidity, wind, rain, cells[9] or cells[10]])
    return shown, rows


def read_hour(hour):
    """Download one hour. The page is refused if it shows another hour than we asked for."""
    local = hour.astimezone(TALLINN)
    asked = f"{local:%d.%m.%Y} {local.hour}:00"
    shown, rows = read_table(download(TABLE.format(local)).decode("utf-8"))
    if shown != asked or not rows:
        raise ValueError(f"asked for {asked}, the page shows {shown or 'nothing'} with {len(rows)} stations")
    return rows


def day_file(hour):
    return FOLDER / f"{hour:%Y-%m-%d}.csv"


def read_day(path):
    """Return {hour as text: rows} for one saved day."""
    hours = {}
    if path.exists():
        with open(path, encoding="utf-8", newline="") as file:
            for row in list(csv.reader(file))[1:]:
                hours.setdefault(row[0], []).append(row[1:])
    return hours


def is_final(hour):
    """Has this hour been saved, and long enough after its time to include the stations that report late?"""
    path = day_file(hour)
    return f"{hour:%Y-%m-%dT%H:%MZ}" in read_day(path) and path.stat().st_mtime > (hour + RECHECK_HOURS * HOUR).timestamp()


def write_csv(path, header, rows):
    """Write to a second file first, so that stopping the program never leaves half a file."""
    FOLDER.mkdir(exist_ok=True)
    unfinished = path.with_suffix(".part")
    with open(unfinished, "w", encoding="utf-8", newline="") as file:
        csv.writer(file, lineterminator="\n").writerows([header, *rows])
    unfinished.replace(path)


def save_stations():
    """Station coordinates are in the live feed. Keep stations that later leave the feed."""
    path, stations = FOLDER / "stations.csv", {}
    if path.exists():
        with open(path, encoding="utf-8", newline="") as file:
            stations = {row[0]: row[1:] for row in list(csv.reader(file))[1:]}
    for station in ElementTree.fromstring(download(STATIONS)).iter("station"):
        place = [station.findtext("longitude"), station.findtext("latitude")]
        if all(place):
            stations[station.findtext("name").strip()] = place
    write_csv(path, ["station_name", "longitude", "latitude"], [[name, *stations[name]] for name in sorted(stations)])


def collect(first, last):
    """Save every missing hour from first to last, the newest first. What fails now is tried again by the next run."""
    try:
        save_stations()
    except (OSError, ElementTree.ParseError) as problem:
        if not (FOLDER / "stations.csv").exists():
            raise
        print("The station list stays as it was:", problem)
    hours = [first + i * HOUR for i in range(int((last - first) / HOUR) + 1)]
    # In October one local hour comes twice and the site shows it once. The second one is left out.
    missing = [hour for hour in hours if hour.astimezone(TALLINN).fold == 0 and not is_final(hour)]
    print(f"{len(missing)} of {len(hours)} hours to download, about {len(missing) * (WAIT_SECONDS + 1) / 60:.0f} minutes")
    unanswered = 0
    for hour in reversed(missing):
        time.sleep(WAIT_SECONDS)
        try:
            rows = read_hour(hour)
        except (OSError, ValueError) as problem:
            print(f"{hour:%Y-%m-%d %H:%M} UTC skipped: {problem}", flush=True)
            unanswered = unanswered + 1 if isinstance(problem, OSError) else 0
            if unanswered == GIVE_UP_AFTER:
                print("The weather site does not answer. The other hours wait for the next run.")
                break
            continue
        unanswered = 0
        day = read_day(day_file(hour))
        day[f"{hour:%Y-%m-%dT%H:%MZ}"] = rows
        write_csv(day_file(hour), COLUMNS, [[time_text, *row] for time_text in sorted(day) for row in day[time_text]])
        print(f"{hour:%Y-%m-%d %H:%M} UTC: {len(rows)} stations", flush=True)


def chosen_hours(arguments, days=5):
    """Two dates from the command line, or a number of days up to the present hour."""
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    if not arguments or arguments[0].isdigit():
        return now - timedelta(days=int(arguments[0]) if arguments else days), now
    first, last = (datetime.fromisoformat(text).replace(tzinfo=timezone.utc) for text in (arguments[0], arguments[-1]))
    return first, min(last + 23 * HOUR, now)


if __name__ == "__main__":
    collect(*chosen_hours(sys.argv[1:]))
