"""Schedule and fatigue context for every team in every game -> data/team_context.parquet.

Everything is known before puck drop:
  rest        days since the team's last game (capped at 4)
  b2b         second game of a back-to-back
  games7      games played in the previous 7 days
  tz_shift    time zones crossed since the last game
  prev_ot     last game went to overtime or a shootout
  prev_pace   unblocked shots by both teams in the last game
  pace20      average unblocked shots per game (both teams) over the previous 20 games
Plus form over the previous 20 games: xgf20 (5v5 xG share) and gd20 (goal diff per game).

Usage: python3 -m pipeline.team_context
"""
from common import DATA, SHOTS, connect

con = connect()
con.execute(f"""
CREATE TEMP TABLE results AS
SELECT GameID, any_value(season) AS season, any_value(isPlayoffGame) = 1 AS playoffs,
       any_value(homeTeamWon) AS home_won, max(period) > 3 AS extra, count(*) AS shots
FROM '{SHOTS}' GROUP BY 1;

CREATE TEMP TABLE tg AS
WITH s AS (SELECT * FROM read_csv('{DATA}/schedule.csv') JOIN results USING (GameID))
SELECT GameID, season, playoffs, date::DATE AS date, utc_offset, home AS team, away AS opp, true AS is_home,
       home_won = 1 AS won, extra, shots FROM s
UNION ALL
SELECT GameID, season, playoffs, date::DATE, utc_offset, away, home, false, home_won = 0, extra, shots FROM s;

CREATE TEMP TABLE box AS
SELECT GameID, side.team,
       sum(xGoal) FILTER (WHERE is_5v5 AND s.team = side.team) AS xgf,
       sum(xGoal) FILTER (WHERE is_5v5 AND s.team <> side.team) AS xga,
       sum(goal) FILTER (WHERE s.team = side.team AND (isPlayoffGame = 1 OR period <= 4)) AS gf,
       sum(goal) FILTER (WHERE s.team <> side.team AND (isPlayoffGame = 1 OR period <= 4)) AS ga
FROM '{SHOTS}' s, LATERAL (SELECT s.home AS team UNION ALL SELECT s.away) side
GROUP BY ALL;

COPY (
    WITH t AS (
        SELECT tg.*, box.xgf, box.xga, box.gf, box.ga,
               lag(date) OVER w AS prev_date, lag(utc_offset) OVER w AS prev_offset,
               lag(extra) OVER w AS prev_extra, lag(shots) OVER w AS prev_shots
        FROM tg LEFT JOIN box USING (GameID, team)
        WINDOW w AS (PARTITION BY team ORDER BY date, GameID)
    )
    SELECT GameID, season, playoffs, date, team, opp, is_home, won,
           least(coalesce(date - prev_date, 4), 4) AS rest,
           coalesce(date - prev_date = 1, false) AS b2b,
           count(*) OVER (PARTITION BY team ORDER BY date
                          RANGE BETWEEN INTERVAL 7 DAYS PRECEDING AND INTERVAL 1 DAY PRECEDING) AS games7,
           coalesce(abs(utc_offset - prev_offset), 0) AS tz_shift,
           coalesce(prev_extra, false) AS prev_ot,
           coalesce(prev_shots, 110) AS prev_pace,
           avg(shots) OVER last20 AS pace20,
           sum(xgf) OVER last20 / (sum(xgf) OVER last20 + sum(xga) OVER last20) AS xgf20,
           (sum(gf) OVER last20 - sum(ga) OVER last20) / count(*) OVER last20 AS gd20
    FROM t
    WINDOW last20 AS (PARTITION BY team ORDER BY date, GameID ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING)
) TO '{DATA}/team_context.parquet';
""")
print(con.sql(f"""
SELECT season, count(*) / 2 AS games, round(avg(b2b::INT), 3) AS b2b_share, round(avg(tz_shift), 2) AS avg_tz_shift
FROM '{DATA}/team_context.parquet' GROUP BY 1 ORDER BY 1
"""))
