"""Run stage 2b end to end and save the outputs.

Outputs in data/processed/:
  player_games_adjusted.parquet  every PL player-game with *_adj columns
  player_stints.parquet          per player-club-season raw / adjusted / shrunk per-90s
  opponent_coefs.csv             the opponent and home effects per stat and position
  league_translation.csv         Championship -> Premier League multipliers
  promoted_check.csv             team-level check of that translation
  mover_study.csv                how players' rates change when they switch PL clubs
"""
from __future__ import annotations

import logging

import pandas as pd

from footy.adjust.league import mover_study, promoted_team_check, translation_factors
from footy.adjust.opponent import OpponentModel, attach_strength
from footy.adjust.seasons import player_stints
from footy.config import PROCESSED

log = logging.getLogger(__name__)

MOVER_STATS = ["goals_scored", "assists", "expected_goals", "expected_assists",
               "expected_goal_involvements", "threat", "creativity", "bps",
               "goals_conceded", "expected_goals_conceded", "total_points"]


def build_adjusted(out_dir=PROCESSED) -> dict[str, pd.DataFrame]:
    games = pd.read_parquet(out_dir / "player_games.parquet")
    match_ratings = pd.read_parquet(out_dir / "match_ratings.parquet")
    strength = pd.read_parquet(out_dir / "league_strength.parquet")

    games = attach_strength(games, match_ratings, strength)
    model = OpponentModel.fit(games)
    adjusted = model.adjust(games)
    stints = player_stints(adjusted)
    pl_counts = match_ratings[match_ratings["league"] == "ENG1"].groupby("season").size()
    latest_full = pl_counts[pl_counts >= 380].index.max()

    out = {
        "player_games_adjusted": adjusted,
        "player_stints": stints,
        "opponent_coefs": model.table(),
        "league_translation": translation_factors(model, strength, latest_full),
        "promoted_check": promoted_team_check(match_ratings, strength),
        "mover_study": mover_study(stints, MOVER_STATS),
    }
    for name, df in out.items():
        if name in ("player_games_adjusted", "player_stints"):
            df.to_parquet(out_dir / f"{name}.parquet", index=False)
        else:
            df.to_csv(out_dir / f"{name}.csv", index=False)
        log.info("wrote %s: %d rows", name, len(df))
    return out
