import itertools

import numpy as np
import polars as pl
import pytest

from u17 import db
from u17.models import styles

STYLE = {
    "A": dict(possession=65, passes=600, accurate_passes=520, long_balls_accurate=25, opposition_half_passes=350,
              own_half_passes=250, total_shots=15, shots_inside_box=11, accurate_crosses=8, tackles=10, interceptions=6),
    "B": dict(possession=35, passes=260, accurate_passes=180, long_balls_accurate=55, opposition_half_passes=80,
              own_half_passes=180, total_shots=7, shots_inside_box=3, accurate_crosses=2, tackles=22, interceptions=14),
}


def build(tmp_path, drop_crosses_for=0, seed=3):
    rng = np.random.default_rng(seed)
    c = db.connect(tmp_path / "s.duckdb")
    db.init_schema(c)
    teams = [f"A{i}" for i in range(6)] + [f"B{i}" for i in range(6)]
    db.upsert(c, "teams", pl.DataFrame([dict(team_id=t, name=t) for t in teams]), ["team_id"])
    c.execute("create table nation_context (team_id varchar, confederation varchar)")
    c.executemany("insert into nation_context values (?, ?)", [(t, "UEFA" if t[0] == "A" else "CAF") for t in teams])
    matches, stats = [], []
    for k, (h, a) in enumerate(itertools.combinations(teams, 2)):
        if k % 2:
            continue
        mid = f"m{k}"
        matches.append(dict(match_id=mid, stage="group" if k < 40 else "r16", home_id=h, away_id=a, home_goals=1,
                            away_goals=1, status="finished"))
        for t in (h, a):
            for metric, v in STYLE[t[0]].items():
                if metric == "accurate_crosses" and t in teams[:drop_crosses_for]:
                    continue
                stats.append(dict(match_id=mid, team_id=t, source="fotmob", metric=metric,
                                  value=float(v * rng.uniform(0.9, 1.1))))
    db.upsert(c, "matches", pl.DataFrame(matches), ["match_id"])
    db.upsert(c, "team_match_stats", pl.DataFrame(stats), ["match_id", "team_id", "source", "metric"])
    return c


def style_map(c):
    return {r[0]: r[1:] for r in c.execute("select team_id, pc1, pc2, cluster from team_style_map").fetchall()}


def test_separated_styles_land_in_different_clusters(tmp_path):
    c = build(tmp_path)
    styles.run(c)
    m = style_map(c)
    a = {m[t][2] for t in m if t.startswith("A")}
    b = {m[t][2] for t in m if t.startswith("B")}
    assert a.isdisjoint(b)


def test_deterministic_for_fixed_seed(tmp_path):
    c = build(tmp_path)
    styles.run(c)
    first = style_map(c)
    styles.run(c)
    again = style_map(c)
    assert {t: v[2] for t, v in again.items()} == {t: v[2] for t, v in first.items()}
    for t in first:  # parallel aggregation can differ in the last float bits
        assert again[t][:2] == pytest.approx(first[t][:2], abs=1e-9)


def test_feature_missing_for_many_teams_dropped(tmp_path):
    c = build(tmp_path, drop_crosses_for=4)  # 4 of 12 teams > 25%
    styles.run(c)
    feats = {r[0] for r in c.execute("select distinct feature from team_style").fetchall()}
    assert "crosses" not in feats and "possession" in feats


def test_trends_by_confederation_and_stage(tmp_path):
    c = build(tmp_path)
    styles.run(c)
    t = {(r[0], r[1], r[2]): r[3] for r in c.execute(
        "select dimension, group_value, feature, mean from style_trends").fetchall()}
    assert t[("confederation", "UEFA", "possession")] > t[("confederation", "CAF", "possession")]
    assert ("stage", "group", "possession") in t and ("stage", "knockout", "possession") in t


def test_canonical_labels_number_clusters_by_first_appearance():
    assert styles.canonical_labels([4, 4, 1, 0, 1]).tolist() == [0, 0, 1, 2, 1]


def test_float_noise_does_not_change_clusters():
    import numpy as np

    rng = np.random.default_rng(0)
    centers = rng.normal(0, 3, size=(4, 5))
    z = np.vstack([c + rng.normal(0, 0.3, size=(6, 5)) for c in centers])
    noisy = z + rng.uniform(-1e-12, 1e-12, size=z.shape)  # last-bit noise, as parallel aggregation produces
    assert styles.fit_clusters(noisy).tolist() == styles.fit_clusters(z).tolist()


def _finish_tournament(c):
    ko = [("sf1", "sf", "A0", "B0", 2, 1), ("sf2", "sf", "A1", "B1", 0, 1), ("f", "final", "A0", "B1", 1, 0)]
    db.upsert(c, "matches", pl.DataFrame([dict(match_id=m, stage=s, home_id=h, away_id=a, home_goals=hg, away_goals=ag,
                                               status="finished") for m, s, h, a, hg, ag in ko]), ["match_id"])


def test_after_the_final_the_semi_finalists_are_compared_with_the_others(tmp_path):
    c = build(tmp_path)
    _finish_tournament(c)
    groups = styles.advanced_groups(c)
    assert {t for t, g in groups.items() if g == "semifinalists"} == {"A0", "B0", "A1", "B1"}
    assert groups["A2"] == "others"


def test_after_the_final_trends_use_the_semi_finalist_groups(tmp_path):
    c = build(tmp_path)
    _finish_tournament(c)
    styles.run(c)
    got = {r[0] for r in c.execute("select distinct group_value from style_trends where dimension = 'advanced'").fetchall()}
    assert got == {"semifinalists", "others"}


def test_during_the_knockouts_teams_still_in_are_compared_with_the_eliminated(tmp_path):
    c = build(tmp_path)
    db.upsert(c, "matches", pl.DataFrame([dict(match_id="sf1", stage="sf", home_id="A0", away_id="B0", status="scheduled")]),
              ["match_id"])
    groups = styles.advanced_groups(c)
    assert groups["A0"] == "alive" and groups["A2"] == "eliminated"
