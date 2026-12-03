"""Match results with shots, referees and betting odds from football-data.co.uk.

This is the richest free results source (referee, shots, shots on target,
corners, cards, closing odds) and will feed the context factors later on.
The site is not reachable from the cloud sandbox this was built in, so the
pipeline treats it as optional: it is used when it can be fetched and
skipped otherwise.
"""
from __future__ import annotations

import io

import pandas as pd

from footy.config import LEAGUES, season_start_year
from footy.sources.http import fetch
from footy.teams import canonical

URL = "https://www.football-data.co.uk/mmz4281/{code}/{div}.csv"

RENAME = {
    "Date": "date", "Time": "kickoff", "HomeTeam": "home", "AwayTeam": "away",
    "FTHG": "home_goals", "FTAG": "away_goals", "HTHG": "home_goals_ht", "HTAG": "away_goals_ht",
    "Referee": "referee", "HS": "home_shots", "AS": "away_shots",
    "HST": "home_shots_on_target", "AST": "away_shots_on_target",
    "HC": "home_corners", "AC": "away_corners", "HF": "home_fouls", "AF": "away_fouls",
    "HY": "home_yellows", "AY": "away_yellows", "HR": "home_reds", "AR": "away_reds",
    # Closing-ish market odds (Bet365); averages where present.
    "B365H": "odds_home", "B365D": "odds_draw", "B365A": "odds_away",
    "AvgH": "avg_odds_home", "AvgD": "avg_odds_draw", "AvgA": "avg_odds_away",
}


def season_code(season: str) -> str:
    """'2024-25' -> '2425'."""
    y = season_start_year(season)
    return f"{y % 100:02d}{(y + 1) % 100:02d}"


def parse(csv_bytes: bytes, league: str, season: str) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(csv_bytes), encoding="latin-1", on_bad_lines="skip")
    df = df.dropna(subset=["HomeTeam", "AwayTeam", "FTHG"])
    df = df.rename(columns={k: v for k, v in RENAME.items() if k in df})
    df = df[[c for c in RENAME.values() if c in df]].copy()
    df["date"] = pd.to_datetime(df["date"], dayfirst=True, format="mixed")
    df["home"] = df["home"].map(canonical)
    df["away"] = df["away"].map(canonical)
    df["league"] = league
    df["season"] = season
    return df.reset_index(drop=True)


def load(league: str, season: str) -> pd.DataFrame:
    div = LEAGUES[league].football_data
    return parse(fetch(URL.format(code=season_code(season), div=div), min_interval=2.0), league, season)
