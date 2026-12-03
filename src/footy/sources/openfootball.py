"""Match results from openfootball (public-domain data on GitHub).

Primary format is football.json. A few seasons are missing there (for example
the 2017-18 Championship), so we fall back to parsing the plain-text
openfootball/england files, which cover every season.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime

import pandas as pd

from footy.config import LEAGUES
from footy.sources.http import FetchError, fetch

JSON_URL = "https://raw.githubusercontent.com/openfootball/football.json/master/{season}/{stem}.json"
TXT_URL = "https://raw.githubusercontent.com/openfootball/england/master/{season}/{file}"
TXT_FILES = {"ENG1": "1-premierleague.txt", "ENG2": "2-championship.txt",
             "ENG3": "3-league1.txt", "ENG4": "4-league2.txt"}

COLUMNS = ["league", "season", "date", "kickoff", "round", "home", "away",
           "home_goals", "away_goals", "is_playoff"]


def load_results(league: str, season: str) -> pd.DataFrame:
    """All played matches for one league-season, oldest first."""
    stem = LEAGUES[league].openfootball
    try:
        raw = json.loads(fetch(JSON_URL.format(season=season, stem=stem), min_interval=0.2))
        rows = list(_rows_from_json(raw))
    except FetchError:
        text = fetch(TXT_URL.format(season=season, file=TXT_FILES[league]), min_interval=0.2)
        rows = list(parse_txt(text.decode("utf-8"), int(season[:4])))
    df = pd.DataFrame(rows, columns=["date", "kickoff", "round", "home", "away",
                                     "home_goals", "away_goals"])
    df = df.dropna(subset=["home_goals", "away_goals"])  # unplayed fixtures
    df["league"] = league
    df["season"] = season
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["date", "kickoff", "home"], na_position="first")
    df["is_playoff"] = df["round"].fillna("").str.contains(
        r"final|semi|play-?off", case=False, regex=True) | flag_beyond_schedule(df)
    df[["home_goals", "away_goals"]] = df[["home_goals", "away_goals"]].astype(int)
    return df[COLUMNS].sort_values(["date", "kickoff", "home"]).reset_index(drop=True)


def flag_beyond_schedule(df: pd.DataFrame) -> pd.Series:
    """True for matches played after a team finished its double round-robin.

    Some files leave playoff rounds unlabelled, so we spot them by count: with
    n teams, each plays 2(n-1) league games, and anything beyond is a playoff.
    Expects ``df`` sorted by date.
    """
    teams = set(df["home"]) | set(df["away"])
    limit = 2 * (len(teams) - 1)
    played = dict.fromkeys(teams, 0)
    flags = []
    for h, a in zip(df["home"], df["away"]):
        extra = played[h] >= limit or played[a] >= limit
        flags.append(extra)
        played[h] += 1
        played[a] += 1
    return pd.Series(flags, index=df.index)


def _rows_from_json(raw: dict):
    for m in raw.get("matches", []):
        score = m.get("score")
        # football.json usually has score.ft, but some files give the score as a
        # bare [home, away] list and older ones use score1/score2.
        ft = score if isinstance(score, list) else (score or {}).get("ft")
        if ft is None and m.get("score1") is not None:
            ft = [m["score1"], m["score2"]]
        yield (m["date"], m.get("time"), m.get("round"), m["team1"], m["team2"],
               ft[0] if ft else None, ft[1] if ft else None)


# --- plain-text fallback --------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
_DATE_RE = re.compile(r"^\s*(?:\[)?(?:[A-Z][a-z]{2}\s+)?([A-Z][a-z]{2})\s+(\d{1,2})(?:\s+(\d{4}))?(?:\])?\s*$")
_MATCH_RE = re.compile(
    r"^\s*(?:(\d{1,2}[:.]\d{2})\s+)?(.+?)\s+(?:v|vs\.?)\s+(.+?)\s+(\d+)-(\d+)(?:\s*\(.*\))?\s*$")
_MATCH_RE2 = re.compile(  # "Team A  2-1  Team B" layout used in older files
    r"^\s*(?:(\d{1,2}[:.]\d{2})\s+)?(.+?)\s{2,}(\d+)-(\d+)(?:\s*\(.*?\))?\s{2,}(.+?)\s*$")
_ROUND_RE = re.compile(r"^\s*(?:▪\s*|»\s*)?((?:Regular|Matchday|Round|Finals|Play-?off|Semi|Final).*)$", re.I)


def parse_txt(text: str, start_year: int):
    """Yield (date, time, round, home, away, hg, ag) from an openfootball .txt file."""
    current: date | None = None
    rnd = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith(("#", "=")):
            continue
        if m := _ROUND_RE.match(line):
            rnd = m.group(1).strip()
            continue
        if m := _DATE_RE.match(line):
            current = _resolve_date(m.group(1), int(m.group(2)), m.group(3), start_year)
            continue
        # a date can share a line with the first match: "Sat Aug 10  12:30 A v B 1-0"
        dm = re.match(r"^\s*(?:[A-Z][a-z]{2}\s+)?([A-Z][a-z]{2})\s+(\d{1,2})(?:\s+(\d{4}))?\s+(.*)$", line)
        if dm and dm.group(1) in _MONTHS:
            current = _resolve_date(dm.group(1), int(dm.group(2)), dm.group(3), start_year)
            line = dm.group(4)
        if current is None:
            continue
        if m := _MATCH_RE.match(line):
            t, home, away, hg, ag = m.groups()
            yield (current.isoformat(), t, rnd, home.strip(), away.strip(), int(hg), int(ag))
        elif m := _MATCH_RE2.match(line):
            t, home, hg, ag, away = m.groups()
            yield (current.isoformat(), t, rnd, home.strip(), away.strip(), int(hg), int(ag))


def _resolve_date(mon: str, day: int, year: str | None, start_year: int) -> date:
    month = _MONTHS[mon]
    y = int(year) if year else (start_year if month >= 7 else start_year + 1)
    return datetime(y, month, day).date()
