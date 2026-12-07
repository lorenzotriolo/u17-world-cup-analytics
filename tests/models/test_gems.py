import json

import polars as pl
import pytest

from u17 import db
from u17.models import gems
from u17.models.roles import RolesConfig

CFG = RolesConfig(weights={"ST": {"goals": 1.5, "total_shots": 1.0, "touches_opp_box": 1.0, "assists": 0.5}},
                  rate_metrics=())
RULES = gems.GemRules(min_minutes=180, min_p_top20=0.5, min_obscurity=0.6)


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "g.duckdb")
    db.init_schema(c)
    people = {  # pid: (minutes, p_top20, obscurity total)
        "cameo": (90, 0.99, 0.9),
        "famous": (360, 0.95, 0.2),
        "gem": (270, 0.8, 0.8),
        "average": (360, 0.1, 0.9),
    }
    stats = []
    for pid, (mins, *_ ) in people.items():
        for k, chunk in enumerate(range(0, mins, 90)):
            stats.append(dict(match_id=f"m{k}", player_id=pid, source="fotmob", metric="minutes_played",
                              value=float(min(90, mins - chunk))))
    db.upsert(c, "player_match_stats", pl.DataFrame(stats), ["match_id", "player_id", "source", "metric"])
    db.replace(c, "player_performance", pl.DataFrame(dict(
        player_id=list(people), role=["ST"] * 4, score_mean=[1.0] * 4, score_lo90=[0.0] * 4, score_hi90=[2.0] * 4,
        p_top20=[v[1] for v in people.values()])))
    db.replace(c, "player_obscurity", pl.DataFrame(dict(
        player_id=list(people), nation=[0.9, 0.1, 0.95, 0.9], club=[0.75, 0.0, 0.75, 0.75],
        media=[0.5, 0.2, 0.4, 0.5], total=[v[2] for v in people.values()])))
    z = []
    for pid in people:
        for m, v in {"goals": 0.5, "total_shots": 2.0, "touches_opp_box": 1.0, "assists": -0.3}.items():
            z.append(dict(player_id=pid, role="ST", metric=m, z_mean=v))
    db.replace(c, "player_metric_z", pl.DataFrame(z))
    return c


def table(con):
    return {r[0]: r for r in con.execute(
        "select player_id, role, minutes, p_top20, obscurity, gem, reasons from hidden_gems").fetchall()}


def test_under_180_minutes_never_gem(con):
    gems.run(con, RULES, CFG)
    assert table(con)["cameo"][5] is False


def test_high_performance_low_obscurity_listed_not_gem(con):
    gems.run(con, RULES, CFG)
    t = table(con)
    assert "famous" in t and t["famous"][5] is False
    assert t["gem"][5] is True and t["average"][5] is False
    assert t["gem"][2] == 270


def test_reasons_for_every_gem(con):
    gems.run(con, RULES, CFG)
    for pid, row in table(con).items():
        if row[5]:
            reasons = json.loads(row[6])
            metrics = [r["metric"] for r in reasons if r["kind"] == "metric"]
            assert metrics == ["total_shots", "touches_opp_box", "goals"]  # z × weight: 2.0, 1.0, 0.75
            assert {r["component"] for r in reasons if r["kind"] == "obscurity"} == {"nation", "club"}
