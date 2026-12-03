"""Transfers in and out of Premier League and Championship clubs.

Source: github.com/ewenme/transfers (scraped from Transfermarkt), summer
1992 to summer 2022 for the Premier League and 2004 to 2022 for the
Championship. Fees are in EUR millions. For later windows, moves between
Premier League clubs can also be derived from the FPL data (see
``footy.pipeline.derive_fpl_moves``).
"""
from __future__ import annotations

import io

import pandas as pd

from footy.sources.http import fetch
from footy.teams import canonical

URL = "https://raw.githubusercontent.com/ewenme/transfers/master/data/{file}.csv"
FILES = {"ENG1": "premier-league", "ENG2": "championship"}


def load_transfers() -> pd.DataFrame:
    frames = []
    for league, file in FILES.items():
        df = pd.read_csv(io.BytesIO(fetch(URL.format(file=file), min_interval=0.5)))
        df["source_league"] = league
        frames.append(df)
    return normalise(pd.concat(frames, ignore_index=True))


def normalise(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per move, with from/to clubs, whichever side reported it.

    A move between two clubs we cover shows up twice in the source (once as
    "out" for the seller, once as "in" for the buyer), so we de-duplicate.
    """
    inbound = raw["transfer_movement"].eq("in")
    club = raw["club_name"].map(canonical)
    other = raw["club_involved_name"].map(canonical)
    fee_text = raw["fee"].fillna("").astype(str)
    out = pd.DataFrame({
        "player_name": raw["player_name"].str.strip(),
        "age": pd.to_numeric(raw["age"], errors="coerce"),
        "position": raw["position"],
        "from_club": other.where(inbound, club),
        "to_club": club.where(inbound, other),
        "fee_eur_m": pd.to_numeric(raw["fee_cleaned"], errors="coerce"),
        "fee_text": fee_text,
        "is_loan": fee_text.str.contains("loan", case=False) & ~fee_text.str.contains("end of loan", case=False),
        "is_loan_return": fee_text.str.contains("end of loan", case=False),
        "season": raw["season"].str.replace(r"^(\d{4})/\d{2}(\d{2})$", r"\1-\2", regex=True),
        "window": raw["transfer_period"].str.lower(),
        "reported_by": raw["source_league"],
    })
    out = out.drop_duplicates(["player_name", "from_club", "to_club", "season", "window"])
    return out.reset_index(drop=True)
