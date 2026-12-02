"""Who wins 5v5 shots as skaters tire, from MoneyPuck's time-on-ice fields.

Each 5v5 shot counts as xG *for* the shooting team at its skaters' average time
on ice, and xG *against* the defending team at theirs. Comparing both teams at
the same moment means no ice-time denominator is needed.

Outputs: results/fatigue_curve.csv, charts/fatigue_curve.png, charts/rest_difference.png
"""
from common import FOR, INK, INK2, RESULTS, SHOTS, chart, connect, save

SOURCE = "Data: MoneyPuck.com · 5v5, 2010-11 to 2025-26"

con = connect()
con.execute(f"""
CREATE TEMP TABLE t AS
WITH s AS (
    SELECT * FROM '{SHOTS}'
    WHERE is_5v5 AND (isPlayoffGame = 1 OR period <= 4) AND shooterTimeOnIce BETWEEN 1 AND 300
      AND shootingTeamMinTimeOnIce < 999 AND defendingTeamMinTimeOnIce < 999
)
SELECT xGoal AS xg, 1 AS is_for, shootingTeamAverageTimeOnIce AS toi, defendingTeamAverageTimeOnIce AS opp_toi FROM s
UNION ALL
SELECT xGoal, 0, defendingTeamAverageTimeOnIce, shootingTeamAverageTimeOnIce FROM s
""")

# xG share by whole second of average time on ice, smoothed over 5 seconds.
curve = con.sql("""
SELECT floor(toi)::INT AS sec, sum(xg * is_for) AS xgf, sum(xg) AS xg, count(*) AS n
FROM t WHERE toi < 90 GROUP BY 1 ORDER BY 1
""").df()
roll = curve[["xgf", "xg"]].rolling(5, center=True, min_periods=1).sum()
curve["share"] = (100 * roll.xgf / roll.xg).round(2)
curve[["sec", "share", "n"]].to_csv(RESULTS / "fatigue_curve.csv", index=False)

even = curve.sec[curve.share < 50].iloc[0]
fig, ax = chart("5v5 expected-goal share by shift length",
                "Share of 5v5 expected goals won, by how long a team's skaters have been on the ice (average)",
                "Average seconds into shift", SOURCE)
ax.plot(curve.sec, curve.share, color=FOR, linewidth=2.5)
ax.axhline(50, color=INK2, linewidth=1, linestyle=(0, (4, 3)))
ax.annotate(f"Break-even ≈ {even}s", (even, 50), xytext=(even + 10, 62), color=INK, fontsize=10,
            arrowprops=dict(arrowstyle="-", color=INK2, linewidth=1))
ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
ax.set_ylim(15, 70)
save(fig, "fatigue_curve.png")

rest = con.sql("""
SELECT greatest(least(round((toi - opp_toi) / 5) * 5, 50), -50) AS diff, 100 * sum(xg * is_for) / sum(xg) AS share
FROM t GROUP BY 1 ORDER BY 1
""").df()
fig, ax = chart("5v5 expected-goal share by difference in shift length",
                "Share of 5v5 expected goals won, by difference in average time on ice vs. the opponent",
                "Own average time on ice minus opponent's (seconds)", SOURCE)
ax.plot(rest["diff"], rest.share, color=FOR, linewidth=2.5, marker="o", markersize=6,
        markeredgecolor="white", markeredgewidth=1.5)
ax.axhline(50, color=INK2, linewidth=1, linestyle=(0, (4, 3)))
ax.text(-48, 22, "← shorter shifts", color=INK2, fontsize=9.5)
ax.text(48, 22, "longer shifts →", color=INK2, fontsize=9.5, ha="right")
ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
ax.set_ylim(10, 90)
save(fig, "rest_difference.png")
