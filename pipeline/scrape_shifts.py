"""Download NHL shift charts for every game, then combine them into data/shifts.parquet.

Raw JSON is saved per game under data/shifts_raw/<season>/, so the download can
be stopped and rerun; finished games are skipped.

Usage:
    python3 -m pipeline.scrape_shifts            # download (resumable)
    python3 -m pipeline.scrape_shifts --combine  # build shifts.parquet
"""
import json
import sys
import time
import urllib.request

from common import DATA, EVENTS, SHIFTS, SHOTS, connect

URL = "https://api.nhle.com/stats/rest/en/shiftcharts?cayenneExp=gameId={}"
RAW = DATA / "shifts_raw"


def get_json(url, tries=5):
    for i in range(tries):
        try:
            # The NHL API rejects Python's default user agent.
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            print(f"{url}: {e}", flush=True)
            time.sleep(5 * 2 ** i)
    raise RuntimeError(f"could not fetch {url}")


def download():
    con = connect()
    games = con.sql(f"""
        SELECT GameID FROM '{EVENTS}' UNION SELECT GameID FROM '{SHOTS}' ORDER BY 1
    """).fetchall()
    todo = [g for (g,) in games if not (RAW / str(g)[:4] / f"{g}.json").exists()]
    print(f"{len(games)} games, {len(todo)} to download", flush=True)
    for n, gid in enumerate(todo, 1):
        out = RAW / str(gid)[:4] / f"{gid}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(get_json(URL.format(gid))["data"]))
        if n % 500 == 0:
            print(f"{n}/{len(todo)}", flush=True)
        time.sleep(0.5)


def seconds(col):
    # "mm:ss"; DuckDB may read it as a TIME ("mm:ss:00"), and the first two parts match either way.
    c = f"CAST({col} AS VARCHAR)"
    return f"TRY_CAST(split_part({c}, ':', 1) AS INT) * 60 + TRY_CAST(split_part({c}, ':', 2) AS INT)"


def combine():
    connect().execute(f"""
        COPY (
            SELECT gameId AS GameID, playerId AS player_id, firstName || ' ' || lastName AS player,
                   teamAbbrev AS team, period, shiftNumber AS shift_number,
                   (period - 1) * 1200 + {seconds('startTime')} AS start_s,
                   (period - 1) * 1200 + {seconds('endTime')} AS end_s,
                   {seconds('endTime')} - {seconds('startTime')} AS duration_s
            FROM read_json('{RAW}/*/*.json', format='array', union_by_name=true)
            WHERE typeCode = 517  -- shifts (505 rows are goal markers)
            ORDER BY GameID, start_s, player_id
        ) TO '{SHIFTS}'
    """)


if __name__ == "__main__":
    combine() if "--combine" in sys.argv else download()
