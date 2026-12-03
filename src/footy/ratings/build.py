"""Run (and optionally refit) Elo on the processed matches and save outputs.

Outputs in data/processed/:
  match_ratings.parquet   matches + pre-match Elo for both sides
  team_ratings.parquet    every club's rating after each of its matches
  league_strength.parquet average rating per division per season
  elo_params.json         the configuration used
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict

import pandas as pd

from footy.config import PROCESSED
from footy.ratings.elo import EloResult, brier, config_from_gaps, fit_league_gaps, run_elo

log = logging.getLogger(__name__)

# Fitted on 2004-05 to 2026-27 (Brier 0.1671). Refit with ``footy ratings --refit``.
DEFAULT_GAPS = {"gap_12": 165.0, "gap_23": 115.0, "gap_34": 70.0, "trend_12": 3.0}
SCORE_FROM = "2004-05"


def build_ratings(refit: bool = False, out_dir=PROCESSED) -> EloResult:
    matches = pd.read_parquet(out_dir / "matches.parquet")
    gaps = DEFAULT_GAPS
    if refit:
        gaps, score = fit_league_gaps(matches, SCORE_FROM, start=DEFAULT_GAPS, steps=(20.0, 10.0, 5.0))
        log.info("refit division gaps %s (Brier %.5f)", gaps, score)
    cfg = config_from_gaps(**gaps)
    result = run_elo(matches, cfg)
    log.info("Elo Brier since %s: %.5f", SCORE_FROM, brier(result, SCORE_FROM))

    result.matches.to_parquet(out_dir / "match_ratings.parquet", index=False)
    result.ratings.to_parquet(out_dir / "team_ratings.parquet", index=False)
    strength = result.league_means().reset_index()
    strength.columns.name = None
    strength.to_parquet(out_dir / "league_strength.parquet", index=False)
    (out_dir / "elo_params.json").write_text(json.dumps({"gaps": gaps, "config": asdict(cfg)}, indent=2))
    return result
