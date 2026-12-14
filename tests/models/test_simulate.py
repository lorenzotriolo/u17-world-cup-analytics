import datetime as dt
import itertools
import json

import duckdb
import numpy as np
import pytest

from u17 import db
from u17.models import simulate as sim
from u17.models.team_bayes import Checkpoint, Posterior

GROUPS = "ABCDEFGHIJKL"
DAY0 = dt.datetime(2026, 11, 3, 12)


def _team(g, k):
    return f"{g}{k}"


def _r32_template():
    """(draw_order, home, away) with home/away as (rank, group): winners A-H meet thirds of E-L."""
    pairs = [((1, w), (3, t)) for w, t in zip("ABCDEFGH", "EFGHIJKL")]
    pairs += [((1, w), (2, r)) for w, r in zip("IJKL", "ABCD")]
    pairs += [((2, a), (2, b)) for a, b in ("EF", "GH", "IJ", "KL")]
    return [(d + 1, h, a) for d, (h, a) in enumerate(pairs)]


def _make(con, played: str = "none"):
    """Synthetic 48-team tournament. `played`: none | groups | r32 | all."""
    db.init_schema(con)
    teams, matches, bracket = [], [], []
    for g in GROUPS:
        for k in range(1, 5):
            teams.append((_team(g, k), _team(g, k), _team(g, k), g, None, None, None))
    fin = played != "none"
    n = 0
    for gi, g in enumerate(GROUPS):
        for rd, (i, j) in enumerate([(1, 2), (3, 4), (1, 3), (2, 4), (1, 4), (2, 3)]):
            # team k beats every team with a larger k; thirds of E-L win by more (they qualify)
            margin = 3 if (g in "EFGHIJKL" and i == 3) else 1
            n += 1
            matches.append((f"g{n}", "group", str(rd // 2 + 1), g, DAY0 + dt.timedelta(days=rd // 2, hours=gi),
                            _team(g, i), _team(g, j), margin if fin else None, 0 if fin else None, False,
                            None, None, "finished" if fin else "scheduled"))
    ko_day = DAY0 + dt.timedelta(days=10)
    winners = {}
    for d, (hr, hg_), (ar, ag_) in _r32_template():
        h, a = _team(hg_, hr), _team(ag_, ar)
        done = played in ("r32", "all")
        mid = f"r32_{d}"
        matches.append((mid, "r32", "16th Finals", None, ko_day + dt.timedelta(hours=d), h, a,
                        1 if done else None, 0 if done else None, False, None, None,
                        "finished" if done else "scheduled"))
        bracket.append((mid, "r32", h if played != "none" else None, a if played != "none" else None,
                        h if done else None, d))
        winners[("r32", d)] = h
    stages = [("r16", 8), ("qf", 4), ("sf", 2), ("final", 1)]
    prev = "r32"
    for si, (st, cnt) in enumerate(stages):
        for d in range(1, cnt + 1):
            h, a = winners.get((prev, 2 * d - 1)), winners.get((prev, 2 * d))
            done = played == "all"
            mid = f"{st}_{d}"
            known = played in ("r32", "all")
            matches.append((mid, st, st, None, ko_day + dt.timedelta(days=2 * (si + 1), hours=d),
                            h if known else None, a if known else None, 1 if done else None, 0 if done else None,
                            False, None, None, "finished" if done else "scheduled"))
            bracket.append((mid, st, h if known else None, a if known else None, h if done else None, d))
            winners[(st, d)] = h if played == "all" else None
        prev = st
    matches.append(("third", "third", "third", None, ko_day + dt.timedelta(days=9), None, None, None, None,
                    False, None, None, "scheduled"))
    bracket.append(("third", "third", None, None, None, None))
    con.executemany("insert into teams values (?,?,?,?,?,?,?)", teams)
    con.executemany("insert into matches values (?,?,?,?,?,?,?,?,?,?,?,?,?)", matches)
    con.executemany("insert into bracket values (?,?,?,?,?,?)", bracket)


def _flat_post(draws=50, strengths=None):
    ids = [_team(g, k) for g in GROUPS for k in range(1, 5)]
    att = np.zeros((draws, len(ids)))
    if strengths:
        for t, v in strengths.items():
            att[:, ids.index(t)] = v
    return Posterior(ids, np.full(draws, np.log(1.3)), att, np.zeros_like(att))


@pytest.fixture
def con(tmp_path):
    c = duckdb.connect(str(tmp_path / "t.duckdb"))
    yield c
    c.close()


def test_knockout_draw_goes_to_coin_flip():
    rng = np.random.default_rng(0)
    lam = np.full(20000, 1.2)
    hg, ag, side = sim.play(lam, lam, rng, knockout=True)
    assert set(np.unique(side)) == {0, 1}
    assert abs(side.mean() - 0.5) < 0.02
    draws = hg == ag
    assert draws.any() and abs(side[draws].mean() - 0.5) < 0.03
    _, _, gside = sim.play(lam, lam, rng, knockout=False)
    assert (gside == -1).any()  # group matches can be drawn


def test_group_tiebreak_h2h():
    one = lambda v: np.array([v])  # noqa: E731
    # A and B both on 6 points; B beat A, A has the better goal difference -> B first
    results = [(0, 1, one(0), one(1)), (0, 2, one(5), one(0)), (0, 3, one(5), one(0)),
               (1, 2, one(1), one(0)), (1, 3, one(0), one(1)), (2, 3, one(0), one(0))]
    order = sim.group_table(4, results, np.random.default_rng(0))
    assert order[0].tolist()[:2] == [1, 0]


def test_assign_thirds_dead_end_resolved():
    # greedy: third of X takes slot 1 (opp B), third of Y slot 2 (opp X)... last third (from C) only has slot opp C
    thirds = [("tX", "X"), ("tY", "Y"), ("tC", "C")]
    slots = [(1, "B"), (2, "X"), (3, "C")]
    got = sim.assign_thirds(thirds, slots)
    assert sorted(got) == [1, 2, 3]
    group_of, opp = dict(thirds), dict(slots)
    assert all(group_of[t] != opp[d] for d, t in got.items())
    assert set(got.values()) == set(group_of)


def test_assign_thirds_impossible_allows_same_group():
    got = sim.assign_thirds([("t1", "A"), ("t2", "A")], [(1, "A"), (2, "A")])
    assert sorted(got.values()) == ["t1", "t2"]


def test_assign_thirds_depends_on_the_set_of_groups_not_their_ranking():
    """As in FIFA's table: which groups the thirds come from decides the slots, not how they ranked."""
    slots = [(1, "A"), (2, "B"), (3, "C"), (4, "D")]
    a = sim.assign_thirds([("tB", "B"), ("tA", "A"), ("tD", "D"), ("tC", "C")], slots)
    b = sim.assign_thirds([("tD", "D"), ("tC", "C"), ("tB", "B"), ("tA", "A")], slots)
    assert a == b
    sim._assign_positions.cache_clear()
    sim.assign_thirds([("tB", "B"), ("tA", "A")], slots[:2])
    sim.assign_thirds([("tA", "A"), ("tB", "B")], slots[:2])
    assert sim._assign_positions.cache_info().currsize == 1


def test_odds_sum_and_eliminated_teams(con):
    _make(con, played="r32")
    res = sim.simulate_from(con, _flat_post(), None, n=4000, seed=1)
    odds = res.odds()
    assert abs(sum(o["p_win"] for o in odds) - 1) < 1e-9
    out = {o["team_id"]: o for o in odds}
    assert out["F2"]["p_win"] == 0  # lost in the round of 32 (synthetic: home always won)
    assert out["A4"]["p_r32"] == 0  # did not leave its group
    assert out["A1"]["p_r16"] == 1


def test_from_start_simulates_groups_and_thirds(con):
    _make(con, played="groups")
    res = sim.simulate_from(con, _flat_post(), DAY0 - dt.timedelta(days=1), n=3000, seed=2)
    odds = {o["team_id"]: o for o in res.odds()}
    assert abs(sum(o["p_r32"] for o in odds.values()) - 32) < 1e-9
    assert 0 < odds["A4"]["p_r32"] < 1  # anything can happen when nothing is played yet


def test_finished_tournament_is_certain(con):
    _make(con, played="all")
    odds = {o["team_id"]: o for o in sim.simulate_from(con, _flat_post(), None, n=500, seed=3).odds()}
    assert odds["A1"]["p_win"] == 1
    assert sum(o["p_win"] for o in odds.values()) == 1


def test_seeded_determinism(con, tmp_path):
    _make(con, played="r32")
    a = sim.simulate_from(con, _flat_post(), None, n=1000, seed=5).odds()
    b = sim.simulate_from(con, _flat_post(), None, n=1000, seed=5).odds()
    assert a == b


def test_samples_shape(con):
    _make(con, played="r32")
    res = sim.simulate_from(con, _flat_post(), None, n=800, seed=4)
    samples = res.samples(500)
    assert len(samples) == 500
    stages = {(m[0], m[1]) for m in samples[0]}
    assert {("r16", d) for d in range(1, 9)} <= stages and ("final", 1) in stages and ("third", 1) in stages
    assert not any(m[0] == "r32" for m in samples[0])  # played matches are not in "today" samples
    final = next(m for m in samples[0] if m[0] == "final")
    assert final[6] in (final[2], final[3])
    json.dumps(samples)  # plain JSON types


def test_run_writes_tables(con, tmp_path, monkeypatch):
    _make(con, played="r32")
    from u17.models import team_bayes

    monkeypatch.setattr(team_bayes, "posterior", lambda *a, **k: _flat_post())
    sim.run(con, n=600, samples=50, cache_dir=tmp_path)
    have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
    assert {"sim_odds", "sim_slots", "sim_race", "sim_surprise", "sim_samples"} <= have
    cps = [r[0] for r in con.execute("select distinct checkpoint from sim_race").fetchall()]
    assert "pre" in cps
    assert con.execute("select count(*) from sim_samples where mode='start'").fetchone()[0] == 50
    s = dict(con.execute("select team_id, reached_stage from sim_surprise").fetchall())
    assert s["A1"] == 2 and s["A4"] == 0 and s["F2"] == 1


def test_site_export_compacts_samples(con, tmp_path, monkeypatch):
    _make(con, played="r32")
    from u17.models import team_bayes
    from u17.site_export import _samples

    monkeypatch.setattr(team_bayes, "posterior", lambda *a, **k: _flat_post())
    sim.run(con, n=200, samples=20, cache_dir=tmp_path)
    s = _samples(con)
    assert len(s["start"]) == 20 and len(s["today"]) == 20
    st, d, h, a, hg, ag, w = s["start"][0][-1]
    assert isinstance(h, int) and s["teams"][h]
    groups = [m for m in s["start"][0] if m[0] == "group"]
    assert len(groups) == 72 and all(m[6] in (m[2], m[3], -1) for m in groups)


def test_saved_template_gives_odds_during_group_stage(con, tmp_path, monkeypatch):
    """The round-of-32 shape is fixed: saved once, it lets the simulation run before the groups end."""
    monkeypatch.setattr(sim, "TEMPLATE_FALLBACK", tmp_path / "missing.csv")
    path = tmp_path / "r32_template.csv"
    _make(con, played="groups")
    sim.save_template(con, path)
    con.close()
    c2 = duckdb.connect(str(tmp_path / "open.duckdb"))
    _make(c2, played="none")
    with pytest.raises(LookupError):
        sim.simulate_from(c2, _flat_post(), None, n=200, seed=1)
    res = sim.simulate_from(c2, _flat_post(), None, n=2000, seed=1, template=path)
    odds = {o["team_id"]: o for o in res.odds()}
    assert abs(sum(o["p_r32"] for o in odds.values()) - 32) < 1e-9
    assert abs(sum(o["p_win"] for o in odds.values()) - 1) < 1e-9
    assert 0 < odds["A4"]["p_r32"] < 1
    c2.close()


def test_run_during_group_stage_without_template_does_not_raise(con, tmp_path, monkeypatch):
    _make(con, played="none")
    from u17.models import team_bayes

    monkeypatch.setattr(team_bayes, "posterior", lambda *a, **k: _flat_post())
    monkeypatch.setattr(sim, "TEMPLATE_FALLBACK", tmp_path / "missing.csv")
    sim.run(con, n=200, samples=10, cache_dir=tmp_path)  # logs and writes nothing, never raises


def test_run_saves_template_when_known(con, tmp_path, monkeypatch):
    _make(con, played="r32")
    from u17.models import team_bayes

    monkeypatch.setattr(team_bayes, "posterior", lambda *a, **k: _flat_post())
    sim.run(con, n=200, samples=10, cache_dir=tmp_path)
    assert (tmp_path / "r32_template.csv").read_text().count("\n") == 33  # header + 32 slots


def test_run_writes_the_bayesian_strength_of_the_tournament_teams(con, tmp_path, monkeypatch):
    """The paper ranks teams by the last posterior's mean: the site must show the same table."""
    _make(con, played="r32")
    from u17.models import team_bayes

    post = _flat_post(strengths={"A1": 0.4, "B2": -0.2})
    post = Posterior(post.team_ids + ["XX"], post.mu, np.hstack([post.att, np.ones((len(post.mu), 1))]),
                     np.hstack([post.de, np.ones((len(post.mu), 1))]))
    post.de[:, post.team_ids.index("A1")] = 0.1
    monkeypatch.setattr(team_bayes, "posterior", lambda *a, **k: post)
    sim.run(con, n=200, samples=5, cache_dir=tmp_path)
    rows = {r[0]: r[1:] for r in con.execute("select team_id, attack, defense, overall from team_strength_bayes").fetchall()}
    assert "XX" not in rows and len(rows) == 48  # only teams of this tournament
    assert rows["A1"] == pytest.approx((0.4, 0.1, 0.5))
    assert rows["B2"] == pytest.approx((-0.2, 0.0, -0.2))


def test_bayesian_strength_is_exported_to_the_site():
    from u17.export import DERIVED_TABLES

    assert "team_strength_bayes" in DERIVED_TABLES
