import numpy as np
import polars as pl
import pytest

from u17 import db
from u17.models import performance
from u17.models.roles import RolesConfig


def setup(tmp_path, players, metrics, seed=0, dominant=None):
    """players: {pid: role}; draws ~ N(1, 0.3) per metric, `dominant` gets +2 on every metric."""
    rng = np.random.default_rng(seed)
    c = db.connect(tmp_path / "p.duckdb")
    rows = []
    for pid in players:
        for m in metrics:
            base = 3.0 if pid == dominant else 1.0
            for d in range(50):
                rows.append(dict(player_id=pid, metric=m, draw=d, value=float(base + rng.normal(0, 0.3))))
    db.replace(c, "player_metric_draws", pl.DataFrame(rows))
    db.replace(c, "player_roles", pl.DataFrame(dict(player_id=list(players), role=list(players.values()))))
    return c


def perf(c):
    return {r[0]: r for r in c.execute("select player_id, role, score_mean, score_lo90, score_hi90, p_top20 "
                                       "from player_performance").fetchall()}


def test_dominant_player_p_top20_high(tmp_path):
    players = {f"s{i}": "ST" for i in range(10)}
    c = setup(tmp_path, players, ["goals", "total_shots"], dominant="s3")
    performance.run(c, RolesConfig(weights={"ST": {"goals": 1.0, "total_shots": 1.0}}, rate_metrics=()))
    p = perf(c)
    assert p["s3"][5] > 0.9
    assert p["s3"][2] == max(v[2] for v in p.values())


def test_doubling_weight_changes_order(tmp_path):
    c = db.connect(tmp_path / "w.duckdb")
    rows = []
    vals = {"a": {"goals": 2.0, "total_shots": 1.0}, "b": {"goals": 1.0, "total_shots": 2.0},
            "c": {"goals": 0.8, "total_shots": 1.5}, "d": {"goals": 2.2, "total_shots": 1.5}}
    for pid, mv in vals.items():
        for m, v in mv.items():
            rows += [dict(player_id=pid, metric=m, draw=d, value=v) for d in range(10)]
    db.replace(c, "player_metric_draws", pl.DataFrame(rows))
    db.replace(c, "player_roles", pl.DataFrame(dict(player_id=list(vals), role=["ST"] * 4)))
    performance.run(c, RolesConfig(weights={"ST": {"goals": 1.0, "total_shots": 1.0}}, rate_metrics=()))
    before = perf(c)
    assert before["b"][2] > before["a"][2]
    performance.run(c, RolesConfig(weights={"ST": {"goals": 2.0, "total_shots": 1.0}}, rate_metrics=()))
    after = perf(c)
    assert after["a"][2] > after["b"][2]


def test_scores_only_within_role(tmp_path):
    players = {**{f"s{i}": "ST" for i in range(5)}, **{f"g{i}": "GK" for i in range(5)}}
    c = setup(tmp_path, players, ["goals", "saves"])
    cfg = RolesConfig(weights={"ST": {"goals": 1.0}, "GK": {"saves": 1.0}}, rate_metrics=())
    performance.run(c, cfg)
    p = perf(c)
    assert {v[1] for k, v in p.items() if k.startswith("g")} == {"GK"}
    assert all(v[1] == "ST" for k, v in p.items() if k.startswith("s"))
    # each role's scores are z-scores within that role: mean ≈ 0
    for role in ("ST", "GK"):
        assert abs(np.mean([v[2] for v in p.values() if v[1] == role])) < 1e-6


def test_metric_z_written_for_gem_reasons(tmp_path):
    players = {f"s{i}": "ST" for i in range(6)}
    c = setup(tmp_path, players, ["goals", "total_shots"], dominant="s0")
    performance.run(c, RolesConfig(weights={"ST": {"goals": 1.0, "total_shots": 1.0}}, rate_metrics=()))
    z = dict(c.execute("select metric, z_mean from player_metric_z where player_id = 's0'").fetchall())
    assert set(z) == {"goals", "total_shots"} and min(z.values()) > 1.5
