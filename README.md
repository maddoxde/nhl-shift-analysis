# NHL Shift Analysis

What happens over the life of an NHL shift, built from NHL shift charts (16M shifts, 2010-11 to 2025-26) joined to play-by-play and MoneyPuck expected goals (xG). All results are 5-on-5.

## Findings

- **Shifts turn around 35 seconds.** A team wins ~58% of xG when its skaters are 10-20s into a shift, 50% at ~35s and ~30% at 60s. The drop has steepened since 2010.
- **Tired lines get pinned, fresh lines push back.** In the 20s before an on-the-fly line change, chances against rise ~70%; the new line then out-chances the opponent.
- **It's fatigue, not just bad situations.** After an icing a team can't change, so shift length is forced. Trapped units out 50s+ win 16% of xG in the next 30s vs. 33-35% for units out under 20s, with no meaningful difference in player quality.
- **Leaning on your best players wins.** Teams that give more 5v5 ice time to their top 6 forwards and top 4 defensemen earn more points, after controlling for roster talent and roster churn (a proxy for injuries). Average shift length doesn't matter.
- **New coaches don't change much.** After 54 mid-season coaching changes, teams improve ~3 points % more than similar teams that kept their coach (borderline significant), but ice-time allocation and shift length don't measurably change.

Charts are in `charts/`, tables in `results/`, and `viz/life_of_a_shift.html` is an interactive version.

## Layout

```
pipeline/   data prep: clean play-by-play and MoneyPuck shots, scrape shift charts and coaches,
            build on-ice segments, fit RAPM (player impact on xG, adjusted for teammates,
            opponents, score and zone starts)
analysis/   one script per question: fatigue, line_changes, icing_trap, team_profiles, coaching_changes
results/    output tables (rapm_5v5.csv has every player-season)
charts/     output charts
viz/        interactive page (built from results/)
```

## Running it

Data isn't included. Put `NHL_EventData.csv` (NHL play-by-play with on-ice players) and MoneyPuck's shot files (`shots_2010.csv` ... `shots_2021-2025.csv`, from [moneypuck.com/data.htm](https://moneypuck.com/data.htm)) in `data/`, then run from the repo root:

```
pip install duckdb pandas numpy scipy scikit-learn matplotlib
python3 -m pipeline.clean_events
python3 -m pipeline.clean_shots
python3 -m pipeline.scrape_shifts && python3 -m pipeline.scrape_shifts --combine   # ~6 hours
python3 -m pipeline.scrape_coaches
python3 -m pipeline.build_segments
python3 -m pipeline.rapm
python3 -m analysis.<name>
python3 -m viz.build_page
```

xG data from [MoneyPuck.com](https://moneypuck.com); shift charts and coaches from the NHL's public API.
