import polars as pl

from u17 import db
from u17.models import lineups

ITA_4132 = [11, 32, 34, 36, 38, 65, 83, 85, 87, 104, 106]
ITA_4312 = [11, 32, 34, 36, 38, 63, 65, 67, 85, 104, 106]


def test_formation_counts_players_per_line_from_the_back():
    assert lineups.formation(ITA_4132) == "4-1-3-2"
    assert lineups.formation(ITA_4312) == "4-3-1-2"
    assert lineups.formation([11, 32, 34, 36, 38, 63, 67, 75, 92, 95, 98]) == "4-2-1-3"


def starters(match, team, players_positions, minutes=90):
    return [dict(match_id=match, team_id=team, player_id=p, started=True, minutes=minutes, position_id=pos)
            for p, pos in players_positions]


def setup(tmp_path, rows):
    c = db.connect(tmp_path / "l.duckdb")
    db.replace(c, "lineups", pl.DataFrame(rows))
    return c


def test_most_used_formation_and_most_frequent_starter_per_position(tmp_path):
    base = [(f"p{pos}", pos) for pos in ITA_4132]
    m3 = [(p, pos) for p, pos in base if pos != 104] + [("sub", 104)]  # p104 rested once
    other = [(f"p{pos}", pos) for pos in ITA_4312]
    rows = starters("m1", "ITA", base) + starters("m2", "ITA", base) + starters("m3", "ITA", m3) + starters("m4", "ITA", other)
    c = setup(tmp_path, rows)
    lineups.run(c)
    f = dict(c.execute("select formation, matches from team_formation where team_id = 'ITA'").fetchall())
    assert f == {"4-1-3-2": 3, "4-3-1-2": 1}
    xi = dict(c.execute("select position_id, player_id from team_lineup where team_id = 'ITA'").fetchall())
    assert c.execute("select distinct formation from team_lineup").fetchall() == [("4-1-3-2",)]
    assert len(xi) == 11 and xi[104] == "p104" and xi[11] == "p11"


def test_a_player_fills_one_slot_only(tmp_path):
    """The same player started on the left in two matches and on the right in one: he takes the left slot, and the
    right goes to the player who started there next most often."""
    rows = []
    for m, (left, right) in enumerate([("a", "b"), ("a", "b"), ("c", "a")]):
        filler = [(f"x{pos}", pos) for pos in ITA_4132 if pos not in (104, 106)]
        rows += starters(f"m{m}", "ITA", filler + [(left, 104), (right, 106)])
    c = setup(tmp_path, rows)
    lineups.run(c)
    xi = dict(c.execute("select position_id, player_id from team_lineup where team_id = 'ITA'").fetchall())
    assert xi[104] == "a" and xi[106] == "b"


def test_every_position_is_filled_when_players_swapped_places(tmp_path):
    """Montenegro's case: in two 4-4-2 matches three players swapped places, each start counts once, and a slot
    must not be left empty while unused starters remain."""
    back = [("gk", 11), ("d1", 32), ("d2", 34), ("d3", 36), ("d4", 38), ("m1", 72), ("m2", 74), ("st", 104)]
    rows = (starters("g1", "MNE", back + [("x", 76)]) + starters("g1", "MNE", [("y", 78), ("z", 106)], minutes=60)
            + starters("g2", "MNE", back + [("z", 78)]) + starters("g2", "MNE", [("w", 76), ("x", 106)], minutes=60))
    c = setup(tmp_path, rows)
    lineups.run(c)
    xi = dict(c.execute("select position_id, player_id from team_lineup where team_id = 'MNE'").fetchall())
    assert len(xi) == 11 and len(set(xi.values())) == 11
    assert {xi[76], xi[78], xi[106]} <= {"x", "y", "z", "w"}


# ---- best XI per team: the most used formation, filled with the best tournament ratings that fit each position

ROLES_AT = {11: {"GK"}, 32: {"FB"}, 34: {"CB"}, 36: {"CB"}, 38: {"FB"}, 65: {"CM"}, 83: {"AM_W"}, 85: {"AM_W"},
            87: {"AM_W"}, 104: {"ST"}, 106: {"ST"}}


def player(pid, role, rating, **starts):
    return dict(player_id=pid, role=role, rating=rating, starts={int(k[1:]): v for k, v in starts.items()})


def full_side():
    return [player(f"p{pos}", next(iter(ROLES_AT[pos])), 0.0, **{f"s{pos}": 5}) for pos in ITA_4132]


def test_best_xi_prefers_the_better_rating_over_the_regular_starter():
    side = full_side() + [player("sub_st", "ST", 1.2, s104=1)]
    xi = dict(lineups.best_xi(ITA_4132, side, ROLES_AT))
    assert xi[104] == "sub_st" or xi[106] == "sub_st"
    assert len(set(xi.values())) == 11


def test_best_xi_keeps_players_in_positions_of_their_role_or_where_they_started():
    """A centre-back rated higher than every striker does not play up front; a midfielder who started at
    full-back can be picked there."""
    side = full_side() + [player("big_cb", "CB", 3.0, s34=1), player("cm_at_fb", "CM", 2.0, s32=2)]
    xi = dict(lineups.best_xi(ITA_4132, side, ROLES_AT))
    assert "big_cb" in (xi[34], xi[36])
    assert xi[32] == "cm_at_fb" or xi[38] == "cm_at_fb"
    assert xi[104] != "big_cb" and xi[106] != "big_cb"


def test_best_xi_fills_every_position_even_without_a_fitting_player():
    side = [p for p in full_side() if p["player_id"] != "p11"] + [player("unrated", "CB", None, s36=1)]
    xi = dict(lineups.best_xi(ITA_4132, side, ROLES_AT))
    assert set(xi) == set(ITA_4132)
    assert len(set(xi.values())) == 11
