"""Per-game player stats from the Fantasy Premier League archive.

Source: github.com/vaastav/Fantasy-Premier-League (FPL API snapshots).
Covers every Premier League player-match since 2016-17. Expected goals and
assists exist from 2022-23; the ICT metrics (influence, creativity, threat)
and the bonus points system (bps) exist for every season.

A player's own team for each game is worked out from the fixture: each
fixture has two teams, and the player's team is the one that is not his
opponent. That stays correct for players who move clubs mid-season.
"""
from __future__ import annotations

import io

import numpy as np
import pandas as pd

from footy.sources.http import FetchError, fetch

BASE = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data"

POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD", 5: "MGR"}

# Stats kept from merged_gw.csv. Missing ones (e.g. xG before 2022-23) are NaN.
STAT_COLUMNS = [
    "minutes", "starts", "goals_scored", "assists", "clean_sheets", "goals_conceded",
    "own_goals", "penalties_saved", "penalties_missed", "yellow_cards", "red_cards",
    "saves", "bonus", "bps", "influence", "creativity", "threat", "ict_index",
    "expected_goals", "expected_assists", "expected_goal_involvements",
    "expected_goals_conceded", "total_points",
    # only in some seasons
    "clearances_blocks_interceptions", "recoveries", "tackles", "defensive_contribution",
    "key_passes", "big_chances_created", "completed_passes", "attempted_passes",
    "dribbles", "tackled", "fouls", "offside", "target_missed", "open_play_crosses",
]


def _csv(url: str) -> pd.DataFrame:
    body = fetch(url, min_interval=0.2)
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:  # early seasons are latin-1
        text = body.decode("latin-1")
    return pd.read_csv(io.StringIO(text), on_bad_lines="skip", low_memory=False)


def team_names(season: str) -> dict[int, str]:
    """FPL team id -> FPL team name for one season."""
    try:
        teams = _csv(f"{BASE}/{season}/teams.csv")
        return dict(zip(teams["id"], teams["name"]))
    except FetchError:
        master = _csv(f"{BASE}/master_team_list.csv")
        m = master[master["season"] == season]
        return dict(zip(m["team"], m["team_name"]))


def players(season: str) -> pd.DataFrame:
    """Season player list: FPL element id, persistent player code, names, position."""
    raw = _csv(f"{BASE}/{season}/players_raw.csv")
    out = pd.DataFrame({
        "element": raw["id"],
        "player_code": raw["code"],  # stable across seasons
        "first_name": raw["first_name"],
        "second_name": raw["second_name"],
        "web_name": raw["web_name"],
        "position": raw["element_type"].map(POSITIONS),
    })
    out["season"] = season
    return out


def infer_team_ids(gw: pd.DataFrame) -> pd.DataFrame:
    """Add ``team_id``: each fixture's two team ids are the opponents seen
    across its rows, and a player's team is the one that isn't his opponent.
    Fixtures where that doesn't give exactly two teams are dropped."""
    fixture_teams = gw.groupby("fixture")["opponent_team"].agg(lambda s: sorted(set(s)))
    bad = fixture_teams[fixture_teams.map(len) != 2]
    gw = gw[~gw["fixture"].isin(bad.index)].copy()
    pair = fixture_teams.drop(bad.index)
    a = gw["fixture"].map(pair.str[0])
    b = gw["fixture"].map(pair.str[1])
    gw["team_id"] = np.where(gw["opponent_team"] == a, b, a)
    return gw


def load_player_games(season: str) -> pd.DataFrame:
    """One row per player per fixture (including 0-minute appearances in the squad)."""
    gw = _csv(f"{BASE}/{season}/gws/merged_gw.csv")
    names = team_names(season)

    gw = infer_team_ids(gw)

    out = pd.DataFrame({
        "season": season,
        "element": gw["element"],
        "fixture": gw["fixture"],
        "gameweek": gw.get("GW", gw.get("round")),
        "kickoff": pd.to_datetime(gw["kickoff_time"], utc=True),
        "team_fpl": gw["team_id"].map(names),
        "opponent_fpl": gw["opponent_team"].map(names),
        "was_home": gw["was_home"].astype(str).str.lower().eq("true"),
        "team_h_score": gw["team_h_score"],
        "team_a_score": gw["team_a_score"],
    })
    for col in STAT_COLUMNS:
        out[col] = pd.to_numeric(gw[col], errors="coerce") if col in gw else np.nan

    meta = players(season)
    out = out.merge(meta.drop(columns="season"), on="element", how="left")
    # Double gameweeks and data glitches can duplicate rows; keep one per player-fixture.
    out = out.drop_duplicates(["element", "fixture"])
    out = out[out["position"] != "MGR"]  # 2024-25 "assistant manager" chip
    return out.reset_index(drop=True)
