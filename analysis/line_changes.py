"""xG for and against a team from 30s before to 30s after it changes skaters.

Uses 5v5 changes (5 skaters a side and both goalies in, before and after) in
periods 1-3, at least 30s from either end of the period. Rate at second k =
xG of 5v5 shots k seconds from a change / number of changes, per 60 minutes,
smoothed over 3 seconds. A "line" change brings on 3+ skaters at once.

Outputs: results/change_window.csv, charts/before_after_change.png
"""
import pandas as pd

from common import AGAINST, CHANGES, FOR, INK, INK2, RESULTS, SEGMENTS, SHOTS, chart, connect, save

con = connect()
con.execute(f"""
CREATE TEMP TABLE ch AS
WITH five AS (
    SELECT GameID, t0, t1 FROM '{SEGMENTS}'
    WHERE len(home_sk) = 5 AND len(away_sk) = 5 AND home_g = 1 AND away_g = 1
)
SELECT c.GameID, c.team, c.t, c.on_the_fly, c.n_on >= 3 AS line
FROM '{CHANGES}' c
JOIN five b ON b.GameID = c.GameID AND b.t1 = c.t
JOIN five a ON a.GameID = c.GameID AND a.t0 = c.t
WHERE c.t < 3600 AND c.t % 1200 BETWEEN 30 AND 1170
""")
w = con.sql(f"""
WITH n AS (SELECT on_the_fly, line, count(*) AS changes FROM ch GROUP BY ALL)
SELECT ch.on_the_fly, ch.line, s.time - ch.t AS rel, any_value(n.changes) AS changes,
       sum(s.xGoal) FILTER (WHERE s.team = ch.team) * 3600 / any_value(n.changes) AS xgf60,
       sum(s.xGoal) FILTER (WHERE s.team <> ch.team) * 3600 / any_value(n.changes) AS xga60
FROM ch JOIN '{SHOTS}' s ON s.GameID = ch.GameID AND s.is_5v5 AND s.time BETWEEN ch.t - 30 AND ch.t + 30
JOIN n USING (on_the_fly, line)
GROUP BY ALL ORDER BY ALL
""").df().fillna(0)
smooth = lambda g: g.assign(**g[["xgf60", "xga60"]].rolling(3, center=True, min_periods=1).mean().round(3))
w = pd.concat(smooth(g) for _, g in w.groupby(["on_the_fly", "line"]))
w.to_csv(RESULTS / "change_window.csv", index=False)

x = w[w.on_the_fly & w.line].set_index("rel")
fig, ax = chart("5v5 expected goals before and after a line change",
                f"xG for and against the changing team, per 60 minutes, around {x.changes.iloc[0]:,} line changes",
                "Seconds relative to an on-the-fly line change (3+ skaters)",
                "Data: NHL shift charts, MoneyPuck.com xG · 5v5, 2010-11 to 2024-25",
                ylabel="5v5 expected goals per 60")
ax.axvspan(-30, 0, color="#f0efec", zorder=0)
ax.plot(x.index, x.xgf60, color=FOR, linewidth=2.5)
ax.plot(x.index, x.xga60, color=AGAINST, linewidth=2.5)
ax.axvline(0, color=INK2, linewidth=1, linestyle=(0, (4, 3)))
ax.text(30.5, x.xgf60.iloc[-1], "xG for", color=INK, va="center", fontsize=10)
ax.text(30.5, x.xga60.iloc[-1] - 0.08, "xG against", color=INK, va="center", fontsize=10)
ax.text(-29, 3.05, "OLD LINE", color=INK2, fontsize=9, fontweight="bold")
ax.text(1, 3.05, "NEW LINE", color=INK2, fontsize=9, fontweight="bold")
ax.set_xlim(-30, 35)
ax.set_ylim(0, 3.2)
save(fig, "before_after_change.png")
