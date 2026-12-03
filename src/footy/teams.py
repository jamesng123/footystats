"""One canonical name per club, whatever the source calls it.

Every source spells clubs differently ("Nott'm Forest", "Nottingham Forest FC",
"Nottm Forest"). ``canonical`` maps all of them to one name. Unknown names are
returned cleaned but unchanged, and ``unknown_names`` lets the pipeline report
them so the alias table can be extended.
"""
from __future__ import annotations

import re
import unicodedata

# Canonical name -> other spellings seen in sources (after normalisation the
# canonical name itself always matches too).
_ALIASES: dict[str, list[str]] = {
    "Bournemouth": ["AFC Bournemouth"],
    "Brighton": ["Brighton & Hove Albion", "Brighton and Hove Albion"],
    "Huddersfield": ["Huddersfield Town"],
    "Hull": ["Hull City"],
    "Ipswich": ["Ipswich Town"],
    "Leeds": ["Leeds United"],
    "Leicester": ["Leicester City"],
    "Luton": ["Luton Town"],
    "Man City": ["Manchester City"],
    "Man United": ["Manchester United", "Man Utd", "Manchester Utd"],
    "Newcastle": ["Newcastle United", "Newcastle Utd"],
    "Norwich": ["Norwich City"],
    "Nottm Forest": ["Nottingham Forest", "Nott'm Forest", "Nottingham"],
    "Sheffield United": ["Sheffield Utd", "Sheff Utd"],
    "Sheffield Weds": ["Sheffield Wednesday", "Sheff Wed"],
    "Stoke": ["Stoke City"],
    "Swansea": ["Swansea City"],
    "Tottenham": ["Tottenham Hotspur", "Spurs"],
    "West Brom": ["West Bromwich Albion", "WBA"],
    "West Ham": ["West Ham United"],
    "Wolves": ["Wolverhampton Wanderers", "Wolverhampton"],
    "Cardiff": ["Cardiff City"],
    "Birmingham": ["Birmingham City"],
    "Blackburn": ["Blackburn Rovers"],
    "Bolton": ["Bolton Wanderers"],
    "Charlton": ["Charlton Athletic"],
    "Coventry": ["Coventry City"],
    "Derby": ["Derby County"],
    "Doncaster": ["Doncaster Rovers"],
    "MK Dons": ["Milton Keynes Dons"],
    "Peterborough": ["Peterborough United"],
    "Plymouth": ["Plymouth Argyle"],
    "Preston": ["Preston North End", "Preston NE"],
    "QPR": ["Queens Park Rangers"],
    "Rotherham": ["Rotherham United"],
    "Scunthorpe": ["Scunthorpe United", "Scunthorpe Utd"],
    "Wigan": ["Wigan Athletic"],
    "Yeovil": ["Yeovil Town"],
    "Oxford": ["Oxford United"],
    "Lincoln": ["Lincoln City"],
    "Wycombe": ["Wycombe Wanderers"],
    "Wrexham": [],
    "Burton": ["Burton Albion"],
    "Bristol City": [],
    "Crystal Palace": ["C Palace"],
    "Aston Villa": [],
    "Cheltenham": ["Cheltenham Town"],
    "Macclesfield": ["Macclesfield Town"],
    "Accrington": ["Accrington Stanley"],
    "Dag and Red": ["Dagenham & Redbridge", "Dagenham and Redbridge", "Dag & Red"],
    "Forest Green": ["Forest Green Rovers"],
    "Fleetwood": ["Fleetwood Town"],
    "Crawley": ["Crawley Town"],
    "Harrogate": ["Harrogate Town"],
    "Hereford": ["Hereford United", "Hereford Utd"],
    "Newport County": ["Newport"],
    "Salford": ["Salford City"],
    "Sutton": ["Sutton United", "Sutton Utd"],
    "Aldershot": ["Aldershot Town"],
    "Halifax": ["Halifax Town", "FC Halifax Town"],
    "Chester": ["Chester City"],
    "AFC Wimbledon": ["Wimbledon AFC"],
}

# Exact source spellings that must not go through the generic key (which
# drops "AFC" and would merge AFC Wimbledon with the old Wimbledon FC).
_EXACT = {"AFC Wimbledon": "AFC Wimbledon", "Wimbledon": "Wimbledon", "Wimbledon FC": "Wimbledon"}


def _key(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", "", s)
    tokens = [t for t in s.split() if t not in {"fc", "afc"}]
    return " ".join(tokens)


_LOOKUP: dict[str, str] = {}
for _canon, _alts in _ALIASES.items():
    for _alt in [_canon, *_alts]:
        _LOOKUP[_key(_alt)] = _canon

_unknown: set[str] = set()


def _clean(name: str) -> str:
    s = re.sub(r"^(AFC|FC)\s+|\s+(AFC|FC)$", "", name.strip())
    return s


def canonical(name: str) -> str:
    """Canonical club name for any spelling."""
    if not isinstance(name, str):
        return name
    if name.strip() in _EXACT:
        return _EXACT[name.strip()]
    hit = _LOOKUP.get(_key(name))
    if hit:
        return hit
    cleaned = _clean(name)
    _unknown.add(cleaned)
    return cleaned


def unknown_names() -> set[str]:
    """Names seen that had no alias entry (fine if they're already clean)."""
    return set(_unknown)
