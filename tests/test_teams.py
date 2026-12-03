from footy.teams import canonical


def test_aliases_map_to_one_name():
    for name in ["Nottingham Forest FC", "Nott'm Forest", "Nottm Forest", "Nottingham Forest"]:
        assert canonical(name) == "Nottm Forest"
    assert canonical("Manchester United FC") == canonical("Man Utd") == "Man United"
    assert canonical("Brighton & Hove Albion FC") == "Brighton"
    assert canonical("Spurs") == canonical("Tottenham Hotspur FC") == "Tottenham"


def test_suffixes_are_stripped_for_unknown_clubs():
    assert canonical("Arsenal FC") == "Arsenal"
    assert canonical("Sunderland AFC") == "Sunderland"


def test_wimbledon_clubs_stay_separate():
    assert canonical("AFC Wimbledon") == "AFC Wimbledon"
    assert canonical("Wimbledon") == "Wimbledon"
