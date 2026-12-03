"""Project-wide settings: paths, seasons and league identifiers."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(os.environ.get("FOOTY_ROOT", Path(__file__).resolve().parents[2]))
DATA = ROOT / "data"
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
CACHE = DATA / "cache"


@dataclass(frozen=True)
class League:
    code: str  # our id, e.g. "ENG1"
    name: str
    tier: int
    openfootball: str  # file stem in openfootball/football.json, e.g. "en.1"
    football_data: str  # division code on football-data.co.uk, e.g. "E0"


LEAGUES: dict[str, League] = {
    "ENG1": League("ENG1", "Premier League", 1, "en.1", "E0"),
    "ENG2": League("ENG2", "Championship", 2, "en.2", "E1"),
    # Leagues One and Two are only used to anchor the Elo ladder: promoted
    # and relegated clubs are what tie the leagues' ratings together, so more
    # tiers means a better-measured gap between the top two.
    "ENG3": League("ENG3", "League One", 3, "en.3", "E2"),
    "ENG4": League("ENG4", "League Two", 4, "en.4", "E3"),
}
MODELLED_LEAGUES = ["ENG1", "ENG2"]

# Results go back further than player data so the Elo ratings are warmed up
# before the seasons we actually model.
RESULT_SEASONS = [f"{y}-{str(y + 1)[2:]}" for y in range(2000, 2027)]
# Seasons with per-game player stats (FPL data starts in 2016-17).
PLAYER_SEASONS = [f"{y}-{str(y + 1)[2:]}" for y in range(2016, 2027)]


def season_start_year(season: str) -> int:
    """'2024-25' -> 2024."""
    return int(season[:4])


def season_label(start_year: int) -> str:
    """2024 -> '2024-25'."""
    return f"{start_year}-{str(start_year + 1)[2:]}"
