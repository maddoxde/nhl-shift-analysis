"""Game dates, start times and venue time zones -> data/schedule.csv.

One request per team-season to the NHL's club schedule endpoint.

Usage: python3 -m pipeline.scrape_schedule
"""
import time

import pandas as pd

from common import DATA, SHOTS, connect
from pipeline.scrape_shifts import get_json

URL = "https://api-web.nhle.com/v1/club-schedule-season/{}/{}{}"

con = connect()
team_seasons = con.sql(f"SELECT DISTINCT season, home FROM '{SHOTS}' ORDER BY 1, 2").fetchall()

games = {}
for season, team in team_seasons:
    for g in get_json(URL.format(team, season, season + 1))["games"]:
        if g["gameType"] in (2, 3):  # regular season, playoffs
            games[g["id"]] = {
                "GameID": g["id"], "date": g["gameDate"], "start_utc": g["startTimeUTC"],
                "utc_offset": int(g["venueUTCOffset"].split(":")[0]),
                "home": g["homeTeam"]["abbrev"], "away": g["awayTeam"]["abbrev"],
                "venue": g.get("venue", {}).get("default", ""),
            }
    time.sleep(0.3)

pd.DataFrame(games.values()).sort_values("GameID").to_csv(DATA / "schedule.csv", index=False)
print(f"{len(games)} games")
