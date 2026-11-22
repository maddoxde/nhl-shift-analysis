"""Head coach for every team in every regular-season game -> data/coaches.csv.

Coaches rarely change mid-season, so for each team-season we look up the first
and last game, and binary-search for the switch only when they differ. About
1,000 requests instead of 19,000. Responses are cached, so reruns resume.

Usage: python3 -m pipeline.scrape_coaches
"""
import json
import time

import pandas as pd

from common import COACHES, DATA, SHOTS, connect
from pipeline.scrape_shifts import get_json

URL = "https://api-web.nhle.com/v1/gamecenter/{}/right-rail"
CACHE = DATA / "coaches_cache.json"

cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}


def coaches(gid):
    """(home coach, away coach) for one game."""
    if str(gid) not in cache:
        info = get_json(URL.format(gid)).get("gameInfo", {})
        cache[str(gid)] = [(info.get(side, {}).get("headCoach") or {}).get("default", "")
                           for side in ("homeTeam", "awayTeam")]
        CACHE.write_text(json.dumps(cache))
        time.sleep(0.3)
    return cache[str(gid)]


def team_season(games, sides):
    """Coach for each game of one team-season, filled in by bisection."""
    coach = lambda i: coaches(games[i])[sides[i]]
    out = [None] * len(games)

    def fill(lo, hi):
        if coach(lo) == coach(hi):
            out[lo:hi + 1] = [coach(lo)] * (hi - lo + 1)
        elif hi - lo == 1:
            out[lo], out[hi] = coach(lo), coach(hi)
        else:
            mid = (lo + hi) // 2
            fill(lo, mid)
            fill(mid, hi)

    fill(0, len(games) - 1)
    return out


con = connect()
games = con.sql(f"""
    SELECT DISTINCT season, GameID, home AS team, 0 AS side FROM '{SHOTS}' WHERE isPlayoffGame = 0
    UNION ALL
    SELECT DISTINCT season, GameID, away, 1 FROM '{SHOTS}' WHERE isPlayoffGame = 0
    ORDER BY season, team, GameID
""").df()

rows = []
for (season, team), g in games.groupby(["season", "team"]):
    for gid, coach in zip(g.GameID, team_season(g.GameID.tolist(), g.side.tolist())):
        rows.append((season, gid, team, coach))
pd.DataFrame(rows, columns=["season", "GameID", "team", "coach"]).to_csv(COACHES, index=False)
