import datetime as dt

import duckdb
import numpy as np
import polars as pl
import pytest

from u17.models import team_bayes as tb


def _synthetic(n_matches=300, seed=0):
    rng = np.random.default_rng(seed)
    teams = [f"t{i}" for i in range(6)]
    att = np.array([0.6, 0.3, 0.1, -0.1, -0.3, -0.6])
    de = att.copy()
    rows = []
    for _ in range(n_matches):
        h, a = rng.choice(6, 2, replace=False)
        rows.append(dict(home=teams[h], away=teams[a],
                         hg=int(rng.poisson(np.exp(0.2 + att[h] - de[a]))),
                         ag=int(rng.poisson(np.exp(0.2 + att[a] - de[h]))), weight=1.0))
    cov = pl.DataFrame(dict(team_id=teams, senior=[0.0] * 6, history=[0.0] * 6, squad=[0.0] * 6))
    return pl.DataFrame(rows), cov, att


def test_recovers_strength_order():
    data, cov, att = _synthetic()
    post = tb.fit(data, cov, draws=200, seed=1)
    est = post.att.mean(0) + post.de.mean(0)
    order = [post.team_ids.index(f"t{i}") for i in range(6)]
    from scipy.stats import spearmanr
    assert spearmanr(est[order], 2 * att).correlation >= 0.9


@pytest.fixture
def con(tmp_path):
    c = duckdb.connect(str(tmp_path / "t.duckdb"))
    c.execute("create table matches (match_id varchar, stage varchar, round_label varchar, kickoff_utc timestamp,"
              " home_id varchar, away_id varchar, home_goals int, away_goals int, status varchar)")
    c.execute("""insert into matches values
        ('m1','group','1','2026-11-19 13:00','a','b',2,1,'finished'),
        ('m2','group','2','2026-11-22 13:00','a','c',0,0,'finished'),
        ('m3','r32','16th Finals','2026-12-01 13:00','b','c',null,null,'scheduled')""")
    c.execute("create table prior_matches (ss_event_id bigint, date date, home_ss bigint, away_ss bigint,"
              " home_name varchar, away_name varchar, home_goals int, away_goals int, competition varchar,"
              " kind varchar, home_team_id varchar, away_team_id varchar)")
    c.execute("""insert into prior_matches values
        (1, '2025-11-19', 10, 99, 'A', 'Poland U17', 3, 0, 'Qualif.', 'official', 'a', null),
        (2, '2025-11-19', 11, 10, 'B', 'A', 1, 1, 'U17 Friendly Games', 'friendly', 'b', 'a')""")
    return c


def test_pre_checkpoint_has_no_tournament_matches(con):
    cps = tb.checkpoints(con)
    assert cps[0].key == "pre"
    data = tb.match_data(con, cps[0].cutoff_utc, half_life=12, friendly=0.5)
    assert len(data) == 2 and set(data["home"]) == {"a", "b"}
    assert "ss:99" in set(data["away"])  # opponent outside the tournament gets its own id


def test_checkpoints_follow_finished_rounds(con):
    assert [c.key for c in tb.checkpoints(con)] == ["pre", "g1", "g2"]


def test_weights_decay_and_friendlies(con):
    data = tb.match_data(con, tb.checkpoints(con)[0].cutoff_utc, half_life=12, friendly=0.5)
    w = dict(zip(data["hg"].to_list(), data["weight"].to_list()))
    assert w[3] == pytest.approx(0.5, abs=0.01)    # official, 12 months old
    assert w[1] == pytest.approx(0.25, abs=0.01)   # friendly, 12 months old


def test_cache_reused_for_past_checkpoint(con, tmp_path, monkeypatch):
    con.execute("create table teams as select * from (values ('a', 'A'), ('b', 'B')) t(team_id, name)")
    cps = tb.checkpoints(con)
    post = tb.Posterior(["a", "b"], np.zeros(5), np.zeros((5, 2)), np.zeros((5, 2)))
    tb.save(post, tb.cache_path(con, cps[0], tmp_path))
    monkeypatch.setattr(tb, "fit", lambda *a, **k: (_ for _ in ()).throw(AssertionError("refit")))
    got = tb.posterior(con, cps[0], tmp_path, latest=False)
    assert got.team_ids == ["a", "b"]


def test_cache_refitted_when_inputs_change(con, tmp_path, monkeypatch):
    con.execute("create table teams as select * from (values ('a', 'A'), ('b', 'B')) t(team_id, name)")
    cps = tb.checkpoints(con)
    stale = tb.Posterior(["a"], np.zeros(5), np.zeros((5, 1)), np.zeros((5, 1)))
    tb.save(stale, tb.cache_path(con, cps[0], tmp_path))
    fresh = tb.Posterior(["a", "b"], np.zeros(5), np.zeros((5, 2)), np.zeros((5, 2)))
    monkeypatch.setattr(tb, "fit", lambda *a, **k: fresh)
    # a pre-tournament result that arrived later (e.g. SofaScore was blocked on the first run)
    con.execute("insert into prior_matches values (3, '2026-10-01', 10, 11, 'A', 'B', 2, 2, 'Qualif.',"
                " 'official', 'a', 'b')")
    assert tb.posterior(con, cps[0], tmp_path, latest=False).team_ids == ["a", "b"]
    # and a different setting is a different fit too
    assert tb.cache_path(con, cps[0], tmp_path, half_life=6) != tb.cache_path(con, cps[0], tmp_path)
    assert len(list(tmp_path.glob("pre*.npz"))) == 1  # the stale file is gone


def test_covariates_missing_are_zero(con):
    con.execute("create table teams (team_id varchar, name varchar)")
    con.execute("insert into teams values ('a','A U17'), ('b','B U17')")
    con.execute("create table nation_context (team_id varchar, fifa_rank int, u17_appearances int)")
    con.execute("insert into nation_context values ('a', 10, 5)")
    cov = tb.covariates(con)
    b = cov.filter(pl.col("team_id") == "b").row(0, named=True)
    assert b["senior"] == 0 and b["history"] == 0 and b["squad"] == 0


def test_goal_weight_blends_tournament_goals_with_xg(con):
    con.execute("create table team_match_xg (match_id varchar, team_id varchar, xg double)")
    con.execute("insert into team_match_xg values ('m1','a',1.0), ('m1','b',3.0), ('m2','a',0.4), ('m2','c',0.6)")
    cutoff = dt.datetime(2026, 12, 1)
    goals = tb.match_data(con, cutoff, goal_weight=1.0)
    mixed = tb.match_data(con, cutoff, goal_weight=0.5)
    assert len(goals) == len(mixed)
    m1 = mixed.filter((pl.col("home") == "a") & (pl.col("away") == "b"))
    assert m1["hg"][0] == pytest.approx(0.5 * 2 + 0.5 * 1.0)
    assert m1["ag"][0] == pytest.approx(0.5 * 1 + 0.5 * 3.0)
    prior = mixed.filter(pl.col("away") == "ss:99")
    assert prior["hg"][0] == 3  # pre-tournament results have no xG: goals unchanged


def test_goal_weight_without_xg_table_is_goals(con):
    cutoff = dt.datetime(2026, 12, 1)
    assert tb.match_data(con, cutoff, goal_weight=0.3)["hg"].to_list() == \
        tb.match_data(con, cutoff)["hg"].to_list()


def test_outcome_probabilities_sum_to_one():
    post = tb.Posterior(["a", "b"], np.full(4, 0.2), np.array([[0.5, -0.5]] * 4), np.zeros((4, 2)))
    p = tb.outcome_probs(post, "a", "b")
    assert sum(p) == pytest.approx(1.0) and p[0] > p[2]


def test_backtest_scores_next_round_only(con, monkeypatch):
    con.execute("create table teams as select * from (values ('a', 'A'), ('b', 'B'), ('c', 'C')) t(team_id, name)")
    seen = []
    flat = tb.Posterior(["a", "b", "c"], np.zeros(3), np.zeros((3, 3)), np.zeros((3, 3)))

    def fake_fit(data, cov, draws=1000, seed=17):
        seen.append(len(data))
        return flat

    monkeypatch.setattr(tb, "fit", fake_fit)
    res = tb.backtest(con, weights=(1.0,), draws=10)
    r = res[1.0]
    # checkpoints pre, g1, g2: g1 is scored on matchday 2 (m2, a 0-0 draw); g2 has nothing left to score
    assert r["n"] == 1
    p_draw = tb.outcome_probs(flat, "a", "c")[1]
    assert r["log_loss"] == pytest.approx(-np.log(p_draw))
