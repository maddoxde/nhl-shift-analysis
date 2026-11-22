"""MoneyPuck shot CSVs -> data/shots.parquet (2010-11 onward).

Adds the NHL GameID, maps MoneyPuck's team codes to the NHL's (older files use
L.A, N.J, S.J, T.B, and ARI for Phoenix-era games), and flags 5v5 shots with
both goalies in net. Keeps every original MoneyPuck column.
"""
from common import DATA, SHOTS, connect


def team(col):
    return f"""CASE WHEN {col} = 'ARI' AND season <= 2013 THEN 'PHX'
        WHEN {col} = 'L.A' THEN 'LAK' WHEN {col} = 'N.J' THEN 'NJD'
        WHEN {col} = 'S.J' THEN 'SJS' WHEN {col} = 'T.B' THEN 'TBL' ELSE {col} END"""


connect().execute(f"""
COPY (
    SELECT season * 1000000 + game_id AS GameID,
           {team('teamCode')} AS team, {team('homeTeamCode')} AS home, {team('awayTeamCode')} AS away,
           homeSkatersOnIce = 5 AND awaySkatersOnIce = 5
             AND homeEmptyNet = 0 AND awayEmptyNet = 0 AS is_5v5,
           * EXCLUDE (teamCode, homeTeamCode, awayTeamCode)
    FROM read_csv('{DATA}/shots_20*.csv', union_by_name=true, sample_size=-1)
    WHERE season >= 2010
) TO '{SHOTS}'
""")
