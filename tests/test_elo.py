import numpy as np
import pandas as pd

from footy.ratings.elo import EloConfig, config_from_gaps, expected_score, run_elo


def _season(season, league, teams, start, results):
    """results: dict (home, away) -> (hg, ag); other pairings are draws."""
    rows = []
    day = pd.Timestamp(start)
    for h in teams:
        for a in teams:
            if h != a:
                hg, ag = results.get((h, a), (1, 1))
                rows.append((league, season, day, h, a, hg, ag, False))
                day += pd.Timedelta(days=1)
    return pd.DataFrame(rows, columns=["league", "season", "date", "home", "away",
                                       "home_goals", "away_goals", "is_playoff"])


def test_expected_score_symmetry():
    assert expected_score(0) == 0.5
    assert np.isclose(expected_score(100) + expected_score(-100), 1)
    assert expected_score(0, home_adv=50) > 0.5


def test_updates_are_zero_sum_and_reward_winners():
    m = _season("2010-11", "ENG1", ["A", "B", "C"], "2010-08-01", {("A", "B"): (3, 0), ("A", "C"): (2, 0)})
    r = run_elo(m, EloConfig(initial={"ENG1": 1500.0}))
    assert np.isclose(sum(r.final.values()), 1500 * 3)
    assert r.final["A"] > r.final["B"] and r.final["A"] > r.final["C"]


def test_pinned_division_means_carry_promoted_club():
    top = ["A", "B", "C"]
    low = ["D", "E", "F"]
    s1 = pd.concat([_season("2010-11", "ENG1", top, "2010-08-01", {}),
                    _season("2010-11", "ENG2", low, "2010-08-01", {("D", "E"): (3, 0), ("D", "F"): (3, 0)})])
    # D promoted, C relegated
    s2 = pd.concat([_season("2011-12", "ENG1", ["A", "B", "D"], "2011-08-01", {}),
                    _season("2011-12", "ENG2", ["C", "E", "F"], "2011-08-01", {})])
    cfg = config_from_gaps(gap_12=200, gap_23=100, gap_34=100, season_regression=0.0)
    r = run_elo(pd.concat([s1, s2]), cfg)
    first_game_d = r.matches[(r.matches["season"] == "2011-12") & (r.matches["home"] == "D")].iloc[0]
    # D was the best second-tier club, so it arrives above the second-tier mean
    # but below the top-tier mean.
    assert 1500 < first_game_d["home_elo"] < 1700
