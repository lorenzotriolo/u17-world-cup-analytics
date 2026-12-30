"""The checks behind the paper's caveats (report/checks.py)."""
import importlib.util
from pathlib import Path

import numpy as np

spec = importlib.util.spec_from_file_location("checks", Path(__file__).parents[1] / "report" / "checks.py")
ck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ck)


def test_ranking_record_counts_winners_and_shootouts():
    rank = {"A": 1, "B": 5, "C": 20}
    games = [("A", "B", 2, 0, None, None, "group"),   # better team wins
             ("C", "A", 1, 0, None, None, "group"),   # upset
             ("A", "C", 1, 1, None, None, "group"),   # draw: not a decided match
             ("B", "C", 0, 0, 3, 4, "r32")]           # knocked out on penalties: no winner in 90', upset
    assert ck.ranking_record(games, rank) == dict(won=1, decided=2, advanced=0, knockout=1)


def test_equal_players_draw_from_the_role_rate():
    rng = np.random.default_rng(1)
    n = np.full(20_000, 2.0)
    assert abs(ck.equal_players(rng, n, 1.5, "count").mean() - 3.0) < 0.05
    xg = ck.equal_players(rng, n, 1.5, "count", dispersion=0.3)
    assert abs(xg.mean() - 3.0) < 0.05 and abs(xg.var() / xg.mean() - 0.3) < 0.03
    assert ck.equal_players(rng, np.full(100, 10.0), 0.8, "rate").max() <= 10
