import math

import numpy as np
import polars as pl
import pytest

from u17 import db
from u17.models import xg


def test_geometry_penalty_spot():
    # Penalty spot: 11 m out, centred. SofaScore x is % of pitch length from the goal line, y % of width.
    d, a = xg.geometry(np.array([11 / xg.PITCH_LENGTH * 100]), np.array([50.0]))
    assert d[0] == pytest.approx(11.0, abs=1e-6)
    assert a[0] == pytest.approx(2 * math.atan(xg.GOAL_WIDTH / 2 / 11), abs=1e-6)


def test_geometry_byline_has_tiny_angle():
    _, a = xg.geometry(np.array([0.5]), np.array([5.0]))
    assert 0 <= a[0] < 0.05


def _synthetic(n=4000, seed=0):
    rng = np.random.default_rng(seed)
    x = rng.uniform(2, 35, n)
    y = rng.uniform(20, 80, n)
    head = rng.random(n) < 0.15
    d, a = xg.geometry(x, y)
    logit = 0.4 - 0.13 * d + 1.0 * a - 0.8 * head
    goal = rng.random(n) < 1 / (1 + np.exp(-logit))
    return pl.DataFrame(dict(
        match_id=[f"m{i % 80}" for i in range(n)], x=x, y=y,
        body_part=np.where(head, "head", "right-foot"), situation=["assisted"] * n, goal=goal,
    ))


def test_model_monotone_and_header_penalty():
    m = xg.XGModel().fit(_synthetic())
    probe = pl.DataFrame(dict(x=[6.0, 20.0, 6.0], y=[50.0, 50.0, 50.0],
                              body_part=["right-foot", "right-foot", "head"],
                              situation=["assisted"] * 3))
    p = m.predict(probe)
    assert p[0] > p[1]  # closer is better
    assert p[2] < p[0]  # header worse than foot from the same spot
    assert np.all((p > 0) & (p < 1))


def test_penalty_is_constant():
    m = xg.XGModel().fit(_synthetic())
    p = m.predict(pl.DataFrame(dict(x=[10.5], y=[50.0], body_part=["right-foot"], situation=["penalty"])))
    assert p[0] == pytest.approx(xg.PENALTY_XG)


def test_cross_validation_groups_by_match_and_is_calibrated():
    df = _synthetic()
    rep = xg.cross_validate(df, n_splits=5)
    assert len(rep.oof) == df.height
    for train, test in rep.folds:
        assert not set(df["match_id"][train]) & set(df["match_id"][test])
    assert rep.log_loss < rep.baseline_log_loss
    assert rep.oof.sum() == pytest.approx(df["goal"].sum(), rel=0.1)
    assert len(rep.calibration) > 0


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "x.duckdb")
    db.init_schema(c)
    db.init_source_tables(c)
    db.upsert(c, "teams", pl.DataFrame([dict(team_id="A", name="Italy"), dict(team_id="B", name="Brazil")]),
              ["team_id"])
    db.upsert(c, "matches", pl.DataFrame([dict(match_id="m1", home_id="A", away_id="B", home_goals=2,
                                               away_goals=1, status="finished")]), ["match_id"])
    # SofaScore lists the match the other way round: Brazil at home.
    db.upsert(c, "ss_events", pl.DataFrame([dict(ss_event_id="e1", match_id="m1", home_name="Brazil U17",
                                                 away_name="Italy U17")]), ["ss_event_id"])
    c.execute("create table player_links (player_id varchar, ss_player_id varchar)")
    db.upsert(c, "player_links", pl.DataFrame([dict(player_id="pa", ss_player_id="sa"),
                                               dict(player_id="pb", ss_player_id="sb"),
                                               dict(player_id="pq", ss_player_id="sq")]), ["player_id"])
    db.upsert(c, "player_match_stats", pl.DataFrame([
        dict(match_id="m1", player_id=p, source="fotmob", metric="minutes_played", value=90.0, attempts=None)
        for p in ("pa", "pb", "pq")]), ["match_id", "player_id", "source", "metric"])
    db.upsert(c, "lineups", pl.DataFrame([dict(match_id="m1", player_id=p, team_id=t, minutes=90)
                                          for p, t in (("pa", "A"), ("pb", "B"), ("pq", "A"))]),
              ["match_id", "player_id"])
    rows = [  # is_home refers to SofaScore's home side (Brazil)
        ("s1", "sa", False, 8.0, 50.0, "assisted", "right-foot", "goal", "regular"),
        ("s2", "sa", False, 10.5, 50.0, "penalty", "right-foot", "goal", "penalty"),
        ("s3", "sb", True, 20.0, 40.0, "regular", "left-foot", "goal", "regular"),
        ("s4", "sb", True, 2.0, 50.0, "corner", "head", "goal", "own"),         # own goal: dropped
        ("s5", "sa", False, 10.5, 50.0, "shootout", "right-foot", "goal", "penalty"),  # shoot-out: dropped
        ("s6", "sb", True, 25.0, 30.0, "assisted", "right-foot", "miss", None),
    ]
    db.upsert(c, "ss_shots", pl.DataFrame([dict(shot_id=s, ss_event_id="e1", ss_player_id=p, is_home=h, minute=10,
                                                x=x, y=y, situation=si, body_part=b, outcome=o, goal_type=g)
                                           for s, p, h, x, y, si, b, o, g in rows]), ["shot_id"])
    return c


def test_run_writes_shots_and_totals(con):
    model = xg.XGModel().fit(_synthetic())
    xg.run(con, model=model)
    shots = dict(con.execute("select shot_id, team_id from shots where source = 'sofascore'").fetchall())
    assert set(shots) == {"s1", "s2", "s3", "s6"}
    assert shots["s1"] == "A" and shots["s3"] == "B"  # home/away resolved by team name, not position
    pen = con.execute("select xg from shots where shot_id = 's2'").fetchone()[0]
    assert pen == pytest.approx(xg.PENALTY_XG)

    tot = dict(con.execute("select player_id, xg from player_xg").fetchall())
    shot_sum = con.execute("select sum(xg) from shots where player_id = 'pa'").fetchone()[0]
    assert tot["pa"] == pytest.approx(shot_sum)
    npxg = con.execute("select npxg from player_xg where player_id = 'pa'").fetchone()[0]
    assert npxg == pytest.approx(shot_sum - xg.PENALTY_XG)

    # every linked player who played gets an xg row, zero when he did not shoot
    pms = dict(con.execute("select player_id, value from player_match_stats where source = 'xg' "
                           "and metric = 'xg'").fetchall())
    assert pms["pq"] == 0.0 and pms["pa"] == pytest.approx(shot_sum)

    team = {t: (f, a) for t, f, a in con.execute("select team_id, xg_for, xg_against from team_xg").fetchall()}
    assert team["A"][0] == pytest.approx(team["B"][1])
    tm = con.execute("select count(*) from team_match_xg").fetchone()[0]
    assert tm == 2
