import polars as pl
import pytest

from u17 import db
from u17.models import opponent


def build(tmp_path, results, ranks):
    c = db.connect(tmp_path / "o.duckdb")
    db.init_schema(c)
    c.execute("create table nation_context (team_id varchar, fifa_rank integer)")
    c.executemany("insert into nation_context values (?, ?)", list(ranks.items()))
    db.upsert(c, "teams", pl.DataFrame([dict(team_id=t, name=t) for t in ranks]), ["team_id"])
    rows = [dict(match_id=f"m{i}", stage="group", home_id=h, away_id=a, home_goals=hg, away_goals=ag,
                 status="finished") for i, (h, a, hg, ag) in enumerate(results)]
    if rows:
        db.upsert(c, "matches", pl.DataFrame(rows), ["match_id"])
    return c


def strength(c):
    return {r[0]: r[1:] for r in c.execute("select team_id, attack, defense, overall from team_strength").fetchall()}


RANKS = {"A": 50, "B": 50, "C": 50, "D": 50}


def test_opponent_strong_team_ranks_above_weak(tmp_path):
    res = [("A", "B", 4, 0), ("A", "C", 3, 0), ("A", "D", 5, 1), ("B", "C", 1, 1), ("B", "D", 1, 0), ("C", "D", 2, 2)]
    c = build(tmp_path, res, RANKS)
    opponent.fit(c)
    s = strength(c)
    assert max(s, key=lambda t: s[t][2]) == "A"


def test_20_0_team_has_lowest_defense(tmp_path):
    res = [("A", "B", 20, 0), ("C", "D", 1, 1), ("A", "C", 1, 1), ("B", "D", 0, 1)]
    c = build(tmp_path, res, RANKS)
    opponent.fit(c)
    s = strength(c)
    assert min(s, key=lambda t: s[t][1]) == "B"


def test_prior_dominates_with_no_games(tmp_path):
    ranks = {"A": 1, "B": 50, "C": 50, "E": 150}
    c = build(tmp_path, [("A", "B", 2, 1), ("B", "C", 1, 1)], ranks)
    opponent.fit(c, beta=0.3, ridge=2.0)
    s = strength(c)
    p = opponent.prior(ranks, beta=0.3)
    assert s["E"][0] == pytest.approx(p["E"], abs=1e-4)
    assert s["E"][1] == pytest.approx(p["E"], abs=1e-4)
    assert p["A"] > p["B"] > p["E"]


def test_penalty_shootout_goals_ignored(tmp_path):
    c = build(tmp_path, [("A", "B", 1, 1)], RANKS)
    c.execute("update matches set pens_home = 5, pens_away = 4")
    opponent.fit(c)
    s = strength(c)
    assert s["A"][0] == pytest.approx(s["B"][0], abs=1e-6)
