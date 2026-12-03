"""Roll adjusted player games up to one row per player per club per season.

Each "stint" is a player's games for one club in one season (a January move
gives two stints). Rates are per 90 minutes. ``*_p90_shrunk`` pulls small
samples towards the position average, so a striker with two goals in 200
minutes doesn't look like a 0.9-per-90 finisher.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from footy.adjust.opponent import ADJUSTED_STATS


def player_stints(adj_games: pd.DataFrame, stats=ADJUSTED_STATS, prior_minutes: float = 900.0) -> pd.DataFrame:
    """One row per (player_code, season, team) with raw and adjusted per-90 rates.

    ``prior_minutes`` is how many minutes of position-average output the
    shrunk rate starts from: with 900 (ten full games), a player with 900
    minutes ends up halfway between his own rate and the average.
    """
    g = adj_games[adj_games["minutes"] > 0].copy()
    keys = ["player_code", "season", "team"]
    agg = {
        "web_name": ("web_name", "last"), "position": ("position", "last"),
        "league": ("league", "first"), "games": ("minutes", "size"),
        "starts": ("starts", "sum"), "minutes": ("minutes", "sum"),
        "first_game": ("kickoff", "min"), "last_game": ("kickoff", "max"),
        "avg_opp_strength": ("opp_strength", "mean"), "avg_team_strength": ("team_strength", "mean"),
    }
    for s in stats:
        if s in g:
            agg[f"{s}_total"] = (s, "sum")
            agg[f"{s}_adj_total"] = (f"{s}_adj", "sum")
            # minutes where this stat was recorded (xG only exists from 2022-23)
            g[f"_{s}_min"] = g["minutes"].where(g[s].notna(), 0)
            agg[f"{s}_minutes"] = (f"_{s}_min", "sum")
    out = g.groupby(keys).agg(**agg).reset_index()

    for s in stats:
        if f"{s}_total" not in out:
            continue
        mins = out[f"{s}_minutes"].replace(0, np.nan)
        out[f"{s}_p90"] = out[f"{s}_total"] / mins * 90
        out[f"{s}_adj_p90"] = out[f"{s}_adj_total"] / mins * 90
        prior = _position_rates(out, s)
        out[f"{s}_adj_p90_shrunk"] = (
            (out[f"{s}_adj_total"] + out["position"].map(prior) * prior_minutes / 90)
            / (out[f"{s}_minutes"] + prior_minutes) * 90)
        out = out.drop(columns=[f"{s}_total", f"{s}_adj_total"])
    return out


def _position_rates(stints: pd.DataFrame, stat: str) -> pd.Series:
    """Minutes-weighted adjusted per-90 for each position."""
    tot = stints.groupby("position")[[f"{stat}_adj_total", f"{stat}_minutes"]].sum()
    return tot[f"{stat}_adj_total"] / tot[f"{stat}_minutes"].replace(0, np.nan) * 90
