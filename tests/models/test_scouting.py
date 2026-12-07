import duckdb
import pytest

from u17.models import scouting
from u17.models.roles import RolesConfig

CFG = RolesConfig(weights={"ST": {"goals": 1.5, "total_shots": 1.0, "dribbles_succeeded": 0.5},
                           "CM": {"recoveries": 1.0, "chances_created": 1.0}},
                  rate_metrics=("dribbles_succeeded",))


@pytest.fixture
def con():
    c = duckdb.connect()
    c.execute("create table team_strength (team_id varchar, attack double, defense double, overall double)")
    c.execute("insert into team_strength values ('A',0,0,2.0), ('B',0,0,1.0), ('C',0,0,-1.0), ('D',0,0,-2.0)")
    c.execute("create table players (player_id varchar, name varchar, team_id varchar)")
    c.execute("""insert into players values ('st1','St One','A'), ('st2','St Two','B'), ('st3','St Three','C'),
                 ('cm1','Cm One','A'), ('cm2','Cm Two','B')""")
    c.execute("create table player_performance (player_id varchar, role varchar)")
    c.execute("insert into player_performance values ('st1','ST'), ('st2','ST'), ('st3','ST'), ('cm1','CM'), ('cm2','CM')")
    c.execute("create table matches (match_id varchar, home_id varchar, away_id varchar, status varchar)")
    c.execute("insert into matches values ('m1','A','B','finished'), ('m2','A','D','finished'), ('m3','B','C','finished')")
    c.execute("create table player_match_stats (match_id varchar, player_id varchar, source varchar, metric varchar, value double)")
    rows = [
        # st1 (team A): 90' v B (top half) no goals, 90' v D (bottom half) 4 goals
        ("m1", "st1", "minutes_played", 90), ("m1", "st1", "goals", 0), ("m1", "st1", "total_shots", 2),
        ("m2", "st1", "minutes_played", 90), ("m2", "st1", "goals", 4), ("m2", "st1", "total_shots", 6),
        ("m1", "cm1", "minutes_played", 90), ("m1", "cm1", "total_shots", 2), ("m1", "cm1", "recoveries", 8),
        ("m2", "cm1", "minutes_played", 45), ("m2", "cm1", "total_shots", 2), ("m2", "cm1", "recoveries", 3),
        ("m1", "st2", "minutes_played", 90), ("m1", "st2", "goals", 1), ("m1", "st2", "total_shots", 3),
        ("m3", "st2", "minutes_played", 90), ("m3", "st2", "goals", 1), ("m3", "st2", "total_shots", 3),
        ("m1", "cm2", "minutes_played", 90), ("m1", "cm2", "recoveries", 5),
        ("m3", "st3", "minutes_played", 60), ("m3", "st3", "goals", 0), ("m3", "st3", "total_shots", 1),
    ]
    c.executemany("insert into player_match_stats values (?, ?, 'fotmob', ?, ?)", [(m, p, k, v) for m, p, k, v in rows])
    c.execute("create table player_metric_post (player_id varchar, metric varchar, mean_p90 double, lo90 double, hi90 double)")
    post = {"st1": (1.2, 4.0, 0.5), "st2": (1.0, 3.0, 0.4), "st3": (0.1, 1.0, 0.9), "cm1": (8.0, 1.0, 0), "cm2": (5.0, 0.5, 0)}
    for p, v in post.items():
        ms = ("goals", "total_shots", "dribbles_succeeded") if p.startswith("st") else ("recoveries", "chances_created")
        for m, x in zip(ms, v):
            c.execute("insert into player_metric_post values (?, ?, ?, 0, 0)", [p, m, x])
    return c


def test_opponent_tiers_split_the_field_in_half(con):
    assert scouting.opponent_tiers(con) == {"A": "top", "B": "top", "C": "low", "D": "low"}


def test_split_separates_goals_against_weak_opponents(con):
    s = {(r["tier"], r["metric"]): r for r in scouting.splits(con, CFG).filter(
        scouting.pl.col("player_id") == "st1").iter_rows(named=True)}
    assert s[("top", "goals")]["p90"] == 0 and s[("low", "goals")]["p90"] == 4
    assert s[("top", "goals")]["minutes"] == 90 and s[("low", "total_shots")]["p90"] == 6


def test_split_uses_count_metrics_only(con):
    metrics = set(scouting.splits(con, CFG)["metric"])
    assert "dribbles_succeeded" not in metrics  # a success rate cannot be split by simple per-90 sums


def test_team_share_of_shots(con):
    sh = {(r["player_id"], r["metric"]): r["share"] for r in scouting.team_share(con).iter_rows(named=True)}
    assert sh[("st1", "total_shots")] == pytest.approx(8 / 12, abs=1e-4)  # team A took 12 shots, st1 8 of them
    assert sh[("cm1", "total_shots")] == pytest.approx(4 / 12, abs=1e-4)


def test_similar_profiles_same_role_most_alike_first(con):
    sim = scouting.similar(con, CFG, k=2, min_minutes=0)
    st1 = sim.filter(scouting.pl.col("player_id") == "st1").sort("rank")
    assert st1["other_id"].to_list() == ["st2", "st3"]
    assert set(sim.filter(scouting.pl.col("player_id") == "cm1")["other_id"]) == {"cm2"}  # never across roles
    assert st1["similarity"][0] > st1["similarity"][1]


def test_similar_candidates_need_minutes(con):
    sim = scouting.similar(con, CFG, k=5, min_minutes=90)
    assert "st3" not in set(sim["other_id"])  # 60 minutes: too few to be suggested


def test_run_writes_tables(con):
    scouting.run(con, CFG)
    have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
    assert {"player_splits", "player_share", "player_similar"} <= have


def test_split_reads_model_xg(con):
    con.execute("insert into player_match_stats values ('m2', 'st1', 'xg', 'xg', 1.8)")
    cfg = RolesConfig(weights={"ST": {"xg": 1.0, "goals": 1.0}}, rate_metrics=())
    s = {(r["tier"], r["metric"]): r["p90"] for r in scouting.splits(con, cfg).filter(
        scouting.pl.col("player_id") == "st1").iter_rows(named=True)}
    assert s[("low", "xg")] == pytest.approx(1.8)  # xG comes from our shot model (source 'xg'), not FotMob
