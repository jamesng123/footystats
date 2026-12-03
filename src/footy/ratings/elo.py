"""Stage 2a: Elo ratings for every club on one scale across both leagues.

There are no league games between Premier League and Championship sides, so
the gap between the leagues is learned through the clubs that move: promoted
clubs carry their rating up, and if they then lose more than expected, points
flow out of them (and into the Premier League pool), and relegated clubs do
the reverse. A few seasons of warm-up (results start in 2010-11) let that
gap settle before 2016-17, when player data starts.

Each match updates both teams by
    K * G(goal difference) * (actual - expected)
where expected = 1 / (1 + 10 ** (-(home - away + home_adv) / 400)).
Between seasons every rating is pulled part of the way back to the mean of
the league that club played in, so ratings don't drift on stale form.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class EloConfig:
    k: float = 15.0
    home_adv: float = 50.0
    # Matches played behind closed doors (Covid) had almost no home advantage.
    home_adv_closed: float = 0.0
    closed_doors: tuple[str, str] = ("2020-06-01", "2021-05-31")
    season_regression: float = 0.2  # share of the gap to league mean removed each summer
    # Starting points for the first season only; after a few seasons of
    # promotions and relegations the gaps are learned from results.
    initial: dict[str, float] = field(default_factory=lambda: {
        "ENG1": 1600.0, "ENG2": 1450.0, "ENG3": 1300.0, "ENG4": 1150.0})
    newcomer_offset: float = -50.0  # clubs arriving from below start this far under league mean
    goal_diff_weighting: bool = True
    # Clubs that just changed division update faster for their first games
    # there. This is how the gap between divisions gets learned quickly.
    mover_k_mult: float = 1.0
    mover_games: int = 10
    # If set, each division's average rating is pinned to this value at the
    # end of every season (plus ``league_trend`` points per season after
    # 2015-16). Free-running Elo learns the gap between divisions only very
    # slowly, so we treat the gaps as parameters and fit them to how promoted
    # and relegated clubs actually do (see ``fit_league_gaps``).
    league_mean: dict[str, float] | None = None
    league_trend: dict[str, float] = field(default_factory=dict)


def expected_score(diff: np.ndarray | float, home_adv: float = 0.0) -> np.ndarray | float:
    """Expected score (win=1, draw=0.5) for the side that is ``diff`` points stronger."""
    return 1.0 / (1.0 + 10 ** (-(np.asarray(diff) + home_adv) / 400.0))


def goal_multiplier(goal_diff: int) -> float:
    """World Football Elo margin-of-victory weighting."""
    gd = abs(goal_diff)
    if gd <= 1:
        return 1.0
    if gd == 2:
        return 1.5
    return (11 + gd) / 8


@dataclass
class EloResult:
    matches: pd.DataFrame  # input matches plus pre-match ratings and expectations
    ratings: pd.DataFrame  # team, date, league, season, rating (after each match)
    final: dict[str, float]

    def rating_on(self, team: str, when) -> float:
        """A team's rating going into ``when`` (latest rating strictly before)."""
        r = self.ratings
        rows = r[(r["team"] == team) & (r["date"] < pd.Timestamp(when))]
        if rows.empty:
            raise KeyError(f"no rating for {team} before {when}")
        return float(rows["rating"].iloc[-1])

    def league_means(self) -> pd.DataFrame:
        """Average pre-match rating of each league's teams, per season."""
        m = self.matches
        long = pd.concat([
            m[["season", "league", "home", "home_elo"]].set_axis(["season", "league", "team", "elo"], axis=1),
            m[["season", "league", "away", "away_elo"]].set_axis(["season", "league", "team", "elo"], axis=1),
        ])
        per_team = long.groupby(["season", "league", "team"])["elo"].mean()
        return per_team.groupby(["season", "league"]).mean().unstack("league")


def run_elo(matches: pd.DataFrame, cfg: EloConfig | None = None) -> EloResult:
    """Run Elo through ``matches`` (needs league, season, date, home, away, *_goals)."""
    cfg = cfg or EloConfig()
    m = matches.sort_values(["date", "league", "home"]).reset_index(drop=True)
    ratings: dict[str, float] = {}
    team_league: dict[str, str] = {}
    games_in_league: dict[str, int] = {}
    hist_rows = []
    home_pre = np.empty(len(m))
    away_pre = np.empty(len(m))
    expected = np.empty(len(m))

    closed_from, closed_to = (pd.Timestamp(d) for d in cfg.closed_doors)
    season = None
    for i, row in enumerate(m.itertuples(index=False)):
        if row.season != season:
            if season is not None:
                _regress(ratings, team_league, cfg.season_regression)
                if cfg.league_mean:
                    _pin(ratings, team_league, cfg, season)
            season = row.season
        for team in (row.home, row.away):
            if team not in ratings:
                ratings[team] = _newcomer_rating(row.league, ratings, team_league, cfg)
                games_in_league[team] = cfg.mover_games  # no boost on first sighting
            elif team_league[team] != row.league and not row.is_playoff:
                games_in_league[team] = 0
            team_league[team] = row.league

        h, a = ratings[row.home], ratings[row.away]
        hfa = cfg.home_adv_closed if closed_from <= row.date <= closed_to else cfg.home_adv
        e = float(expected_score(h - a, hfa))
        actual = 1.0 if row.home_goals > row.away_goals else 0.5 if row.home_goals == row.away_goals else 0.0
        g = goal_multiplier(row.home_goals - row.away_goals) if cfg.goal_diff_weighting else 1.0
        # Same multiplier for both sides keeps the update zero-sum, so points a
        # promoted club loses really do flow into its new division's pool.
        mult = max(_k_mult(row.home, games_in_league, cfg), _k_mult(row.away, games_in_league, cfg))
        delta = cfg.k * g * mult * (actual - e)
        ratings[row.home] = h + delta
        ratings[row.away] = a - delta
        games_in_league[row.home] += 1
        games_in_league[row.away] += 1

        home_pre[i], away_pre[i], expected[i] = h, a, e
        hist_rows.append((row.home, row.date, row.league, row.season, ratings[row.home]))
        hist_rows.append((row.away, row.date, row.league, row.season, ratings[row.away]))

    out = m.copy()
    out["home_elo"] = home_pre
    out["away_elo"] = away_pre
    out["home_expected"] = expected
    out["home_actual"] = np.select(
        [out["home_goals"] > out["away_goals"], out["home_goals"] == out["away_goals"]], [1.0, 0.5], 0.0)
    hist = pd.DataFrame(hist_rows, columns=["team", "date", "league", "season", "rating"])
    return EloResult(out, hist, dict(ratings))


def pinned_mean(cfg: EloConfig, league: str, season: str) -> float:
    years = int(season[:4]) - 2015
    return cfg.league_mean[league] + cfg.league_trend.get(league, 0.0) * years


def _pin(ratings, team_league, cfg, season):
    """Shift each division so its mean equals the pinned value for ``season``.

    Clubs are grouped by the division they played in during ``season``; the
    promoted and relegated ones then carry their (now correctly scaled)
    rating into their new division."""
    by_league: dict[str, list[str]] = {}
    for team, lg in team_league.items():
        by_league.setdefault(lg, []).append(team)
    for lg, members in by_league.items():
        if lg not in cfg.league_mean:
            continue
        shift = pinned_mean(cfg, lg, season) - np.mean([ratings[t] for t in members])
        for t in members:
            ratings[t] += shift


def _k_mult(team, games_in_league, cfg) -> float:
    return cfg.mover_k_mult if games_in_league[team] < cfg.mover_games else 1.0


def _regress(ratings, team_league, share):
    if share <= 0:
        return
    by_league: dict[str, list[float]] = {}
    for team, lg in team_league.items():
        by_league.setdefault(lg, []).append(ratings[team])
    means = {lg: float(np.mean(v)) for lg, v in by_league.items()}
    for team, lg in team_league.items():
        ratings[team] += share * (means[lg] - ratings[team])


def _newcomer_rating(league, ratings, team_league, cfg) -> float:
    """First sighting of a club. In the opening season everyone starts at the
    league's initial value; later arrivals (promoted from League One) start a
    little below the current league mean."""
    current = [ratings[t] for t, lg in team_league.items() if lg == league]
    if len(current) < 10:  # still filling the first season
        if cfg.league_mean:
            return cfg.league_mean[league] - 15 * cfg.league_trend.get(league, 0.0)
        return cfg.initial[league]
    return float(np.mean(current)) + cfg.newcomer_offset


def brier(result: EloResult, from_season: str | None = None) -> float:
    """Mean squared error of expected score vs actual (1/0.5/0); lower is better."""
    m = result.matches
    if from_season:
        m = m[m["season"] >= from_season]
    return float(np.mean((m["home_expected"] - m["home_actual"]) ** 2))


def tune(matches: pd.DataFrame, grid: dict[str, list[float]], from_season: str) -> pd.DataFrame:
    """Grid-search EloConfig fields, scored by Brier on seasons >= from_season."""
    keys = list(grid)
    rows = []
    for values in np.array(np.meshgrid(*grid.values())).T.reshape(-1, len(keys)):
        cfg = EloConfig(**dict(zip(keys, values)))
        rows.append({**dict(zip(keys, values)), "brier": brier(run_elo(matches, cfg), from_season)})
    return pd.DataFrame(rows).sort_values("brier").reset_index(drop=True)


GAP_PARAMS = ("gap_12", "gap_23", "gap_34", "trend_12")


def config_from_gaps(gap_12: float, gap_23: float, gap_34: float, trend_12: float = 0.0,
                     **kw) -> EloConfig:
    """EloConfig with pinned division means: Championship at 1500, the Premier
    League ``gap_12`` above it (changing by ``trend_12`` per season since
    2015-16), and Leagues One and Two below."""
    return EloConfig(
        league_mean={"ENG1": 1500 + gap_12, "ENG2": 1500.0,
                     "ENG3": 1500 - gap_23, "ENG4": 1500 - gap_23 - gap_34},
        league_trend={"ENG1": trend_12}, **kw)


def fit_league_gaps(matches: pd.DataFrame, from_season: str,
                    start: dict[str, float] | None = None,
                    steps=(40.0, 20.0, 10.0, 5.0), trend_steps=(4.0, 2.0, 1.0),
                    **elo_kw) -> tuple[dict[str, float], float]:
    """Coordinate search for the division gaps (and the Premier League gap's
    trend) that minimise Brier score on seasons >= ``from_season``.

    Only matches before the last season you include are used, so to avoid
    look-ahead in a backtest pass ``matches`` already cut at the freeze date.
    """
    params = dict(start or {"gap_12": 200.0, "gap_23": 150.0, "gap_34": 100.0, "trend_12": 0.0})

    def score(p):
        return brier(run_elo(matches, config_from_gaps(**p, **elo_kw)), from_season)

    best = score(params)
    for i, step in enumerate(steps):
        improved = True
        while improved:
            improved = False
            for name in GAP_PARAMS:
                size = trend_steps[min(i, len(trend_steps) - 1)] if name == "trend_12" else step
                for sign in (1, -1):
                    trial = {**params, name: params[name] + sign * size}
                    s = score(trial)
                    if s < best - 1e-7:
                        params, best, improved = trial, s, True
                        break
    return params, best
