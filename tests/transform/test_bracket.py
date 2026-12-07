import polars as pl

from u17.transform import bracket


def _m(h, a, hg, ag, grp="A", pens=(None, None)):
    return dict(match_id=f"{h}{a}", stage="group", grp=grp, home_id=h, away_id=a, home_goals=hg, away_goals=ag,
                pens_home=pens[0], pens_away=pens[1], status="finished")


def test_standings_points_and_tiebreak():
    ms = pl.DataFrame([
        _m("W", "X", 1, 0), _m("Y", "Z", 3, 0),
        _m("W", "Y", 0, 0), _m("X", "Z", 1, 1),
        _m("W", "Z", 2, 0), _m("X", "Y", 0, 1),
    ])
    st = bracket.compute_standings(ms).sort("rank")
    assert st["team_id"].to_list() == ["Y", "W", "X", "Z"]  # Y and W both 7 pts; Y better GD (+4 vs +3)
    assert st.filter(pl.col("team_id") == "W")["pts"].item() == 7
    assert st.filter(pl.col("team_id") == "Z")["played"].item() == 3


def test_unplayed_matches_ignored():
    ms = pl.DataFrame([_m("W", "X", 1, 0), {**_m("Y", "Z", None, None), "status": "scheduled"}])
    st = bracket.compute_standings(ms)
    assert st.filter(pl.col("team_id") == "Y")["played"].item() == 0


def test_best_thirds_returns_8_of_12():
    rows = []
    for i, g in enumerate("ABCDEFGHIJKL"):
        rows.append(dict(grp=g, team_id=f"{g}3", rank=3, pts=i % 5, gf=i, ga=3, played=3))
    st = pl.DataFrame(rows).with_columns(gd=pl.col("gf") - pl.col("ga"))
    bt = bracket.best_thirds(st)
    assert bt.height == 8
    assert "A3" not in bt["team_id"].to_list()  # pts 0, gd -3


def test_penalty_winner_advances():
    row = _m("H", "A", 1, 1, pens=(4, 5))
    assert bracket.winner(row) == "A"


def test_regular_winner():
    assert bracket.winner(_m("H", "A", 2, 1)) == "H"
    assert bracket.winner({**_m("H", "A", None, None), "status": "scheduled"}) is None


def test_head_to_head_beats_goal_difference():
    # Argentina v Mozambique pattern: A and M level on 4 pts, M better GD, but A won the direct match.
    ms = pl.DataFrame([
        _m("A", "M", 2, 1), _m("U", "D", 1, 1),
        _m("A", "U", 0, 3), _m("M", "D", 4, 0),
        _m("A", "D", 3, 3), _m("M", "U", 2, 2),
    ])
    st = bracket.compute_standings(ms).sort("rank")
    order = st["team_id"].to_list()
    assert order.index("A") < order.index("M")


def _ko(rows):
    return pl.DataFrame([dict(match_id=m, stage=s, grp=None, home_id=h, away_id=a, home_goals=None, away_goals=None,
                              pens_home=None, pens_away=None, status="scheduled", kickoff_utc="2026-12-07T15:00:00")
                         for m, s, h, a in rows])


PLAYOFF = {"rounds": [
    {"stage": "1/4", "matchups": [
        {"drawOrder": 2, "homeTeamId": 3, "awayTeamId": 4, "matches": [{"matchId": 11}]},
        {"drawOrder": 1, "homeTeamId": 1, "awayTeamId": 2, "matches": [{"matchId": 10}]}]},
    {"stage": "1/2", "matchups": [{"drawOrder": 1, "tbdTeam1": True, "tbdTeam2": True, "matches": []}]},
]}


def test_draw_order_from_playoff():
    df = bracket.compute_bracket(_ko([("10", "qf", "1", "2"), ("11", "qf", "3", "4"), ("12", "sf", None, None)]), PLAYOFF)
    got = {r["match_id"]: r["draw_order"] for r in df.iter_rows(named=True)}
    assert got == {"10": 1, "11": 2, "12": None}


def test_next_slot():
    assert bracket.next_slot("r32", 3) == ("r16", 2, "home")
    assert bracket.next_slot("sf", 2) == ("final", 1, "away")
    assert bracket.next_slot("final", 1) is None


def test_missing_playoff_falls_back_to_match_order(caplog):
    df = bracket.compute_bracket(_ko([("11", "qf", "3", "4"), ("10", "qf", "1", "2")]))
    assert {r["match_id"]: r["draw_order"] for r in df.iter_rows(named=True)} == {"10": 1, "11": 2}
    assert "match id order" in caplog.text


def test_unmatched_match_takes_a_free_draw_order():
    po = {"rounds": [{"stage": "1/4", "matchups": [{"drawOrder": 1, "matches": [{"matchId": 11}]}]}]}
    df = bracket.compute_bracket(_ko([("10", "qf", "1", "2"), ("11", "qf", "3", "4")]), po)
    assert {r["match_id"]: r["draw_order"] for r in df.iter_rows(named=True)} == {"10": 2, "11": 1}


def test_final_draw_order_normalised():
    po = {"rounds": [{"stage": "final", "matchups": [{"drawOrder": -1, "matches": [{"matchId": 99}]}]}]}
    assert bracket.draw_orders(po)[0] == {"99": 1}
