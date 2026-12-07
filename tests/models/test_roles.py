import tomllib
from pathlib import Path

import polars as pl
import pytest

from u17 import db
from u17.models import roles


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "r.duckdb")
    db.init_schema(c)
    db.upsert(c, "players", pl.DataFrame([
        dict(player_id="a", name="A", team_id="T", usual_position=2),
        dict(player_id="b", name="B", team_id="T", usual_position=3),
        dict(player_id="g", name="G", team_id="T", usual_position=0),
    ]), ["player_id"])
    db.upsert(c, "lineups", pl.DataFrame([
        dict(match_id="m1", player_id="a", team_id="T", started=True, minutes=90, position_id=115),  # ST
        dict(match_id="m2", player_id="a", team_id="T", started=True, minutes=60, position_id=32),   # FB
        dict(match_id="m3", player_id="a", team_id="T", started=True, minutes=45, position_id=32),   # FB
        dict(match_id="m1", player_id="b", team_id="T", started=False, minutes=20, position_id=None),
    ]), ["match_id", "player_id"])
    return c


def role_of(con):
    return dict(con.execute("select player_id, role from player_roles").fetchall())


def test_role_by_most_minutes(con):
    roles.assign(con)
    assert role_of(con)["a"] == "FB"  # 105 minutes at 32 beat 90 at 115


def test_role_fallback_to_squad_position(con):
    roles.assign(con)
    r = role_of(con)
    assert r["b"] == "ST"  # only came on as a sub: squad position 3 = forward
    assert r["g"] == "GK"


@pytest.mark.parametrize("pos,role", [(11, "GK"), (32, "FB"), (38, "FB"), (35, "CB"), (34, "CB"), (51, "FB"),
                                      (65, "CM"), (74, "CM"), (72, "AM_W"), (85, "AM_W"), (103, "AM_W"),
                                      (105, "ST"), (115, "ST")])
def test_position_grid(pos, role):
    assert roles.role_for_position(pos) == role


def test_roles_config_uses_existing_fotmob_metrics():
    cfg = roles.load_config(Path("config/roles.toml"))
    assert set(cfg.weights) == {"GK", "CB", "FB", "CM", "AM_W", "ST"}
    known = set(roles.KNOWN_FOTMOB_METRICS) | set(roles.DERIVED_METRICS)
    for role, w in cfg.weights.items():
        assert w and set(w) <= known, role
    assert set(cfg.rate_metrics) <= known
    assert set(cfg.defensive_metrics) <= known
