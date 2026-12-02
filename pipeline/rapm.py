"""5v5 xG RAPM per regular season -> results/rapm_5v5.csv.

Each stint gives two rows, one per attacking team; target = attacking team's xG
per 60. Columns: every skater as an attacker, every skater as a defender, plus
controls for home ice, score state, how the stint started (offensive, neutral
or defensive zone faceoff vs. on the fly) and each team's schedule fatigue
(back-to-back, time zones crossed, games in the last week, overtime last game,
pace of the last game). Weighted ridge regression, weights = stint length.

The fatigue controls make this a fatigue-aware RAPM: player ratings are net of
schedule spots, and the fatigue effects are estimated net of who was on the ice.

  off   = xG for per 60 added as an attacker (higher is better)
  def   = xG against per 60 prevented as a defender (higher is better)
  total = off + def

Usage:
  python3 -m pipeline.rapm        # fit every season
  python3 -m pipeline.rapm --cv   # choose the ridge penalty on 2022-23
"""
import sys

import numpy as np
import pandas as pd
import scipy.sparse as sp
from sklearn.linear_model import Ridge

from common import DATA, RESULTS, SHIFTS, SHOTS, STINTS, connect

ALPHA = 2000  # cross-validation: 500-8000 are essentially tied
SCORES = [-2, -1, 1, 2]  # tied is the baseline
STARTS = ["O", "N", "D"]  # attacking team's zone; on the fly is the baseline
FLIP = {"O": "D", "D": "O", "N": "N", "fly": "fly"}
CONTEXT = ["b2b", "tz_shift", "games7", "prev_ot", "prev_pace"]  # prev_pace in units of 10 shots

CONTROL_NAMES = (["home"] + [f"score{s:+d}" for s in SCORES] + [f"start_{z}" for z in STARTS]
                 + [f"att_{c}" for c in CONTEXT] + [f"def_{c}" for c in CONTEXT])

con = connect()


def load(season):
    ctx = ", ".join(f"h.{c}::DOUBLE AS home_{c}, a.{c}::DOUBLE AS away_{c}" for c in CONTEXT)
    df = con.sql(f"""
        SELECT s.GameID, score_home, start, home_ids, away_ids, seconds, xg_home, xg_away, {ctx}
        FROM '{STINTS}' s
        JOIN (SELECT DISTINCT GameID, home, away FROM '{SHOTS}') g USING (GameID)
        JOIN (SELECT * REPLACE (prev_pace / 10 AS prev_pace) FROM '{DATA}/team_context.parquet') h
          ON h.GameID = s.GameID AND h.team = g.home
        JOIN (SELECT * REPLACE (prev_pace / 10 AS prev_pace) FROM '{DATA}/team_context.parquet') a
          ON a.GameID = s.GameID AND a.team = g.away
        WHERE s.Season = {season} AND NOT s.playoffs
    """).df()
    df["home"] = df.home_ids.str.split().map(lambda ids: [int(i) for i in ids])
    df["away"] = df.away_ids.str.split().map(lambda ids: [int(i) for i in ids])
    return df


def design(df, players):
    """Rows 0..n-1: home attacking. Rows n..2n-1: away attacking."""
    n, p = len(df), len(players)
    pos = pd.Index(players)
    H = pos.get_indexer(np.concatenate(df.home.values)).reshape(n, 5)
    A = pos.get_indexer(np.concatenate(df.away.values)).reshape(n, 5)
    cols = np.hstack([np.vstack([H, A]), np.vstack([A, H]) + p]).ravel()
    X = sp.csr_matrix((np.ones(len(cols)), (np.repeat(np.arange(2 * n), 10), cols)), shape=(2 * n, 2 * p))

    is_home = np.r_[np.ones(n), np.zeros(n)]
    score = np.r_[df.score_home, -df.score_home]
    start = np.r_[df.start, df.start.map(FLIP)]
    att = {c: np.r_[df[f"home_{c}"], df[f"away_{c}"]] for c in CONTEXT}
    dfn = {c: np.r_[df[f"away_{c}"], df[f"home_{c}"]] for c in CONTEXT}
    controls = np.column_stack([is_home] + [score == s for s in SCORES] + [start == z for z in STARTS]
                               + [att[c] for c in CONTEXT] + [dfn[c] for c in CONTEXT])
    X = sp.hstack([X, sp.csr_matrix(controls.astype(float))]).tocsr()

    secs = np.r_[df.seconds, df.seconds].astype(float)
    xg = np.r_[df.xg_home, df.xg_away]
    return X, xg / secs * 3600, secs, xg


def fit(X, y, secs, alpha=ALPHA):
    return Ridge(alpha=alpha, solver="sparse_cg", max_iter=5000, tol=1e-6).fit(X, y, sample_weight=secs / 60)


def players_in(df):
    return sorted(set(np.concatenate(df.home.values)) | set(np.concatenate(df.away.values)))


def cv(season=20222023, alphas=(500, 2000, 8000, 32000), folds=5):
    df = load(season)
    players = players_in(df)
    fold = df.GameID.map(lambda g: hash(g) % folds).values
    for a in alphas:
        sse = 0.0
        for k in range(folds):
            Xtr, ytr, wtr, _ = design(df[fold != k], players)
            Xte, _, wte, xgte = design(df[fold == k], players)
            sse += ((fit(Xtr, ytr, wtr, a).predict(Xte) * wte / 3600 - xgte) ** 2).sum()
        print(f"alpha {a}: held-out SSE {sse:.2f}")


def run():
    names = dict(con.sql(f"SELECT player_id, any_value(player) FROM '{SHIFTS}' GROUP BY 1").fetchall())
    seasons = [s for (s,) in con.sql(f"SELECT DISTINCT Season FROM '{STINTS}' ORDER BY 1").fetchall()]
    out, effects = [], []
    for season in seasons:
        df = load(season)
        players = players_in(df)
        p = len(players)
        X, y, secs, _ = design(df, players)
        coef = fit(X, y, secs).coef_
        on_ice = np.concatenate([np.concatenate(df.home.values), np.concatenate(df.away.values)])
        toi = pd.Series(np.tile(np.repeat(df.seconds.values, 5), 2)).groupby(on_ice).sum() / 60
        res = pd.DataFrame({"season": season, "player_id": players, "player": [names.get(i, "") for i in players],
                            "toi_5v5_min": toi[players].round(1).values, "off": coef[:p], "def": -coef[p:2 * p]})
        res["total"] = res["off"] + res["def"]
        out.append(res)
        effects.append(dict(zip(CONTROL_NAMES, coef[2 * p:]), season=season))
        print(season, flush=True)
    RESULTS.mkdir(exist_ok=True)
    pd.concat(out).round(4).to_csv(RESULTS / "rapm_5v5.csv", index=False)
    eff = pd.DataFrame(effects).set_index("season")
    eff.round(4).to_csv(RESULTS / "rapm_context_effects.csv")
    summary = pd.DataFrame({"mean": eff.mean(), "se": eff.std() / np.sqrt(len(eff))})
    print("Control effects on the attacking team's xG per 60 (mean over seasons, SE across seasons):")
    print(summary.round(3).to_string())


if __name__ == "__main__":
    cv() if "--cv" in sys.argv else run()
