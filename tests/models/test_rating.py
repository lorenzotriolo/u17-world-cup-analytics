import polars as pl
import pytest

from u17.models import rating
from u17.models.roles import load_config


def frame(rows):
    """rows: (player_id, metric, y, n); n = exposure in 90-minute units, attempts, or expected goals."""
    return pl.DataFrame(rows, schema=["player_id", "metric", "y", "n"], orient="row")


def minutes(d):
    return pl.DataFrame(dict(player_id=list(d), minutes=[float(v) for v in d.values()]))


def by_id(df):
    return {r["player_id"]: r for r in df.iter_rows(named=True)}


def test_more_goals_in_the_same_minutes_rate_higher():
    mins = {"a": 360, "b": 360, "c": 360, "d": 360}
    f = frame([(p, "goals", g, 4.0) for p, g in zip(mins, [5, 1, 2, 1])])
    r = by_id(rating.role_rating(f, minutes(mins), {"goals": 1.0}, {"goals": "count"}))
    assert r["a"]["rating"] == max(x["rating"] for x in r.values())


def test_same_rate_over_more_minutes_rates_higher():
    """Half of the rating is the total: the same scoring rate over twice the minutes is a bigger tournament."""
    mins = {"long": 720, "short": 360, "x": 360, "y": 360}
    f = frame([("long", "goals", 8, 8.0), ("short", "goals", 4, 4.0), ("x", "goals", 1, 4.0), ("y", "goals", 0, 4.0)])
    r = by_id(rating.role_rating(f, minutes(mins), {"goals": 1.0}, {"goals": "count"}))
    assert r["long"]["rating"] > r["short"]["rating"]
    assert r["long"]["per90"] == pytest.approx(r["short"]["per90"], abs=0.35)


def test_few_minutes_are_pulled_towards_the_role_average():
    """Two matches of role-average production are added before dividing: one lucky match is not a rate of 3/90."""
    mins = {"one": 90, "many": 900, "m1": 450, "m2": 450}
    f = frame([("one", "goals", 3, 1.0), ("many", "goals", 30, 10.0), ("m1", "goals", 2, 5.0), ("m2", "goals", 1, 5.0)])
    r = by_id(rating.role_rating(f, minutes(mins), {"goals": 1.0}, {"goals": "count"}, min_minutes=90))
    assert r["one"]["per90"] < r["many"]["per90"]


def test_rates_use_attempts_and_ignore_volume():
    mins = {"a": 360, "b": 360, "c": 360}
    f = frame([("a", "accurate_passes", 90, 100), ("b", "accurate_passes", 60, 100), ("c", "accurate_passes", 75, 100)])
    r = by_id(rating.role_rating(f, minutes(mins), {"accurate_passes": 1.0}, {"accurate_passes": "rate"}))
    assert r["a"]["rating"] > r["c"]["rating"] > r["b"]["rating"]


def test_goals_prevented_rewards_conceding_less_than_expected():
    mins = {"good": 450, "bad": 450, "mid": 450}
    f = frame([("good", "shot_stopping", 2, 6.0), ("bad", "shot_stopping", 8, 6.0), ("mid", "shot_stopping", 6, 6.0)])
    r = by_id(rating.role_rating(f, minutes(mins), {"shot_stopping": 1.0}, {"shot_stopping": "stopping"}))
    assert r["good"]["rating"] > r["mid"]["rating"] > r["bad"]["rating"]


def test_players_below_the_minutes_floor_are_left_out():
    mins = {"a": 360, "b": 360, "c": 45}
    f = frame([("a", "goals", 2, 4.0), ("b", "goals", 1, 4.0), ("c", "goals", 1, 0.5)])
    out = rating.role_rating(f, minutes(mins), {"goals": 1.0}, {"goals": "count"}, min_minutes=90)
    assert set(out["player_id"]) == {"a", "b"}


def test_rating_weights_add_output_to_attacking_roles():
    cfg = load_config()
    st, am = cfg.rating_weights("ST"), cfg.rating_weights("AM_W")
    assert st["goals"] > cfg.weights["ST"]["goals"] and st["assists"] > 0
    assert am["goals"] > 0 and am["chances_created"] == cfg.weights["AM_W"]["chances_created"]
    assert cfg.rating_weights("CM") == cfg.weights["CM"]


def match_rows(rows):
    """rows: (player_id, match_id, y, n), one per player-match."""
    return pl.DataFrame(rows, schema=["player_id", "match_id", "y", "n"], orient="row")


def test_knockout_matches_weigh_more_than_group_matches():
    """A goal in the final counts more than a goal in the group stage, everything else equal."""
    stage = {"g1": "group", "g2": "group", "f": "final"}
    rows = match_rows([("final_scorer", "g1", 0, 1.0), ("final_scorer", "f", 1, 1.0),
                       ("group_scorer", "g1", 1, 1.0), ("group_scorer", "f", 0, 1.0),
                       ("x", "g1", 0, 1.0), ("x", "g2", 0, 1.0), ("y", "g1", 0, 1.0), ("y", "f", 0, 1.0)])
    tot = rating.weighted_totals(rows, stage).with_columns(pl.lit("goals").alias("metric"))
    r = by_id(rating.role_rating(tot, minutes({p: 180 for p in ["final_scorer", "group_scorer", "x", "y"]}),
                                 {"goals": 1.0}, {"goals": "count"}))
    assert r["final_scorer"]["rating"] > r["group_scorer"]["rating"]


def test_stage_weights_grow_round_by_round_and_unknown_stages_count_once():
    w = rating.STAGE_WEIGHT
    assert w["group"] == 1.0
    assert w["group"] < w["r32"] < w["r16"] < w["qf"] < w["sf"] < w["final"]
    assert w["third"] < w["sf"]
    tot = by_id(rating.weighted_totals(match_rows([("p", "m?", 2, 1.0), ("p", "f", 1, 1.0)]), {"f": "final"}))
    assert tot["p"]["y"] == pytest.approx(2 + w["final"])
    assert tot["p"]["n"] == pytest.approx(1 + w["final"])


def test_phase_keeps_only_the_matches_of_that_phase():
    """Rating by phase: the group stage alone, the knockout matches alone (still weighted by round)."""
    stage = {"g1": "group", "g2": "group", "k1": "r32", "k2": "final"}
    rows = match_rows([("p", "g1", 1, 1.0), ("p", "g2", 2, 1.0), ("p", "k1", 1, 1.0), ("p", "k2", 1, 1.0),
                       ("p", "m?", 5, 1.0)])
    group = by_id(rating.weighted_totals(rating.in_phase(rows, stage, "group"), stage))
    ko = by_id(rating.weighted_totals(rating.in_phase(rows, stage, "knockout"), stage))
    w = rating.STAGE_WEIGHT
    assert group["p"]["y"] == pytest.approx(3) and group["p"]["n"] == pytest.approx(2)
    assert ko["p"]["y"] == pytest.approx(w["r32"] + w["final"]) and ko["p"]["n"] == pytest.approx(w["r32"] + w["final"])
    assert rating.in_phase(rows, stage, None).height == rows.height  # overall: every match, unknown stage included
    assert set(rating.PHASES) == {"group", "knockout"}
    assert set(rating.PHASES["knockout"]) == set(w) - {"group"}
