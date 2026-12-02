"""Shared paths, database connection and chart style."""
from functools import cache
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt

ROOT = Path(__file__).parent
DATA = ROOT / "data"
RESULTS = ROOT / "results"
CHARTS = ROOT / "charts"

EVENTS = DATA / "NHL_EventData_clean.parquet"  # NHL play-by-play with on-ice players
SHOTS = DATA / "shots.parquet"                  # MoneyPuck unblocked shots with xG
SHIFTS = DATA / "shifts.parquet"                # NHL shift charts
SEGMENTS = DATA / "segments.parquet"            # stretches with no one coming on or off
STINTS = DATA / "stints.parquet"                # 5v5 segments with xG, for RAPM
CHANGES = DATA / "changes.parquet"              # every moment a team changed skaters
COACHES = DATA / "coaches.csv"                  # head coach per team per game

FOR, AGAINST = "#1f57b8", "#cc2a36"
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"


@cache
def connect():
    """One DuckDB connection per process (so query results never outlive it)."""
    con = duckdb.connect()
    con.execute("SET threads=8")
    return con


def create_positions(con):
    """Temp table pos(player_id, pos): F or D, the player's usual slot in our on-ice lineups."""
    con.execute(f"""
    CREATE TEMP TABLE pos AS
    SELECT player_id, mode(p) AS pos FROM (
        SELECT unnest(string_split(trim(ids), ' '))::BIGINT AS player_id, p FROM (
            SELECT Home_Forwards_ID AS ids, 'F' AS p FROM '{EVENTS}' UNION ALL SELECT Away_Forwards_ID, 'F' FROM '{EVENTS}'
            UNION ALL SELECT Home_Defenders_ID, 'D' FROM '{EVENTS}' UNION ALL SELECT Away_Defenders_ID, 'D' FROM '{EVENTS}'
        ) WHERE ids IS NOT NULL
    ) GROUP BY 1
    """)


def chart(title, subtitle, xlabel, source, ylabel=None):
    """A figure in the project's chart style."""
    fig, ax = plt.subplots(figsize=(9, 5.5))
    fig.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK2, length=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.set_xlabel(xlabel, color=INK2)
    if ylabel:
        ax.set_ylabel(ylabel, color=INK2)
    ax.set_title(title, loc="left", color=INK, fontsize=15, fontweight="bold", pad=28)
    ax.text(0, 1.03, subtitle, transform=ax.transAxes, color=INK2, fontsize=10.5)
    fig.text(0.99, 0.01, source, ha="right", color=INK2, fontsize=8)
    return fig, ax


def save(fig, name):
    CHARTS.mkdir(exist_ok=True)
    fig.tight_layout()
    fig.savefig(CHARTS / name, dpi=200)
    plt.close(fig)
