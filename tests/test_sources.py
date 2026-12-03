import pandas as pd

from footy.sources.football_data import parse, season_code
from footy.sources.fpl import infer_team_ids
from footy.sources.openfootball import flag_beyond_schedule, parse_txt

TXT = """= English Championship 2017/18

▪ Matchday 1
  Fri Aug 4
    19:45  Sunderland AFC   v Derby County FC   1-1 (0-1)
  Sat Aug 5
    15:00  Leeds United FC  v Bolton Wanderers FC  3-2
  Sun Jan 7 2018
    Leeds United FC  v Derby County FC  0-0
"""


def test_parse_txt_reads_dates_times_and_scores():
    rows = list(parse_txt(TXT, 2017))
    assert rows[0] == ("2017-08-04", "19:45", "Matchday 1", "Sunderland AFC", "Derby County FC", 1, 1)
    assert rows[1][0] == "2017-08-05" and rows[1][5:] == (3, 2)
    assert rows[2][0] == "2018-01-07"  # January belongs to the second calendar year


def test_playoffs_found_by_count_when_unlabelled():
    teams = ["A", "B", "C"]
    league = [(h, a) for h in teams for a in teams if h != a]  # 2*(3-1)=4 games each
    df = pd.DataFrame(league + [("A", "B"), ("B", "A")], columns=["home", "away"])
    flags = flag_beyond_schedule(df)
    assert flags.tolist() == [False] * 6 + [True, True]


def test_fpl_team_inferred_from_fixture_opponents():
    gw = pd.DataFrame({"fixture": [1, 1, 1, 2, 2],
                       "opponent_team": [5, 9, 9, 3, 4],
                       "element": [10, 11, 12, 10, 13]})
    out = infer_team_ids(gw)
    assert out["team_id"].tolist() == [9, 5, 5, 4, 3]


def test_football_data_parse():
    csv = (b"Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,Referee,HS,AS,B365H,B365D,B365A\n"
           b"E0,16/08/2024,20:00,Man United,Fulham,1,0,R Jones,14,10,1.6,4.2,5.0\n"
           b"E0,,,,,,,,,,,,\n")
    df = parse(csv, "ENG1", "2024-25")
    assert len(df) == 1
    row = df.iloc[0]
    assert row["home"] == "Man United" and row["referee"] == "R Jones"
    assert row["date"] == pd.Timestamp("2024-08-16") and row["odds_home"] == 1.6
    assert season_code("2024-25") == "2425" and season_code("1999-00") == "9900"
