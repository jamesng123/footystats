"""Historical English league results, all four divisions, from engsoccerdata.

Source: github.com/jalapic/engsoccerdata (England results since 1888). Used
to fill seasons openfootball doesn't have, mostly the lower divisions and
seasons before 2010, so Elo has a long warm-up. Its seasons are labelled by
start year; it has no 2022-23 season, which openfootball covers.
"""
from __future__ import annotations

import io

import pandas as pd

from footy.config import season_label
from footy.sources.http import fetch

URL = "https://raw.githubusercontent.com/jalapic/engsoccerdata/master/data-raw/england.csv"

_all: pd.DataFrame | None = None


def _load_all() -> pd.DataFrame:
    global _all
    if _all is None:
        d = pd.read_csv(io.BytesIO(fetch(URL)), low_memory=False)
        _all = pd.DataFrame({
            "date": pd.to_datetime(d["Date"]),
            "season": d["Season"].map(season_label),
            "tier": pd.to_numeric(d["tier"], errors="coerce"),
            "home": d["home"], "away": d["visitor"],
            "home_goals": d["hgoal"].astype(int), "away_goals": d["vgoal"].astype(int),
        })
    return _all


def load_results(league: str, season: str) -> pd.DataFrame:
    tier = int(league[-1])
    d = _load_all()
    out = d[(d["season"] == season) & (d["tier"] == tier)].drop(columns="tier").copy()
    if out.empty:
        raise LookupError(f"engsoccerdata has no {league} {season}")
    out["league"] = league
    out["kickoff"] = None
    out["round"] = None
    out["is_playoff"] = False
    return out.sort_values(["date", "home"]).reset_index(drop=True)
