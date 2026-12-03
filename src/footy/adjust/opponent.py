"""Stage 2b: adjust per-game player stats for opponent strength and venue.

For each stat and position we fit a Poisson pseudo-likelihood model

    E[stat in game g] = (minutes_g / 90) * exp(a_player_season
                                               + b * opp_strength_g
                                               + c * home_g)

where ``opp_strength`` is the opponent's pre-match Elo minus the average
Premier League rating that season, in units of 100 Elo points. The
player-season effect ``a`` soaks up how good the player is, so ``b`` is
learned only from how the same player's output moves against stronger and
weaker opponents. ``b`` comes out negative for attacking stats (fewer goals
against better teams) and positive for things like goals conceded.

The adjusted value of a game is the raw value scaled to what we'd expect
against an average Premier League opponent at a neutral ground:

    adjusted = raw * exp(-b * opp_strength - c * (home - 0.5))

Because Elo puts Premier League and Championship clubs on one scale, the
same adjustment translates a Championship game onto the Premier League scale
(a Championship opponent simply has a large negative ``opp_strength``).
``footy.adjust.league`` checks that against players who moved.

Poisson pseudo-likelihood is fine for non-count stats (xG, threat, bps) as
long as they're non-negative; only the mean has to be right.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

# Stats we adjust. Anything missing in a season (xG before 2022-23) is skipped
# for that season's rows only.
ADJUSTED_STATS = [
    "goals_scored", "assists", "expected_goals", "expected_assists",
    "expected_goal_involvements", "goals_conceded", "expected_goals_conceded",
    "saves", "bps", "influence", "creativity", "threat", "ict_index",
    "clearances_blocks_interceptions", "recoveries", "tackles",
    "defensive_contribution", "total_points", "bonus",
]
POSITION_GROUPS = ["GK", "DEF", "MID", "FWD"]
COVARIATES = ["opp_strength", "home"]


@dataclass
class Coef:
    stat: str
    position: str
    opp_strength: float
    home: float
    se_opp_strength: float
    se_home: float
    n_games: int
    n_groups: int

    @property
    def per_100_elo(self) -> float:
        """% change in the stat for an opponent 100 Elo points stronger."""
        return float(np.expm1(self.opp_strength) * 100)


def attach_strength(games: pd.DataFrame, match_ratings: pd.DataFrame,
                    league_strength: pd.DataFrame, reference_league: str = "ENG1") -> pd.DataFrame:
    """Add pre-match Elo for team and opponent, and opponent strength relative
    to the average club in ``reference_league`` that season."""
    mr = match_ratings.set_index("match_id")[["home_elo", "away_elo"]]
    g = games.join(mr, on="match_id")
    g["team_elo"] = np.where(g["was_home"], g["home_elo"], g["away_elo"])
    g["opp_elo"] = np.where(g["was_home"], g["away_elo"], g["home_elo"])
    ref = league_strength.set_index("season")[reference_league]
    g["ref_elo"] = g["season"].map(ref)
    g["opp_strength"] = (g["opp_elo"] - g["ref_elo"]) / 100.0
    g["team_strength"] = (g["team_elo"] - g["ref_elo"]) / 100.0
    g["home"] = g["was_home"].astype(float)
    return g.drop(columns=["home_elo", "away_elo"])


def fit_ppml_fe(y: np.ndarray, exposure: np.ndarray, X: np.ndarray, groups: np.ndarray,
                max_iter: int = 100, tol: float = 1e-9) -> tuple[np.ndarray, np.ndarray]:
    """Poisson pseudo-ML with one set of fixed effects (profiled out).

    Returns (beta, cluster-robust standard errors clustered on ``groups``).
    Groups whose outcome is all zero carry no information and are dropped.
    """
    _, groups = np.unique(groups, return_inverse=True)
    totals = np.bincount(groups, weights=y)
    keep = totals[groups] > 0
    y, exposure, X, groups = y[keep], exposure[keep], X[keep], groups[keep]
    _, groups = np.unique(groups, return_inverse=True)
    ng = groups.max() + 1
    sum_y = np.bincount(groups, weights=y, minlength=ng)

    beta = np.zeros(X.shape[1])
    for _ in range(max_iter):
        ex = exposure * np.exp(X @ beta)
        alpha = np.log(sum_y / np.bincount(groups, weights=ex, minlength=ng))
        mu = ex * np.exp(alpha[groups])
        Xd = _demean(X, mu, groups, ng)
        grad = Xd.T @ (y - mu)
        H = Xd.T @ (Xd * mu[:, None])
        step = np.linalg.solve(H, grad)
        beta += step
        if np.max(np.abs(step)) < tol:
            break

    ex = exposure * np.exp(X @ beta)
    alpha = np.log(sum_y / np.bincount(groups, weights=ex, minlength=ng))
    mu = ex * np.exp(alpha[groups])
    Xd = _demean(X, mu, groups, ng)
    H = Xd.T @ (Xd * mu[:, None])
    scores = np.vstack([np.bincount(groups, weights=Xd[:, j] * (y - mu), minlength=ng)
                        for j in range(X.shape[1])]).T
    Hinv = np.linalg.inv(H)
    V = Hinv @ (scores.T @ scores) @ Hinv
    return beta, np.sqrt(np.diag(V))


def _demean(X, w, groups, ng):
    """Subtract each group's w-weighted mean from the columns of X."""
    wsum = np.bincount(groups, weights=w, minlength=ng)
    means = np.vstack([np.bincount(groups, weights=X[:, j] * w, minlength=ng) / wsum
                       for j in range(X.shape[1])]).T
    return X - means[groups]


class OpponentModel:
    """Fitted opponent/venue effects for every (stat, position)."""

    def __init__(self, coefs: dict[tuple[str, str], Coef]):
        self.coefs = coefs

    @classmethod
    def fit(cls, games: pd.DataFrame, stats=ADJUSTED_STATS, min_games: int = 2000,
            min_total: float = 300.0) -> "OpponentModel":
        """``min_total`` skips (stat, position) pairs with too little signal,
        e.g. goalkeeper goals."""
        played = games[(games["minutes"] > 0) & games["opp_strength"].notna()]
        coefs = {}
        for stat in stats:
            if stat not in played:
                continue
            for pos in POSITION_GROUPS:
                d = played[(played["position"] == pos) & played[stat].notna() & (played[stat] >= 0)]
                if len(d) < min_games or d[stat].sum() < min_total:
                    continue
                beta, se = fit_ppml_fe(
                    d[stat].to_numpy(float), d["minutes"].to_numpy(float) / 90.0,
                    d[COVARIATES].to_numpy(float),
                    (d["player_code"].astype(str) + "|" + d["season"]).to_numpy())
                coefs[(stat, pos)] = Coef(stat, pos, beta[0], beta[1], se[0], se[1],
                                          len(d), d.groupby(["player_code", "season"]).ngroups)
        return cls(coefs)

    def table(self) -> pd.DataFrame:
        rows = [{**c.__dict__, "pct_per_100_elo": c.per_100_elo} for c in self.coefs.values()]
        return pd.DataFrame(rows)

    def adjust(self, games: pd.DataFrame, stats=ADJUSTED_STATS) -> pd.DataFrame:
        """Add ``<stat>_adj`` columns: the value against an average Premier
        League opponent at a neutral ground."""
        out = games.copy()
        for stat in stats:
            if stat not in out:
                continue
            b = out["position"].map(lambda p: self.coefs.get((stat, p)))
            b_opp = b.map(lambda c: c.opp_strength if c else 0.0)
            b_home = b.map(lambda c: c.home if c else 0.0)
            factor = np.exp(-b_opp * out["opp_strength"].fillna(0) - b_home * (out["home"] - 0.5))
            out[f"{stat}_adj"] = out[stat] * factor
        return out
