"""What changes when a team replaces its coach mid-season?

For each mid-season coaching change (10+ games on each side), compare the team's
games before and after the switch on:
  pts_pct      points %
  xgf_pct      5v5 xG share
  tilt         how much 5v5 ice time leans toward better players: TOI-weighted
               minus unweighted mean prior-season RAPM of the skaters used
  shift_f      average forward shift length (seconds)
Teams fire coaches after bad stretches, and bad stretches regress anyway. So
each change is compared to a control: teams that didn't change coaches that
season, with points % within 5 points of the firing team at the same game
number, split at that same game.

Output: results/coaching_changes.csv; prints the average change vs. control.
"""
import numpy as np
import pandas as pd

from common import COACHES, RESULTS, SHIFTS, SHOTS, STINTS, connect, create_positions

METRICS = ["pts_pct", "xgf_pct", "tilt", "shift_f"]
MIN_GAMES = 10

con = connect()
create_positions(con)
rapm = pd.read_csv(RESULTS / "rapm_5v5.csv")
rapm["season"] = rapm.season // 10000 + 1  # prior season's rating
con.register("rapm", rapm[["season", "player_id", "total"]])
con.register("coaches", pd.read_csv(COACHES).assign(coach=lambda d: d.coach.replace("", np.nan))
             .assign(coach=lambda d: d.groupby(["season", "team"]).coach.ffill()))

# One row per team-game: points, 5v5 xG, shift length, and player TOI for the tilt.
games = con.sql(f"""
WITH g AS (
    SELECT season, GameID, any_value(home) AS home, any_value(away) AS away,
           any_value(homeTeamWon) AS home_won, max(period) > 3 AS extra
    FROM '{SHOTS}' WHERE isPlayoffGame = 0 GROUP BY ALL
),
tg AS (
    SELECT season, GameID, home AS team, CASE WHEN home_won = 1 THEN 2 WHEN extra THEN 1 ELSE 0 END AS pts FROM g
    UNION ALL
    SELECT season, GameID, away, CASE WHEN home_won = 0 THEN 2 WHEN extra THEN 1 ELSE 0 END FROM g
),
xg AS (
    SELECT s.GameID, side.team, sum(s.xGoal) FILTER (WHERE s.team = side.team) AS xgf,
           sum(s.xGoal) FILTER (WHERE s.team <> side.team) AS xga
    FROM '{SHOTS}' s, LATERAL (SELECT s.home AS team UNION ALL SELECT s.away) side
    WHERE s.is_5v5 GROUP BY ALL
),
sf AS (
    SELECT GameID, team, avg(duration_s) AS shift_f
    FROM '{SHIFTS}' JOIN pos USING (player_id) WHERE pos = 'F' AND duration_s > 0 GROUP BY ALL
)
SELECT tg.*, c.coach, xg.xgf, xg.xga, sf.shift_f,
       row_number() OVER (PARTITION BY tg.season, tg.team ORDER BY tg.GameID) AS game_no
FROM tg JOIN coaches c USING (season, GameID, team)
LEFT JOIN xg USING (GameID, team) LEFT JOIN sf USING (GameID, team)
""").df()

toi = con.sql(f"""
SELECT g.GameID, side.team, side.player_id::BIGINT AS player_id, sum(s.seconds) AS secs
FROM '{STINTS}' s JOIN (SELECT DISTINCT GameID, home, away FROM '{SHOTS}') g USING (GameID),
LATERAL (SELECT g.home AS team, unnest(string_split(s.home_ids, ' ')) AS player_id
         UNION ALL SELECT g.away, unnest(string_split(s.away_ids, ' '))) side
WHERE NOT s.playoffs GROUP BY ALL
""").df()
toi = toi.merge(games[["GameID", "team", "season", "game_no"]]).merge(rapm, how="left")


def summarize(season, team, split):
    """Metric differences (after minus before) for one team-season split at game `split`."""
    g = games[(games.season == season) & (games.team == team)]
    t = toi[(toi.season == season) & (toi.team == team) & toi.total.notna()]
    out = {}
    for name, mask_g, mask_t in [("before", g.game_no <= split, t.game_no <= split),
                                 ("after", g.game_no > split, t.game_no > split)]:
        gg, tt = g[mask_g], t[mask_t].groupby("player_id").agg(secs=("secs", "sum"), r=("total", "first"))
        out[name] = {
            "pts_pct": gg.pts.sum() / (2 * len(gg)),
            "xgf_pct": gg.xgf.sum() / (gg.xgf.sum() + gg.xga.sum()),
            "tilt": np.average(tt.r, weights=tt.secs) - tt.r.mean(),
            "shift_f": gg.shift_f.mean(),
        }
    return {m: out["after"][m] - out["before"][m] for m in METRICS}, out["before"]["pts_pct"]


first = games[games.game_no == 1][["season", "team", "coach"]].rename(columns={"coach": "first_coach"})
g = games.merge(first)
switch = (g[g.coach != g.first_coach].groupby(["season", "team"]).game_no.min() - 1).rename("split").reset_index()
n_games = games.groupby(["season", "team"]).game_no.max().rename("n").reset_index()
seasons = set(toi.season.dropna()) - {toi.season.min()}  # need stints, and a prior season for RAPM
switch = switch.merge(n_games).query(f"split >= {MIN_GAMES} and n - split >= {MIN_GAMES} and season in @seasons")
changed = set(zip(g[g.coach != g.first_coach].season, g[g.coach != g.first_coach].team))

rows = []
for s in switch.itertuples():
    diff, pre = summarize(s.season, s.team, s.split)
    controls = []
    for team in games[games.season == s.season].team.unique():
        if (s.season, team) in changed:
            continue
        cdiff, cpre = summarize(s.season, team, s.split)
        if abs(cpre - pre) <= 0.05:
            controls.append(cdiff)
    if controls:
        ctrl = pd.DataFrame(controls).mean()
        rows.append({"season": s.season, "team": s.team, "split_game": s.split, "pre_pts_pct": round(pre, 3),
                     "n_controls": len(controls),
                     **{f"{m}_change": diff[m] for m in METRICS}, **{f"{m}_vs_control": diff[m] - ctrl[m] for m in METRICS}})

res = pd.DataFrame(rows).round(4)
res.to_csv(RESULTS / "coaching_changes.csv", index=False)
print(f"{len(res)} mid-season coaching changes (2011-12 to 2024-25), avg pre-change points % {res.pre_pts_pct.mean():.3f}")
for m in METRICS:
    raw, vs = res[f"{m}_change"], res[f"{m}_vs_control"]
    print(f"  {m:8s} raw change {raw.mean():+.4f}   vs control {vs.mean():+.4f} "
          f"(SE {vs.std() / np.sqrt(len(vs)):.4f}, {100 * (vs > 0).mean():.0f}% of teams up)")
