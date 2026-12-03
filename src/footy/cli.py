"""Command line entry point.

    footy data      download sources and build clean tables (stage 1)
    footy ratings   run Elo across all four divisions (stage 2a); --refit to refit gaps
    footy adjust    opponent / league adjustment of player stats (stage 2b)
    footy all       all of the above
    footy player NAME [--season 2025-26]   show a player's raw and adjusted rates
"""
from __future__ import annotations

import argparse
import logging

import pandas as pd

from footy.config import PROCESSED


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="footy")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("data")
    r = sub.add_parser("ratings")
    r.add_argument("--refit", action="store_true", help="refit the division gaps (slow, ~1 min)")
    sub.add_parser("adjust")
    a = sub.add_parser("all")
    a.add_argument("--refit", action="store_true")
    pl = sub.add_parser("player")
    pl.add_argument("name")
    pl.add_argument("--season")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.cmd in ("data", "all"):
        from footy.pipeline import build_all
        build_all()
    if args.cmd in ("ratings", "all"):
        from footy.ratings.build import build_ratings
        build_ratings(refit=args.refit)
    if args.cmd in ("adjust", "all"):
        from footy.adjust.build import build_adjusted
        build_adjusted()
    if args.cmd == "player":
        show_player(args.name, args.season)


def show_player(name: str, season: str | None) -> None:
    st = pd.read_parquet(PROCESSED / "player_stints.parquet")
    hit = st[st["web_name"].str.contains(name, case=False, na=False)]
    if season:
        hit = hit[hit["season"] == season]
    cols = ["season", "team", "web_name", "position", "minutes", "avg_opp_strength"]
    for s in ("goals_scored", "assists", "expected_goal_involvements", "threat", "goals_conceded"):
        cols += [f"{s}_p90", f"{s}_adj_p90_shrunk"]
    with pd.option_context("display.width", 250, "display.max_columns", 30):
        print(hit[cols].sort_values(["web_name", "season"]).round(2).to_string(index=False))


if __name__ == "__main__":
    main()
