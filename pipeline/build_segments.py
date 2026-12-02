"""Turn shift charts into on-ice segments, 5v5 stints and line changes.

A segment is a stretch of game time with no one coming on or off and no faceoff.
Outputs:
  segments.parquet  every segment: both teams' skaters and goalies
  stints.parquet    5v5 segments with MoneyPuck xG, score and how the stint started
                    (home team's zone of the faceoff that opened it, or 'fly')
  changes.parquet   every moment a team brought on new skaters, flagged on-the-fly
                    when no faceoff happened that second

Usage: python3 -m pipeline.build_segments
"""
from common import CHANGES, EVENTS, SEGMENTS, SHIFTS, SHOTS, STINTS, connect

con = connect()

con.execute(f"""
CREATE TEMP TABLE games AS SELECT DISTINCT GameID, home, away FROM '{SHOTS}';

CREATE TEMP TABLE goalies AS
SELECT DISTINCT id FROM (
    SELECT Home_Goalie_ID AS id FROM '{EVENTS}' UNION ALL SELECT Away_Goalie_ID FROM '{EVENTS}'
    UNION ALL SELECT goalieIdForShot::BIGINT FROM '{SHOTS}'
) WHERE id IS NOT NULL;

-- Faceoffs, with the zone from the home team's point of view.
CREATE TEMP TABLE faceoffs AS
SELECT GameID, GameTime AS t,
       any_value(CASE WHEN Venue = 'Home' THEN Zone ELSE translate(Zone, 'OD', 'DO') END) AS zone
FROM '{EVENTS}' WHERE Event = 'faceoff' GROUP BY ALL;

CREATE TEMP TABLE sh AS
SELECT s.GameID, s.player_id, s.team, s.start_s, s.end_s,
       s.player_id IN (SELECT id FROM goalies) AS is_goalie, s.team = g.home AS is_home
FROM '{SHIFTS}' s JOIN games g USING (GameID)
WHERE s.end_s > s.start_s;

-- Segment boundaries: every shift start/end and every faceoff, numbered within a game.
CREATE TEMP TABLE bounds AS
SELECT GameID, t, row_number() OVER w AS idx, lead(t) OVER w AS t_end
FROM (SELECT GameID, start_s AS t FROM sh UNION SELECT GameID, end_s FROM sh
      UNION SELECT GameID, t FROM faceoffs WHERE GameID IN (SELECT GameID FROM games))
WINDOW w AS (PARTITION BY GameID ORDER BY t);

-- Each shift covers segments idx(start) .. idx(end) - 1.
CREATE TEMP TABLE onice AS
SELECT sh.GameID, unnest(range(b1.idx, b2.idx)) AS idx, sh.player_id, sh.is_goalie, sh.is_home
FROM sh
JOIN bounds b1 ON b1.GameID = sh.GameID AND b1.t = sh.start_s
JOIN bounds b2 ON b2.GameID = sh.GameID AND b2.t = sh.end_s;

COPY (
    SELECT o.GameID, o.idx, b.t AS t0, b.t_end AS t1, b.t_end - b.t AS seconds,
           list_sort(list(o.player_id) FILTER (WHERE o.is_home AND NOT o.is_goalie)) AS home_sk,
           list_sort(list(o.player_id) FILTER (WHERE NOT o.is_home AND NOT o.is_goalie)) AS away_sk,
           count(*) FILTER (WHERE o.is_home AND o.is_goalie) AS home_g,
           count(*) FILTER (WHERE NOT o.is_home AND o.is_goalie) AS away_g,
           coalesce(f.zone, 'fly') AS start
    FROM onice o JOIN bounds b USING (GameID, idx)
    LEFT JOIN faceoffs f ON f.GameID = o.GameID AND f.t = b.t
    GROUP BY ALL
    ORDER BY GameID, idx
) TO '{SEGMENTS}';
""")

# 5v5 stints. A shot belongs to the stint with t0 <= time < t1, and must also be
# 5v5 per MoneyPuck (shift charts miss brief delayed-penalty goalie pulls).
# Score is the score after the last shot before the stint.
con.execute(f"""
CREATE TEMP TABLE seg5 AS
SELECT * FROM '{SEGMENTS}'
WHERE len(home_sk) = 5 AND len(away_sk) = 5 AND home_g = 1 AND away_g = 1 AND seconds > 0;

CREATE TEMP TABLE shots AS
SELECT s.GameID, s.time - CASE WHEN f.t IS NOT NULL AND s.timeSinceFaceoff > 0 THEN 0.5 ELSE 0 END AS time, team = home AS is_home, xGoal, is_5v5,
       homeTeamGoals + (goal = 1 AND team = home)::INT - awayTeamGoals - (goal = 1 AND team = away)::INT AS diff_after
FROM '{SHOTS}' s LEFT JOIN faceoffs f ON f.GameID = s.GameID AND f.t = s.time;

COPY (
    WITH xg AS (
        SELECT s.GameID, s.idx,
               sum(x.xGoal) FILTER (WHERE x.is_home) AS xg_home,
               sum(x.xGoal) FILTER (WHERE NOT x.is_home) AS xg_away
        FROM seg5 s JOIN shots x ON x.GameID = s.GameID AND x.time >= s.t0 AND x.time < s.t1
        WHERE x.is_5v5
        GROUP BY ALL
    ),
    score AS (
        SELECT s.GameID, s.idx, coalesce(x.diff_after, 0) AS diff
        FROM seg5 s ASOF LEFT JOIN shots x ON x.GameID = s.GameID AND x.time < s.t0
    )
    SELECT s.GameID, (s.GameID // 1000000) * 10001 + 1 AS Season, s.GameID % 1000000 >= 30000 AS playoffs,
           greatest(least(sc.diff, 2), -2) AS score_home, s.start,
           array_to_string(s.home_sk, ' ') AS home_ids, array_to_string(s.away_sk, ' ') AS away_ids,
           s.seconds, coalesce(x.xg_home, 0) AS xg_home, coalesce(x.xg_away, 0) AS xg_away
    FROM seg5 s LEFT JOIN xg x USING (GameID, idx) LEFT JOIN score sc USING (GameID, idx)
    WHERE s.GameID IN (SELECT GameID FROM faceoffs)  -- seasons with faceoff locations
    ORDER BY s.GameID, s.idx
) TO '{STINTS}';
""")

con.execute(f"""
COPY (
    SELECT c.*, f.t IS NULL AS on_the_fly
    FROM (SELECT GameID, team, start_s AS t, count(*) AS n_on
          FROM sh WHERE NOT is_goalie AND start_s % 1200 <> 0 GROUP BY ALL) c
    LEFT JOIN faceoffs f ON f.GameID = c.GameID AND f.t = c.t
    WHERE c.GameID IN (SELECT GameID FROM faceoffs)
) TO '{CHANGES}'
""")

print(con.sql(f"""
SELECT Season, count(DISTINCT GameID) AS games, round(sum(seconds) / 3600 / count(DISTINCT GameID), 2) AS hrs_per_game,
       round(sum(xg_home + xg_away)) AS xg, round(avg((start <> 'fly')::INT), 3) AS share_faceoff_starts
FROM '{STINTS}' WHERE NOT playoffs GROUP BY 1 ORDER BY 1
"""))
