"""Icing trap: is the long-shift penalty fatigue, or just units being pinned?

After an icing, the icing team can't change and must take a faceoff in its own
zone. Shift length is forced on them, and every case starts from the same spot.
So if tired trapped units do much worse than fresh ones, that's fatigue.

For each 5v5 icing, we take the trapped unit's average time on ice at the
faceoff and count xG for and against over the next 30 seconds, cut short at the
next faceoff or end of period. unit_rapm (summed same-season RAPM of the trapped
skaters) checks that long-shift units aren't simply worse players.

Outputs: results/icing_trap.csv, charts/icing_trap.png
"""
from common import AGAINST, EVENTS, FOR, INK, INK2, RESULTS, SEGMENTS, SHIFTS, SHOTS, chart, connect, save

con = connect()
con.execute(f"""
CREATE TEMP TABLE fo AS
SELECT GameID, GameTime AS t,
       any_value(CASE WHEN Venue = 'Home' THEN Zone ELSE translate(Zone, 'OD', 'DO') END) AS home_zone
FROM '{EVENTS}' WHERE Event = 'faceoff' GROUP BY ALL;

-- The faceoff after an icing is in the icing team's zone.
CREATE TEMP TABLE icing AS
SELECT i.GameID, i.GameTime AS t, f.home_zone = 'D' AS home_iced
FROM (SELECT DISTINCT GameID, GameTime FROM '{EVENTS}' WHERE Event = 'stoppage' AND Reason = 'icing') i
JOIN fo f ON f.GameID = i.GameID AND f.t = i.GameTime
WHERE f.home_zone IN ('D', 'O') AND i.GameTime < 3600;

-- 5v5 at the faceoff, with the trapped and opposing skaters.
CREATE TEMP TABLE trap AS
SELECT i.GameID, i.t, g.home AS home_team, g.away AS away_team, i.home_iced,
       CASE WHEN i.home_iced THEN s.home_sk ELSE s.away_sk END AS trapped,
       CASE WHEN i.home_iced THEN s.away_sk ELSE s.home_sk END AS opp,
       least(30, (SELECT min(f.t) FROM fo f WHERE f.GameID = i.GameID AND f.t > i.t) - i.t,
             (i.t // 1200 + 1) * 1200 - i.t) AS window_s
FROM icing i
JOIN '{SEGMENTS}' s ON s.GameID = i.GameID AND s.t0 = i.t
JOIN (SELECT DISTINCT GameID, home, away FROM '{SHOTS}') g ON g.GameID = i.GameID
WHERE len(s.home_sk) = 5 AND len(s.away_sk) = 5 AND s.home_g = 1 AND s.away_g = 1;

-- Seconds each skater has been on the ice at the faceoff (0 = just came on).
CREATE TEMP TABLE rapm AS
SELECT (season // 10000) * 1000000 AS season_id, player_id, total FROM '{RESULTS / "rapm_5v5.csv"}';

CREATE TEMP TABLE age AS
SELECT tr.GameID, tr.t,
       avg(tr.t - sh.start_s) FILTER (WHERE list_contains(tr.trapped, sh.player_id)) AS trapped_age,
       count(*) FILTER (WHERE list_contains(tr.trapped, sh.player_id) AND sh.start_s = tr.t) AS trapped_fresh,
       avg(tr.t - sh.start_s) FILTER (WHERE list_contains(tr.opp, sh.player_id)) AS opp_age,
       sum(r.total) FILTER (WHERE list_contains(tr.trapped, sh.player_id)) AS trapped_rapm
FROM trap tr JOIN '{SHIFTS}' sh ON sh.GameID = tr.GameID AND sh.start_s <= tr.t AND sh.end_s > tr.t
LEFT JOIN rapm r ON r.player_id = sh.player_id AND r.season_id = tr.GameID // 1000000 * 1000000
GROUP BY ALL;
""")

# Keep icings where the trap held (no trapped skater changed) and add the 30s outcome.
res = con.sql(f"""
WITH outcome AS (
    SELECT tr.GameID, tr.t,
           coalesce(sum(s.xGoal) FILTER (WHERE (s.team = tr.home_team) = tr.home_iced), 0) AS xgf,
           coalesce(sum(s.xGoal) FILTER (WHERE (s.team = tr.home_team) <> tr.home_iced), 0) AS xga
    FROM trap tr LEFT JOIN '{SHOTS}' s
      ON s.GameID = tr.GameID AND s.is_5v5 AND s.time >= tr.t AND s.time < tr.t + tr.window_s
    GROUP BY ALL
)
SELECT least(floor(a.trapped_age / 10) * 10, 70)::INT AS age_bin, count(*) AS icings,
       round(avg(a.opp_age), 1) AS opp_age, round(avg(a.trapped_rapm), 3) AS unit_rapm,
       round(avg(tr.window_s), 1) AS window_s,
       round(sum(o.xgf) / sum(tr.window_s) * 3600, 2) AS xgf60,
       round(sum(o.xga) / sum(tr.window_s) * 3600, 2) AS xga60,
       round(100 * sum(o.xgf) / sum(o.xgf + o.xga), 1) AS xg_share
FROM trap tr JOIN age a USING (GameID, t) JOIN outcome o USING (GameID, t)
WHERE a.trapped_fresh = 0 AND tr.window_s > 0
GROUP BY 1 ORDER BY 1
""").df()
held = con.sql("SELECT avg((trapped_fresh = 0)::INT) FROM age").fetchone()[0]
res.to_csv(RESULTS / "icing_trap.csv", index=False)
print(f"trap held (no trapped skater changed) in {held:.1%} of 5v5 icings")
print(res.to_string(index=False))

fig, ax = chart("Trapped after an icing: tired units bleed chances",
                "5v5 xG for and against per 60 in the 30s after an icing, by how long the trapped unit had already been out",
                "Trapped unit's average seconds on ice at the faceoff",
                "Data: NHL shift charts, MoneyPuck.com xG · 5v5, 2010-11 to 2024-25",
                ylabel="xG per 60")
mid = res.age_bin + 5
ax.plot(mid, res.xga60, color=AGAINST, linewidth=2.5, marker="o", markersize=7, markeredgecolor="white")
ax.plot(mid, res.xgf60, color=FOR, linewidth=2.5, marker="o", markersize=7, markeredgecolor="white")
ax.text(mid.iloc[-1] + 2, res.xga60.iloc[-1], "xG against", color=INK, va="center", fontsize=10)
ax.text(mid.iloc[-1] + 2, res.xgf60.iloc[-1], "xG for", color=INK, va="center", fontsize=10)
ax.set_xticks(mid, [f"{b}–{b + 10}s" if b < 70 else "70s+" for b in res.age_bin])
ax.set_xlim(mid.iloc[0] - 5, mid.iloc[-1] + 12)
ax.set_ylim(0, None)
save(fig, "icing_trap.png")
