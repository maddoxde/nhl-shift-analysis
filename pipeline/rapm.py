"""5v5 xG RAPM per regular season -> results/rapm_5v5.csv.

Each stint gives two rows, one per attacking team; target = attacking team's xG
per 60. Columns: every skater as an attacker, every skater as a defender, plus
controls for home ice, score state and how the stint started (offensive,
neutral or defensive zone faceoff vs. on the fly). Weighted ridge regression,
weights = stint length.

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

from common import RESULTS, SHIFTS, STINTS, connect

ALPHA = 2000  # cross-validation: 500-8000 are essentially tied
SCORES = [-2, -1, 1, 2]  # tied is the baseline
STARTS = ["O", "N", "D"]  # attacking team's zone; on the fly is the baseline
FLIP = {"O": "D", "D": "O", "N": "N", "fly": "fly"}

con = connect()


def load(season):
    df = con.sql(f"""
        SELECT GameID, score_home, start, home_ids, away_ids, seconds, xg_home, xg_away
        FROM '{STINTS}' WHERE Season = {season} AND NOT playoffs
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
    controls = np.column_stack([is_home] + [score == s for s in SCORES] + [start == z for z in STARTS])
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
    out = []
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
        controls = dict(zip(["home"] + [f"score{s:+d}" for s in SCORES] + [f"start_{z}" for z in STARTS], coef[2 * p:]))
        print(season, {k: round(v, 2) for k, v in controls.items()}, flush=True)
    RESULTS.mkdir(exist_ok=True)
    pd.concat(out).round(4).to_csv(RESULTS / "rapm_5v5.csv", index=False)


if __name__ == "__main__":
    cv() if "--cv" in sys.argv else run()
