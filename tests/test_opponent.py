import numpy as np
import pandas as pd

from footy.adjust.opponent import OpponentModel, fit_ppml_fe


def test_ppml_recovers_known_effects():
    rng = np.random.default_rng(0)
    n_players, n_games = 300, 30
    player = np.repeat(np.arange(n_players), n_games)
    skill = rng.normal(-1, 0.5, n_players)[player]
    opp = rng.normal(0, 1, len(player))
    home = rng.integers(0, 2, len(player)).astype(float)
    minutes = rng.uniform(30, 90, len(player))
    mu = minutes / 90 * np.exp(skill - 0.2 * opp + 0.15 * home)
    y = rng.poisson(mu)
    beta, se = fit_ppml_fe(y.astype(float), minutes / 90, np.c_[opp, home], player)
    assert abs(beta[0] + 0.2) < 3 * se[0] + 0.01
    assert abs(beta[1] - 0.15) < 3 * se[1] + 0.01


def test_adjustment_scales_to_average_opponent_at_neutral_venue():
    games = pd.DataFrame({"position": ["FWD", "FWD"], "goals_scored": [1.0, 1.0],
                          "opp_strength": [1.0, -1.0], "home": [1.0, 0.0]})
    from footy.adjust.opponent import Coef
    model = OpponentModel({("goals_scored", "FWD"): Coef("goals_scored", "FWD", -0.2, 0.2, 0, 0, 0, 0)})
    out = model.adjust(games, stats=["goals_scored"])
    # an away goal against a strong side counts for more than a home goal against a weak one
    assert np.isclose(out["goals_scored_adj"].iloc[0], np.exp(0.2 - 0.1))
    assert np.isclose(out["goals_scored_adj"].iloc[1], np.exp(-0.2 + 0.1))
