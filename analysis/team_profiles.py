"""Team-season shift habits vs. results (regular season, 2010-11 to 2024-25).

Shift habits:
  avg_shift_f / avg_shift_d  mean shift length in seconds (all strengths)
  long_f                     share of forward shifts over 60 seconds
  top6f / top4d              share of 5v5 ice time going to the top 6 forwards /
                             top 4 defensemen (5v5 only, so power plays don't count)
  on_fly                     share of changes made on the fly
Results: points % (2 for a win, 1 for an OT/SO loss) and 5v5 xGF%.
Talent: prior-season RAPM of the skaters a team used, weighted by 5v5 ice time
(players without a prior season count as average).
Churn: number of skaters who played 5v5 minutes for the team, a proxy for injuries.

Output: results/team_profiles.csv; prints each habit's link to points %, raw,
controlling for talent, and controlling for talent and churn.
"""
import numpy as np
import pandas as pd

from common import CHANGES, RESULTS, SHIFTS, SHOTS, STINTS, connect, create_positions

HABITS = ["avg_shift_f", "avg_shift_d", "long_f", "top6f", "top4d", "on_fly"]

con = connect()
create_positions(con)
con.execute(f"""
CREATE TEMP TABLE games AS SELECT DISTINCT season, GameID, home, away FROM '{SHOTS}' WHERE isPlayoffGame = 0;

-- 5v5 ice time per player per team-season.
CREATE TEMP TABLE toi5 AS
SELECT g.season, side.team, side.player_id::BIGINT AS player_id, sum(s.seconds) AS secs
FROM '{STINTS}' s JOIN games g USING (GameID),
LATERAL (SELECT g.home AS team, unnest(string_split(s.home_ids, ' ')) AS player_id
         UNION ALL SELECT g.away, unnest(string_split(s.away_ids, ' '))) side
WHERE NOT s.playoffs
GROUP BY ALL;
""")

habits = con.sql(f"""
WITH shifts AS (
    SELECT g.season, s.team, p.pos, s.duration_s
    FROM '{SHIFTS}' s JOIN games g USING (GameID) JOIN pos p USING (player_id)
    WHERE s.duration_s > 0
),
ranked AS (
    SELECT t.*, p.pos, row_number() OVER (PARTITION BY season, team, pos ORDER BY secs DESC) AS rk
    FROM toi5 t JOIN pos p USING (player_id)
)
SELECT season, team,
       (SELECT avg(duration_s) FROM shifts x WHERE x.season = r.season AND x.team = r.team AND pos = 'F') AS avg_shift_f,
       (SELECT avg(duration_s) FROM shifts x WHERE x.season = r.season AND x.team = r.team AND pos = 'D') AS avg_shift_d,
       (SELECT avg((duration_s > 60)::INT) FROM shifts x WHERE x.season = r.season AND x.team = r.team AND pos = 'F') AS long_f,
       sum(secs) FILTER (WHERE pos = 'F' AND rk <= 6) / sum(secs) FILTER (WHERE pos = 'F') AS top6f,
       sum(secs) FILTER (WHERE pos = 'D' AND rk <= 4) / sum(secs) FILTER (WHERE pos = 'D') AS top4d
FROM ranked r GROUP BY ALL
""").df()

on_fly = con.sql(f"""
SELECT g.season, c.team, avg(c.on_the_fly::INT) AS on_fly
FROM '{CHANGES}' c JOIN games g USING (GameID) GROUP BY ALL
""").df()

results = con.sql(f"""
WITH g AS (
    SELECT season, GameID, any_value(home) AS home, any_value(away) AS away,
           any_value(homeTeamWon) AS home_won, max(period) > 3 AS extra
    FROM '{SHOTS}' WHERE isPlayoffGame = 0 GROUP BY ALL
),
pts AS (
    SELECT season, home AS team, CASE WHEN home_won = 1 THEN 2 WHEN extra THEN 1 ELSE 0 END AS pts FROM g
    UNION ALL
    SELECT season, away, CASE WHEN home_won = 0 THEN 2 WHEN extra THEN 1 ELSE 0 END FROM g
),
xg AS (
    SELECT season, team, sum(xGoal) AS xgf, 0 AS xga FROM '{SHOTS}' WHERE is_5v5 AND isPlayoffGame = 0 GROUP BY ALL
    UNION ALL
    SELECT season, CASE WHEN team = home THEN away ELSE home END, 0, sum(xGoal)
    FROM '{SHOTS}' WHERE is_5v5 AND isPlayoffGame = 0 GROUP BY ALL
)
SELECT p.season, p.team, sum(p.pts) / (2.0 * count(*)) AS pts_pct, any_value(x.xgf_pct) AS xgf_pct
FROM pts p JOIN (SELECT season, team, sum(xgf) / sum(xgf + xga) AS xgf_pct FROM xg GROUP BY ALL) x USING (season, team)
GROUP BY ALL
""").df()

rapm = pd.read_csv(RESULTS / "rapm_5v5.csv")
rapm["season"] = rapm.season // 10000 + 1  # a season's rating describes the following season's talent
toi = con.sql("SELECT * FROM toi5").df().merge(rapm[["season", "player_id", "total"]], how="left").fillna({"total": 0})
talent = (toi.assign(w=toi.secs * toi.total).groupby(["season", "team"])[["w", "secs"]].sum()
          .eval("talent = 5 * w / secs")[["talent"]].reset_index())
churn = toi.groupby(["season", "team"]).size().rename("skaters_used").reset_index()

df = habits.merge(on_fly, how="left").merge(results).merge(talent, how="left").merge(churn)
df.to_csv(RESULTS / "team_profiles.csv", index=False)


def ols(y, *xs):
    X = np.column_stack([np.ones(len(y)), *xs])
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    resid = y - X @ b
    se = np.sqrt(np.diag(resid @ resid / (len(y) - X.shape[1]) * np.linalg.inv(X.T @ X)))
    return b[1], b[1] / se[1]


d = df[df.season > df.season.min()]  # first season has no prior-season talent
print(f"{len(df)} team-seasons; talent vs points % r = {d.talent.corr(d.pts_pct):+.2f}")
print("Points % per +1 SD of each habit (raw | + talent | + talent and churn):")
for h in HABITS:
    z = (d[h] - d[h].mean()) / d[h].std()
    fits = [ols(d.pts_pct.values, z.values),
            ols(d.pts_pct.values, z.values, d.talent.values),
            ols(d.pts_pct.values, z.values, d.talent.values, d.skaters_used.values)]
    print(f"  {h:12s} " + " | ".join(f"{100 * b:+.1f} (t={t:+.1f})" for b, t in fits))
