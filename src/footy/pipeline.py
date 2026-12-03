"""Stage 1: download every source and write clean, joined tables.

Outputs in data/processed/:
  matches.parquet       one row per match, both leagues, all result seasons
  player_games.parquet  one row per player per Premier League fixture
  players.parquet       one row per player per season (position, names)
  transfers.parquet     moves to and from PL / Championship clubs (to 2022)
  fpl_moves.parquet     club changes seen in the FPL data (2016-17 onwards)
  match_context.parquet referee / shots / odds, only if football-data.co.uk is reachable
"""
from __future__ import annotations

import logging

import pandas as pd

from footy import teams
from footy.config import LEAGUES, MODELLED_LEAGUES, PLAYER_SEASONS, PROCESSED, RESULT_SEASONS
from footy.sources import engsoccerdata, fpl, football_data, openfootball, transfers
from footy.sources.http import FetchError

log = logging.getLogger(__name__)


def match_id(league: str, season: str, home: str, away: str, is_playoff: bool = False) -> str:
    """Stable id. A home/away pairing happens once per league-season, apart
    from playoffs, which get their own suffix."""
    return f"{league}|{season}|{home}|{away}" + ("|PO" if is_playoff else "")


def build_matches(seasons=RESULT_SEASONS, fpl_games: pd.DataFrame | None = None) -> pd.DataFrame:
    frames = []
    for season in seasons:
        for league in LEAGUES:
            frames.append(_results_for(league, season))
    m = pd.concat([f for f in frames if f is not None], ignore_index=True)
    m["home"] = m["home"].map(teams.canonical)
    m["away"] = m["away"].map(teams.canonical)

    # openfootball can lag behind the current season; FPL fixtures are updated
    # weekly, so fill any missing Premier League results from them.
    if fpl_games is not None and len(fpl_games):
        extra = fpl_results(fpl_games)
        key = ["season", "home", "away"]
        have = m[m["league"] == "ENG1"].set_index(key).index
        extra = extra[~extra.set_index(key).index.isin(have)]
        if len(extra):
            log.info("added %d PL results from FPL fixtures", len(extra))
            m = pd.concat([m, extra], ignore_index=True)

    m["match_id"] = [match_id(*r) for r in m[["league", "season", "home", "away", "is_playoff"]].itertuples(index=False)]
    m = m.drop_duplicates("match_id").sort_values(["date", "league", "home"]).reset_index(drop=True)
    return m


def _results_for(league: str, season: str) -> pd.DataFrame | None:
    """openfootball first (it has times and playoffs), engsoccerdata as backup."""
    try:
        df = openfootball.load_results(league, season)
        source = "openfootball"
        # a stub file with a handful of games is worse than the full backup
        if len(df) < 100 and season != RESULT_SEASONS[-1]:
            raise FetchError("too few matches")
    except FetchError:
        try:
            df = engsoccerdata.load_results(league, season)
            source = "engsoccerdata"
        except LookupError:
            log.warning("no results for %s %s", league, season)
            return None
    return df.assign(source=source)


def fpl_results(games: pd.DataFrame) -> pd.DataFrame:
    """Premier League results reconstructed from FPL player rows."""
    g = games.dropna(subset=["team_h_score", "team_a_score"])
    g = g[g["was_home"]].drop_duplicates(["season", "fixture"])
    london = g["kickoff"].dt.tz_convert("Europe/London")
    return pd.DataFrame({
        "league": "ENG1", "season": g["season"],
        "date": london.dt.tz_localize(None).dt.normalize(),
        "kickoff": london.dt.strftime("%H:%M"), "round": "Matchday " + g["gameweek"].astype(str),
        "home": g["team"], "away": g["opponent"],
        "home_goals": g["team_h_score"].astype(int), "away_goals": g["team_a_score"].astype(int),
        "is_playoff": False, "source": "fpl",
    })


def build_player_games(seasons=PLAYER_SEASONS) -> pd.DataFrame:
    frames = []
    for season in seasons:
        try:
            frames.append(fpl.load_player_games(season))
        except FetchError as exc:
            log.warning("no FPL data for %s: %s", season, exc)
    g = pd.concat(frames, ignore_index=True)
    g["team"] = g.pop("team_fpl").map(teams.canonical)
    g["opponent"] = g.pop("opponent_fpl").map(teams.canonical)
    g["league"] = "ENG1"
    home = g["team"].where(g["was_home"], g["opponent"])
    away = g["opponent"].where(g["was_home"], g["team"])
    g["match_id"] = [match_id("ENG1", s, h, a) for s, h, a in zip(g["season"], home, away)]
    g["goals_for"] = g["team_h_score"].where(g["was_home"], g["team_a_score"])
    g["goals_against"] = g["team_a_score"].where(g["was_home"], g["team_h_score"])
    return g


def derive_fpl_moves(games: pd.DataFrame) -> pd.DataFrame:
    """Club changes between Premier League clubs, from consecutive FPL rows."""
    g = games.sort_values(["player_code", "kickoff"])[["player_code", "web_name", "season", "kickoff", "team"]]
    prev = g.groupby("player_code")["team"].shift()
    prev_time = g.groupby("player_code")["kickoff"].shift()
    moved = prev.notna() & (prev != g["team"])
    out = g[moved].assign(from_club=prev[moved], last_game_old=prev_time[moved])
    return out.rename(columns={"team": "to_club", "kickoff": "first_game_new"})[
        ["player_code", "web_name", "season", "from_club", "to_club", "last_game_old", "first_game_new"]
    ].reset_index(drop=True)


def build_match_context(seasons=RESULT_SEASONS) -> pd.DataFrame | None:
    frames = []
    for season in seasons:
        for league in LEAGUES:
            try:
                frames.append(football_data.load(league, season))
            except FetchError as exc:
                log.warning("football-data.co.uk unavailable (%s); skipping match context", exc)
                return None
    return pd.concat(frames, ignore_index=True)


def build_all(out_dir=PROCESSED) -> dict[str, pd.DataFrame]:
    out_dir.mkdir(parents=True, exist_ok=True)
    games = build_player_games()
    tables = {
        "player_games": games,
        "players": games.drop_duplicates(["season", "player_code"])[
            ["season", "player_code", "element", "first_name", "second_name", "web_name", "position"]],
        "matches": build_matches(fpl_games=games),
        "transfers": transfers.load_transfers(),
        "fpl_moves": derive_fpl_moves(games),
    }
    ctx = build_match_context()
    if ctx is not None:
        tables["match_context"] = ctx

    _check(tables)
    for name, df in tables.items():
        df.to_parquet(out_dir / f"{name}.parquet", index=False)
        log.info("wrote %s: %d rows", name, len(df))
    return tables


def _check(t: dict[str, pd.DataFrame]) -> None:
    """Fail loudly on the joins later stages rely on."""
    played = t["player_games"].dropna(subset=["team_h_score"])
    missing = set(played["match_id"]) - set(t["matches"]["match_id"])
    if missing:
        raise ValueError(f"{len(missing)} player-game match ids have no result, e.g. {sorted(missing)[:3]}")
    top = t["matches"][t["matches"]["league"].isin(MODELLED_LEAGUES)]
    league_clubs = set(top["home"]) | set(t["player_games"]["team"])
    odd = (league_clubs & teams.unknown_names()) - _KNOWN_CLEAN
    if odd:
        log.warning("club names without an alias entry: %s", sorted(odd))


# Names that need no alias because the cleaned source name is already canonical.
_KNOWN_CLEAN = {"Arsenal", "Barnsley", "Blackpool", "Brentford", "Burnley", "Chelsea", "Everton",
                "Fulham", "Liverpool", "Middlesbrough", "Millwall", "Portsmouth", "Reading",
                "Southampton", "Sunderland", "Watford"}
