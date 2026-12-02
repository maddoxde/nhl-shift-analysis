# NHL Shift Analysis

What happens over the life of an NHL shift, built from NHL shift charts (16M shifts, 2010-11 to 2025-26) joined to play-by-play and MoneyPuck expected goals (xG). The shift analyses use 5-on-5 play.

## Measurements

The team’s share of 5v5 expected goals was 58% at 10 seconds of average shift time, 49% at 35 seconds and 31% at 60 seconds. The line-change charts show xG for and against in the 30 seconds on either side of a change. The icing chart groups subsequent xG by the icing team's average shift time at the faceoff.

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
python3 -m pipeline.scrape_schedule
python3 -m pipeline.team_context
python3 -m pipeline.rapm
python3 -m analysis.<name>
python3 -m viz.build_page
```

xG data from [MoneyPuck.com](https://moneypuck.com); shift charts and coaches from the NHL's public API.
