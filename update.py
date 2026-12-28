"""Bring the map up to date: collect the weather, load it, run the rule, write the website files.

    python update.py                          the last two days
    python update.py 31                       the last 31 days, as GitHub does every hour
    python update.py 2026-12-08 2026-12-09    these days

It only downloads hours that are missing. Run it by hand or let the computer start it every hour.
"""
import csv
import sys
from datetime import timedelta

import psycopg

import export_site
import weather
from load_map import DATABASE

HISTORY = timedelta(hours=72)    # the rule needs the three days before every hour


def load(database, first, last):
    """Copy the saved weather files of these days into the database."""
    with open(weather.FOLDER / "stations.csv", encoding="utf-8", newline="") as file:
        for station in list(csv.reader(file))[1:]:
            database.execute("""INSERT INTO icing.weather_station (station_name, longitude, latitude) VALUES (%s, %s, %s)
                                ON CONFLICT (station_name) DO UPDATE
                                SET longitude = EXCLUDED.longitude, latitude = EXCLUDED.latitude""", station)
    database.execute("""CREATE TEMP TABLE new_weather (observed_at TIMESTAMPTZ, station_name TEXT, air_temp_c NUMERIC,
                        humidity_pct NUMERIC, wind_m_s NUMERIC, precipitation_mm NUMERIC, weather TEXT)""")
    with database.cursor().copy("COPY new_weather FROM STDIN (FORMAT csv)") as copy:
        for i in range((last.date() - first.date()).days + 1):
            path = weather.day_file(first + timedelta(days=i))
            if path.exists():
                copy.write(path.read_text(encoding="utf-8").partition("\n")[2])    # without the heading line
    # In Estonian, freezing rain is "jäätuv vihm" and freezing drizzle is "jäätuv uduvihm".
    database.execute("""INSERT INTO icing.observation (station_id, observed_at, air_temp_c, precipitation_mm, freezing_rain)
                        SELECT station_id, observed_at, air_temp_c, precipitation_mm, weather LIKE '%jäätuv%vihm%'
                        FROM new_weather JOIN icing.weather_station USING (station_name)
                        ON CONFLICT (station_id, observed_at) DO UPDATE
                        SET air_temp_c = EXCLUDED.air_temp_c, precipitation_mm = EXCLUDED.precipitation_mm,
                            freezing_rain = EXCLUDED.freezing_rain""")
    unknown = database.execute("""SELECT STRING_AGG(DISTINCT station_name, ', ') FROM new_weather
                                  WHERE station_name NOT IN (SELECT station_name FROM icing.weather_station)""").fetchone()[0]
    if unknown:
        print("Left out, because their coordinates are not published:", unknown)
    database.execute("DROP TABLE new_weather")
    database.execute("ANALYZE icing.observation")


def calculate(database, first, last):
    """Run the rule in sql/03_rule.sql for every hour that has observations."""
    hours = database.execute("""SELECT observed_at, COUNT(precipitation_mm) FROM icing.observation
                                WHERE observed_at BETWEEN %s AND %s GROUP BY observed_at ORDER BY observed_at""", (first, last)).fetchall()
    # Most stations report an hour 12 to 18 minutes after it. Until the rain gauges have, the newest hour has to wait,
    # because it would show far too many roads without data.
    if len(hours) > 1 and hours[-1][1] < 0.9 * hours[-2][1]:
        print(f"{hours.pop()[0]} waits for the next run, because many rain gauges have not reported yet")
    for hour, _ in hours:
        database.execute("SELECT icing.calculate_hour(%s)", (hour,))


def main():
    first, last = weather.chosen_hours(sys.argv[1:], days=2)
    weather.collect(first - HISTORY, last)
    with psycopg.connect(DATABASE) as database:
        load(database, first - HISTORY, last)
        calculate(database, first, last)
    with psycopg.connect(DATABASE) as database:
        export_site.export(database)


if __name__ == "__main__":
    main()
