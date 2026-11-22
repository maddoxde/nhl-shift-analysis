"""Clean data/NHL_EventData.csv into data/NHL_EventData_clean.parquet.

Steps:
  1. Keep 2010-11 onward (earlier seasons lack on-ice players / complete games).
  2. Drop exact duplicate rows.
  3. Flag regular-season shootouts (period 5) and zero out their Goal/Corsi/etc.
  4. Recompute score state from goals (the original ScoreState column is unreliable).
  5. Player IDs of 0 -> NULL.
  6. Count skaters on ice per team; flag pulled goalies.
  7. Normalize coordinates so the event team always attacks toward +x.
  8. Flag rows whose on-ice lists disagree with StrengthState (lineup_ok).
"""
from common import DATA, EVENTS, connect

SRC = DATA / "NHL_EventData.csv"
OUT = EVENTS

con = connect()
con.execute("SET preserve_insertion_order = false")  # the dedup over 6M wide rows needs the memory

con.execute(f"""
CREATE TEMP TABLE raw AS
SELECT * FROM read_csv('{SRC}', nullstr=['\\N', ''], sample_size=-1)
WHERE Season >= 20102011
""")

con.execute("""
CREATE TEMP TABLE dedup AS
SELECT * EXCLUDE (EventIndex), min(EventIndex) AS EventIndex
FROM raw
GROUP BY ALL
""")

con.execute("""
CREATE TEMP TABLE base AS
SELECT
    * EXCLUDE (Player1_ID, Player2_ID, Player3_ID, Goal, Corsi, Fenwick, Shot, ScoreState),
    nullif(Player1_ID, 0) AS Player1_ID,
    nullif(Player2_ID, 0) AS Player2_ID,
    nullif(Player3_ID, 0) AS Player3_ID,
    (SeasonState = 'regular' AND Period = 5) AS is_shootout,
    CASE WHEN SeasonState = 'regular' AND Period = 5 THEN 0 ELSE Goal END AS Goal,
    CASE WHEN SeasonState = 'regular' AND Period = 5 THEN 0 ELSE Corsi END AS Corsi,
    CASE WHEN SeasonState = 'regular' AND Period = 5 THEN 0 ELSE Fenwick END AS Fenwick,
    CASE WHEN SeasonState = 'regular' AND Period = 5 THEN 0 ELSE Shot END AS Shot,
    ScoreState AS ScoreState_orig,
    coalesce(len(string_split(trim(Home_Forwards_ID), ' ')), 0)
      + coalesce(len(string_split(trim(Home_Defenders_ID), ' ')), 0) AS home_skaters,
    coalesce(len(string_split(trim(Away_Forwards_ID), ' ')), 0)
      + coalesce(len(string_split(trim(Away_Defenders_ID), ' ')), 0) AS away_skaters,
    Home_Goalie_ID IS NULL AS home_goalie_pulled,
    Away_Goalie_ID IS NULL AS away_goalie_pulled
FROM dedup
""")

# Score before each event, from the home team's perspective.
con.execute("""
CREATE TEMP TABLE scored AS
SELECT *,
    coalesce(sum(CASE WHEN Goal = 1 AND Venue = 'Home' THEN 1 ELSE 0 END) OVER w, 0) AS home_score,
    coalesce(sum(CASE WHEN Goal = 1 AND Venue = 'Away' THEN 1 ELSE 0 END) OVER w, 0) AS away_score
FROM base
WINDOW w AS (PARTITION BY GameID ORDER BY EventIndex
             ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
""")

# Attacking direction per (game, period, team): sign of median x on unblocked shots.
con.execute("""
CREATE TEMP TABLE direction AS
SELECT GameID, Period, EventTeam,
       CASE WHEN median(x) >= 0 THEN 1 ELSE -1 END AS dir
FROM scored
WHERE Fenwick = 1 AND x IS NOT NULL
GROUP BY ALL
""")

con.execute(f"""
COPY (
    SELECT s.*,
        s.home_score - s.away_score AS score_diff_home,
        CASE s.Venue WHEN 'Home' THEN s.home_score - s.away_score
                     WHEN 'Away' THEN s.away_score - s.home_score END AS score_diff_team,
        s.x * d.dir AS x_norm,
        s.y * d.dir AS y_norm,
        -- On-ice lists agree with StrengthState (written from the event team's view).
        CASE WHEN regexp_matches(s.StrengthState, '^[3-6]v[3-6]$') THEN
            CASE s.Venue
                WHEN 'Home' THEN s.home_skaters = CAST(s.StrengthState[1] AS INT)
                             AND s.away_skaters = CAST(s.StrengthState[3] AS INT)
                WHEN 'Away' THEN s.away_skaters = CAST(s.StrengthState[1] AS INT)
                             AND s.home_skaters = CAST(s.StrengthState[3] AS INT)
            END
        END AS lineup_ok
    FROM scored s
    LEFT JOIN direction d USING (GameID, Period, EventTeam)
    ORDER BY GameID, EventIndex
) TO '{OUT}'
""")

print(con.sql(f"""
SELECT count(*) AS rows, count(DISTINCT GameID) AS games,
       (SELECT count(*) FROM raw) - (SELECT count(*) FROM dedup) AS dupes_dropped,
       count(*) FILTER (WHERE is_shootout) AS shootout_rows
FROM '{OUT}'
"""))
