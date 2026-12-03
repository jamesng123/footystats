# footystats

Project looking at football data

This is more of an extension of the code found in this repository -> https://github.com/parth1902/Scrape-FBref-data

## Transfer impact predictor (`footy` package)

A personal tool for answering "would Player X improve Team Y?". A player is a
bundle of per-game stats, a team is a bundle of players, and both are
adjusted for opponent and league strength so a player can be moved between
clubs and divisions on a fair footing.

This package covers **stage 1 (data)** and **stage 2 (strength adjustment)**.
Stages 3 to 5 (team model from the XI, Monte Carlo season simulation,
backtest on historical transfers) build on the tables produced here.

### Quick start

```bash
pip install -e ".[dev]"
footy all            # download, build tables, run Elo, adjust player stats (~1 min, cached after)
footy player Watkins --season 2025-26
pytest
```

Everything lands in `data/processed/` (parquet and csv). Downloads are cached in
`data/cache/`, so re-runs don't hit any site again.

### Data (stage 1)

| Table | What | Source | Coverage |
|---|---|---|---|
| `matches` | every league result | openfootball (football.json and text files), engsoccerdata as backup, FPL fixtures to fill the current PL season | Premier League, Championship, League One, League Two, 2000-01 to now |
| `player_games` | one row per player per PL fixture: minutes, goals, assists, xG/xA (from 2022-23), ICT, bps, defensive stats | vaastav/Fantasy-Premier-League | PL, 2016-17 to now |
| `players` | position and names per season, keyed by FPL's persistent `player_code` | same | same |
| `transfers` | moves in and out of PL and Championship clubs, with fees | ewenme/transfers (Transfermarkt) | to summer 2022 |
| `fpl_moves` | club changes between PL clubs seen in FPL data | derived | 2016-17 to now |
| `match_context` | referee, shots, corners, cards, odds | football-data.co.uk | only built when that site is reachable |

Club names are unified by `footy.teams.canonical`.

**What's missing and why.** FBref, Transfermarkt and football-data.co.uk
couldn't be reached from the sandbox this was built in, so the GitHub-hosted
mirrors above are used. That leaves two gaps:

1. **Championship player stats.** No open per-game source was reachable. The
   pipeline is built so a new source (e.g. FBref match logs via `soccerdata`)
   only needs to produce the same `player_games` columns with `league="ENG2"`.
   Everything downstream already handles it. FBref also stopped carrying Opta
   advanced stats in January 2026, so for Championship players expect basic
   stats (goals, assists, minutes, cards, shots) only.
2. **Transfers after summer 2022.** PL-to-PL moves after that are in `fpl_moves`;
   moves from the Championship or abroad need Transfermarkt.

### Strength adjustment (stage 2)

### Elo across four divisions (`footy.ratings`)

Every club gets an Elo rating on a single scale across the Premier League,
Championship, League One and League Two (all four tiers so that promotions
and relegations tie the scale together). Settings: K = 15, home advantage
50 points (0 behind closed doors in 2020-21), 20% pull to the division mean each
summer, margin-of-victory weighting.

Free-running Elo learns the gap between divisions very slowly, because no league
games are played across divisions. So the gap is a fitted parameter: each
division's mean is pinned at the end of every season and the gaps are chosen
to best predict results (mostly the promoted and relegated clubs' games).

* Fitted gaps: Premier League 165 points above the Championship in 2015-16,
  widening by about 3 points a season (about 190 now); Championship 115
  above League One; League One 70 above League Two.
* An average PL side at a neutral ground would be expected to take about 74%
  of the points against an average Championship side.
* Brier score 0.1671 on 2004-05 onwards, against 0.1791 for always predicting
  the average result.

### Opponent adjustment (`footy.adjust.opponent`)

For each stat and position, a Poisson model with a player-season effect
measures how the same player's output moves with opponent strength and venue.
Per 100 Elo points of opponent strength (about the gap from a mid-table side to
a top-four one):

* goals, xG, assists, threat and creativity for attackers drop by roughly 12 to 18%
* goals conceded rise by about 29%, xG conceded by 23%, and goalkeeper saves by 16%
* playing at home adds about 19% to attacking output

Each game's stats are then rescaled to an average Premier League opponent at a
neutral ground (`*_adj` columns). `player_stints` has raw, adjusted and shrunk
per-90 rates per player, club and season. The shrunk rate starts from 900
minutes of the position average, so small samples aren't over-trusted.

### League translation (`footy.adjust.league`)

Because Elo puts both divisions on one scale, the same opponent model
translates Championship numbers to the Premier League. At the current gap
(about 173 points in the last full season), multiply a Championship rate by
about **0.72** for goals, assists and threat from midfielders and forwards,
about **0.80** for defenders' goals, and **1.6** for goals conceded
(`league_translation.csv`, with 95% ranges).

**Check against reality (`promoted_check.csv`).** Over 78 promoted clubs, raw
goals per game fell to 0.63x and goals conceded rose to 1.74x after going up.
After opponent adjustment, and compared with Championship clubs that had
similar seasons but didn't go up (to strip out regression to the mean), promoted
clubs scored 0.97x and conceded 1.01x what the model expected. The translation
holds at team level. When Championship player games are added, `mover_study`
runs the same check on individual players.

**Team-context effect (`mover_study.csv`).** Comparing players who switched PL
clubs with players who stayed, after opponent adjustment: moving to a club at
least 50 Elo points weaker cut assists by about 16% and creativity by 12%, and
moving 50+ points up raised assists by about 28% and cut goals conceded by about
23%. Samples are small (38 moves down, 87 up). This is the effect of the team
around the player, which is what the stage 3 team model needs to capture.

### Layout

```
src/footy/
  config.py            leagues, seasons, paths
  teams.py             club name unification
  sources/             one module per data source (all cached and rate limited)
  pipeline.py          stage 1: build processed tables
  ratings/elo.py       Elo with pinned division gaps, tuning helpers
  ratings/build.py     run and save ratings
  adjust/opponent.py   opponent and venue model (Poisson with fixed effects)
  adjust/seasons.py    per-player-stint summaries and shrinkage
  adjust/league.py     league translation, promoted-club check, mover study
  adjust/build.py      run and save stage 2b
  cli.py               `footy` command
tests/
```

### Notes for later stages

* The FBref match files already in `data/<season>/` (other European leagues,
  2017-18 to 2021-22, with xG, pressures and shot-creating actions) can feed
  `player_games` for players signed from abroad. They don't cover the
  Championship.

* **Backtests must not look ahead.** The division gaps and opponent effects are
  fitted on all seasons. For stage 5, refit them on data up to each freeze date
  (`fit_league_gaps(matches[matches.date < freeze], ...)` and `OpponentModel.fit`
  on games before the freeze).
* Ratings for the current season stop at the latest result in the sources
  (openfootball's Championship file lags FPL by a few weeks).
* Context factors (rest days, travel, referee, weather) attach naturally to
  `matches` by `match_id`, and `match_context` already has referees once
  football-data.co.uk is reachable.
