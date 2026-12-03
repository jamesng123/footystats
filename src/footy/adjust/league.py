"""League strength: translating stats between divisions, and checking the
translation against players who actually moved.

Two pieces:

``translation_factors`` turns the opponent model into "what happens to a
per-90 rate when a player swaps an average Championship schedule for an
average Premier League one". Because Elo rates both divisions on one scale,
that is the same opponent adjustment, evaluated at the gap between the two
divisions' average ratings.

``mover_study`` is the check. It takes players' adjusted rates in
consecutive stints and compares the change for players who moved club with
the change for players who stayed (which captures ageing and regression to
the mean). If the adjustment is right, a mover's adjusted rate shouldn't
shift beyond what stayers show, apart from genuine team-fit effects. With
Premier League-only player data this measures moves between PL clubs, split
by whether the new club is stronger. Once Championship player games are
loaded (they need FBref or similar), the same function measures the
Championship to Premier League jump directly.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from footy.adjust.opponent import OpponentModel


def translation_factors(model: OpponentModel, league_strength: pd.DataFrame, season: str,
                        from_league: str = "ENG2", to_league: str = "ENG1") -> pd.DataFrame:
    """Multiplier on raw per-90 rates when moving from ``from_league``'s
    average opposition to ``to_league``'s, per stat and position."""
    row = league_strength.set_index("season").loc[season]
    delta = (row[to_league] - row[from_league]) / 100.0
    out = model.table()[["stat", "position", "opp_strength", "se_opp_strength"]].copy()
    out["factor"] = np.exp(out["opp_strength"] * delta)
    out["factor_low"] = np.exp((out["opp_strength"] - 1.96 * out["se_opp_strength"]) * delta)
    out["factor_high"] = np.exp((out["opp_strength"] + 1.96 * out["se_opp_strength"]) * delta)
    out["elo_gap"] = delta * 100
    return out.drop(columns=["opp_strength", "se_opp_strength"])


def consecutive_stints(stints: pd.DataFrame, min_minutes: float = 900) -> pd.DataFrame:
    """Pairs of back-to-back stints for the same player, both with enough minutes."""
    s = stints[stints["minutes"] >= min_minutes].sort_values(["player_code", "first_game"])
    nxt = s.groupby("player_code").shift(-1)
    pairs = s.join(nxt, rsuffix="_next").dropna(subset=["team_next"])
    # only truly consecutive stints: the next one starts within ~15 months
    gap = pairs["first_game_next"] - pairs["last_game"]
    pairs = pairs[gap < pd.Timedelta(days=450)].copy()
    pairs["moved"] = pairs["team"] != pairs["team_next"]
    pairs["team_strength_change"] = pairs["avg_team_strength_next"] - pairs["avg_team_strength"]
    return pairs


def mover_study(stints: pd.DataFrame, stats: list[str], min_minutes: float = 900,
                strong_move: float = 0.5) -> pd.DataFrame:
    """Ratio of next-stint output to what the previous stint's rate predicted.

    For each group (stayers, movers to a stronger club, movers to a weaker
    club) and each stat, ratio = sum(next totals) / sum(previous rate x next
    minutes), on raw and adjusted numbers. ``vs_stayers`` divides by the
    stayers' ratio. A value near 1 on adjusted stats means the adjustment
    explains the move; the remainder is the team-context effect.
    ``strong_move`` is the Elo change (in 100s) that counts as a step up or down.
    """
    pairs = consecutive_stints(stints, min_minutes)
    groups = {
        "stayed": ~pairs["moved"],
        "moved_up": pairs["moved"] & (pairs["team_strength_change"] >= strong_move),
        "moved_sideways": pairs["moved"] & (pairs["team_strength_change"].abs() < strong_move),
        "moved_down": pairs["moved"] & (pairs["team_strength_change"] <= -strong_move),
    }
    rows = []
    for stat in stats:
        for kind in ("", "_adj"):
            col = f"{stat}{kind}_p90"
            if col not in pairs:
                continue
            ok = pairs[col].notna() & pairs[f"{col}_next"].notna()
            ratios = {}
            for name, mask in groups.items():
                p = pairs[mask & ok]
                expected = (p[col] * p[f"{stat}_minutes_next"] / 90).sum()
                actual = (p[f"{col}_next"] * p[f"{stat}_minutes_next"] / 90).sum()
                ratios[name] = (actual / expected if expected > 0 else np.nan, len(p))
            base = ratios["stayed"][0]
            for name, (ratio, n) in ratios.items():
                rows.append({"stat": stat, "adjusted": bool(kind), "group": name, "n": n,
                             "ratio": ratio, "vs_stayers": ratio / base if base else np.nan})
    return pd.DataFrame(rows)


def team_games(match_ratings: pd.DataFrame, league_strength: pd.DataFrame,
               reference_league: str = "ENG1") -> pd.DataFrame:
    """Each match twice, once from each side, with opponent strength on the
    same scale as the player model (100s of Elo vs the average PL club)."""
    m = match_ratings[~match_ratings["is_playoff"]]
    ref = m["season"].map(league_strength.set_index("season")[reference_league])
    sides = []
    for side, other in (("home", "away"), ("away", "home")):
        sides.append(pd.DataFrame({
            "season": m["season"], "league": m["league"], "date": m["date"],
            "team": m[side], "opponent": m[other],
            "goals_for": m[f"{side}_goals"], "goals_against": m[f"{other}_goals"],
            "home": float(side == "home"),
            "team_strength": (m[f"{side}_elo"] - ref) / 100,
            "opp_strength": (m[f"{other}_elo"] - ref) / 100,
        }))
    return pd.concat(sides, ignore_index=True)


def promoted_team_check(match_ratings: pd.DataFrame, league_strength: pd.DataFrame,
                        from_league: str = "ENG2", to_league: str = "ENG1") -> pd.DataFrame:
    """Does opponent adjustment explain how promoted clubs' goals change?

    Fits goals-for and goals-against per game on opponent strength (with a
    club-season effect) across all divisions, then compares each club's
    adjusted rate in its last ``from_league`` season with its first
    ``to_league`` season.

    Promoted clubs were picked for having a good season, so some of that
    would fade anyway (regression to the mean). The baseline is therefore
    clubs that stayed in ``from_league`` after a season as good as the
    promoted clubs' (at least their 25th percentile on this stat).
    ``ratio_vs_baseline`` is what's left after opponent adjustment and
    regression: the extra cost of the step up, to apply on top.
    """
    from footy.adjust.opponent import fit_ppml_fe

    tg = team_games(match_ratings, league_strength)
    tg["club_season"] = tg["team"] + "|" + tg["season"]
    X = tg[["opp_strength", "home"]].to_numpy(float)
    rows = []
    for stat in ("goals_for", "goals_against"):
        beta, se = fit_ppml_fe(tg[stat].to_numpy(float), np.ones(len(tg)), X, tg["club_season"].to_numpy())
        tg[f"{stat}_adj"] = tg[stat] * np.exp(-beta[0] * tg["opp_strength"] - beta[1] * (tg["home"] - 0.5))
        per = tg.groupby(["team", "season", "league"], as_index=False).agg(
            raw=(stat, "mean"), adj=(f"{stat}_adj", "mean"), games=(stat, "size"))
        per["year"] = per["season"].str[:4].astype(int)
        nxt = per.assign(year=per["year"] - 1)
        pairs = per.merge(nxt, on=["team", "year"], suffixes=("", "_next"))
        promoted = pairs[(pairs["league"] == from_league) & (pairs["league_next"] == to_league)]
        stayed = pairs[(pairs["league"] == from_league) & (pairs["league_next"] == from_league)]
        good = promoted["adj"].quantile(0.25 if stat == "goals_for" else 0.75)
        similar = stayed[stayed["adj"] >= good] if stat == "goals_for" else stayed[stayed["adj"] <= good]
        for kind in ("raw", "adj"):
            base = similar[f"{kind}_next"].sum() / similar[kind].sum()
            r = promoted[f"{kind}_next"].sum() / promoted[kind].sum()
            rows.append({"stat": stat, "numbers": kind, "beta_per_100_elo": beta[0], "se": se[0],
                         "promoted_clubs": len(promoted), "baseline_clubs": len(similar),
                         "ratio": r, "baseline_ratio": base, "ratio_vs_baseline": r / base})
    return pd.DataFrame(rows)
