import numpy as np
import polars as pl
import pytest

from u17.models import shrinkage as sh

FAST = dict(method="advi", draws=400, seed=17)


def base_rows(rng, n_players=30, matches=4, rate=1.0, role="ST", opp=None, gamma=0.0, prefix="p", spread=0.4):
    """Synthetic role group; players differ in true rate (log-sd `spread`), as real players do."""
    rows = []
    for i in range(n_players):
        own = rng.normal(0.0, spread)
        for k in range(matches):
            w = 0.0 if opp is None else opp[(i + k) % len(opp)]
            lam = rate * np.exp(own + gamma * w)
            rows.append(dict(player_id=f"{prefix}{i}", role=role, minutes=90, value=float(rng.poisson(lam)),
                             opp_weakness=w))
    return rows


def post_of(df, **kw):
    idata = sh.fit_count_metric(df, **{**FAST, **kw})
    s = sh.summarize(idata, df["player_id"].unique(maintain_order=True).to_list(), metric="shots")
    return {r["player_id"]: r for r in s.iter_rows(named=True)}


@pytest.fixture
def rng():
    return np.random.default_rng(1)


def test_low_minutes_shrunk_toward_role_mean(rng):
    rows = base_rows(rng)
    rows.append(dict(player_id="X", role="ST", minutes=8, value=2.0, opp_weakness=0.0))
    rows += [dict(player_id="Y", role="ST", minutes=90, value=2.0, opp_weakness=0.0) for _ in range(5)]
    post = post_of(pl.DataFrame(rows))
    role_mean = 1.0
    assert role_mean < post["X"]["mean_p90"] < 22.5
    assert post["X"]["mean_p90"] < post["Y"]["mean_p90"] * 3


def test_interval_wider_with_fewer_minutes(rng):
    rows = base_rows(rng)
    rows.append(dict(player_id="short", role="ST", minutes=30, value=1.0, opp_weakness=0.0))
    rows += [dict(player_id="long", role="ST", minutes=90, value=1.0, opp_weakness=0.0) for _ in range(6)]
    post = post_of(pl.DataFrame(rows))
    width = {p: post[p]["hi90"] - post[p]["lo90"] for p in ("short", "long")}
    assert width["short"] > width["long"]


def test_opponent_inflation_recovered(rng):
    opp = [-1.0, -0.5, 0.0, 0.5, 1.0]
    df = pl.DataFrame(base_rows(rng, n_players=60, matches=10, rate=2.0, opp=opp, gamma=0.5))
    idata = sh.fit_count_metric(df, **FAST)
    g = float(idata.posterior["gamma"].mean())
    assert 0.3 <= g <= 0.7


def test_same_raw_rate_vs_weaker_opponents_scores_lower(rng):
    opp = [-1.0, 0.0, 1.0]
    rows = base_rows(rng, n_players=40, matches=6, rate=1.5, opp=opp, gamma=0.5)
    rows += [dict(player_id="easy", role="ST", minutes=90, value=3.0, opp_weakness=1.0) for _ in range(4)]
    rows += [dict(player_id="hard", role="ST", minutes=90, value=3.0, opp_weakness=-1.0) for _ in range(4)]
    post = post_of(pl.DataFrame(rows))
    assert post["easy"]["mean_p90"] < post["hard"]["mean_p90"]


def test_roles_have_separate_means(rng):
    rows = base_rows(rng, rate=3.0, role="ST", prefix="s") + base_rows(rng, rate=0.3, role="CB", prefix="c")
    post = post_of(pl.DataFrame(rows))
    st = np.mean([v["mean_p90"] for k, v in post.items() if k.startswith("s")])
    cb = np.mean([v["mean_p90"] for k, v in post.items() if k.startswith("c")])
    assert st > 3 * cb


def test_rate_metric_bounded_0_1(rng):
    rows = []
    for i in range(30):
        for _ in range(4):
            att = int(rng.integers(5, 40))
            rows.append(dict(player_id=f"p{i}", role="CM", minutes=90, attempts=float(att),
                             successes=float(rng.binomial(att, 0.8)), opp_weakness=0.0))
    rows.append(dict(player_id="perfect", role="CM", minutes=10, attempts=3.0, successes=3.0, opp_weakness=0.0))
    df = pl.DataFrame(rows)
    idata = sh.fit_rate_metric(df, **FAST)
    s = sh.summarize(idata, df["player_id"].unique(maintain_order=True).to_list(), metric="accurate_passes")
    assert s["lo90"].min() >= 0 and s["hi90"].max() <= 1
    perfect = s.filter(pl.col("player_id") == "perfect").row(0, named=True)
    assert perfect["mean_p90"] < 0.99  # three out of three is shrunk toward ~0.8


def test_draws_shape(rng):
    df = pl.DataFrame(base_rows(rng, n_players=5, matches=2))
    idata = sh.fit_count_metric(df, **FAST)
    d = sh.draws(idata, df["player_id"].unique(maintain_order=True).to_list(), metric="shots", n=50)
    assert d.height == 5 * 50 and set(d.columns) == {"player_id", "metric", "draw", "value"}


def test_metric_frame_from_db(tmp_path):
    from u17 import db

    c = db.connect(tmp_path / "m.duckdb")
    db.init_schema(c)
    db.upsert(c, "matches", pl.DataFrame([dict(match_id="m1", home_id="H", away_id="A", status="finished"),
                                          dict(match_id="m2", home_id="H", away_id="B", status="finished")]),
              ["match_id"])
    db.replace(c, "team_strength", pl.DataFrame(dict(team_id=["H", "A", "B"], attack=[0.0] * 3,
                                                     defense=[0.0, 1.0, -1.0], overall=[0.0] * 3)))
    db.replace(c, "player_roles", pl.DataFrame(dict(player_id=["p", "q"], role=["ST", "GK"])))
    db.upsert(c, "lineups", pl.DataFrame([dict(match_id=m, player_id="p", team_id="H", minutes=90) for m in ("m1", "m2")]),
              ["match_id", "player_id"])
    stats = [dict(match_id=m, player_id="p", source="fotmob", metric="minutes_played", value=90.0) for m in ("m1", "m2")]
    stats += [dict(match_id="m1", player_id="p", source="fotmob", metric="total_shots", value=3.0),
              dict(match_id="m2", player_id="p", source="fotmob", metric="accurate_passes", value=8.0, attempts=10.0)]
    db.upsert(c, "player_match_stats", pl.DataFrame(stats), ["match_id", "player_id", "source", "metric"])

    df = sh.metric_frame(c, "total_shots", ["ST"], rate=False)
    assert df.height == 2  # a match without the stat counts as 0, not dropped
    assert sorted(df["value"].to_list()) == [0.0, 3.0]
    w = dict(zip(df["value"].to_list(), df["opp_weakness"].to_list()))
    assert w[3.0] < w[0.0]  # m1 vs A (strong defense) is the harder opponent
    assert abs(sum(w.values())) < 1e-9  # centered

    r = sh.metric_frame(c, "accurate_passes", ["ST"], rate=True)
    assert r.height == 1 and r["successes"][0] == 8 and r["attempts"][0] == 10
    assert sh.metric_frame(c, "total_shots", ["GK"], rate=False).is_empty()


def _frame_db(tmp_path):
    from u17 import db

    c = db.connect(tmp_path / "k.duckdb")
    db.init_schema(c)
    db.upsert(c, "matches", pl.DataFrame([dict(match_id="m1", home_id="H", away_id="A", status="finished"),
                                          dict(match_id="m2", home_id="H", away_id="B", status="finished")]),
              ["match_id"])
    db.replace(c, "team_strength", pl.DataFrame(dict(team_id=["H", "A", "B"], attack=[0.0, 1.0, -1.0],
                                                     defense=[0.0, 0.0, 0.0], overall=[0.0] * 3)))
    db.replace(c, "player_roles", pl.DataFrame(dict(player_id=["k"], role=["GK"])))
    db.upsert(c, "lineups", pl.DataFrame([dict(match_id=m, player_id="k", team_id="H", minutes=90) for m in ("m1", "m2")]),
              ["match_id", "player_id"])
    stats = [dict(match_id=m, player_id="k", source="fotmob", metric="minutes_played", value=90.0) for m in ("m1", "m2")]
    stats += [dict(match_id="m1", player_id="k", source="fotmob", metric="saves", value=6.0),
              dict(match_id="m1", player_id="k", source="fotmob", metric="goals_conceded", value=2.0),
              dict(match_id="m2", player_id="k", source="fotmob", metric="clearances", value=1.0)]
    db.upsert(c, "player_match_stats", pl.DataFrame(stats), ["match_id", "player_id", "source", "metric"])
    return c


def test_save_rate_is_derived_from_saves_and_goals_conceded(tmp_path):
    c = _frame_db(tmp_path)
    r = sh.metric_frame(c, "save_rate", ["GK"], rate=True)
    assert r.height == 1 and r["successes"][0] == 6 and r["attempts"][0] == 8


def test_defensive_metric_uses_opponent_attack(tmp_path):
    c = _frame_db(tmp_path)
    df = sh.metric_frame(c, "clearances", ["GK"], rate=False, covariate="attack")
    w = dict(zip(df["value"].to_list(), df["opp_weakness"].to_list()))
    assert w[0.0] > w[1.0]  # m1 vs A (attack 1.0) is the higher-pressure match
    flat = sh.metric_frame(c, "clearances", ["GK"], rate=False)
    assert set(flat["opp_weakness"].to_list()) == {0.0}  # both opponents have the same defense


def test_xg_metric_reads_model_source_and_skips_matches_without_rows(tmp_path):
    from u17 import db

    c = _frame_db(tmp_path)
    db.replace(c, "player_roles", pl.DataFrame(dict(player_id=["k"], role=["ST"])))
    db.upsert(c, "player_match_stats", pl.DataFrame([
        dict(match_id="m1", player_id="k", source="xg", metric="xg", value=0.37, attempts=2.0)]),
        ["match_id", "player_id", "source", "metric"])
    df = sh.metric_frame(c, "xg", ["ST"], rate=False)
    assert df["value"].to_list() == [0.37]  # m2 has no xG row (no link / no shot map): unknown, not 0


def test_count_model_accepts_continuous_values(rng):
    # PyMC's Poisson casts observed values to integers: 0.4 xG would silently become 0.
    rows = [dict(player_id=f"p{i}", role="ST", minutes=90, value=float(v), opp_weakness=0.0)
            for i in range(20) for v in rng.uniform(0.2, 0.6, 3)]
    post = post_of(pl.DataFrame(rows))
    mean = np.mean([v["mean_p90"] for v in post.values()])
    assert mean == pytest.approx(0.4, rel=0.15)


def test_defensive_volume_is_scaled_by_opponent_possession(tmp_path):
    """A defender whose team keeps the ball has fewer chances to defend: exposure follows the opponent's possession."""
    from u17 import db

    c = _frame_db(tmp_path)
    db.upsert(c, "team_match_stats", pl.DataFrame([dict(match_id="m1", team_id="H", source="fotmob", metric="possession", value=70.0),
                                                   dict(match_id="m2", team_id="H", source="fotmob", metric="possession", value=40.0)]),
              ["match_id", "team_id", "source", "metric"])
    df = sh.metric_frame(c, "clearances", ["GK"], rate=False, covariate="attack")
    exp = dict(zip(df["value"].to_list(), df["exposure"].to_list()))
    assert exp[0.0] == pytest.approx(30 / 50)  # m1: opponent had the ball 30% of the time
    assert exp[1.0] == pytest.approx(60 / 50)
    att = sh.metric_frame(c, "saves", ["GK"], rate=False)
    assert "exposure" not in att.columns  # attacking and other volume keeps minutes / 90


def _gk_db(tmp_path):
    from u17 import db

    c = _frame_db(tmp_path)
    db.replace(c, "player_roles", pl.DataFrame(dict(player_id=["k", "k2"], role=["GK", "GK"])))
    db.upsert(c, "lineups", pl.DataFrame([
        dict(match_id="m1", player_id="k", team_id="H", started=True, minutes=60),
        dict(match_id="m1", player_id="k2", team_id="H", started=False, minutes=30),
        dict(match_id="m2", player_id="k", team_id="H", started=True, minutes=90)]), ["match_id", "player_id"])
    db.upsert(c, "player_match_stats", pl.DataFrame([
        dict(match_id="m1", player_id="k2", source="fotmob", metric="minutes_played", value=30.0)]),
        ["match_id", "player_id", "source", "metric"])
    shots = [("s1", "m1", "A", 10, "save", 0.1), ("s2", "m1", "A", 50, "goal", 0.3), ("s3", "m1", "A", 75, "save", 0.4),
             ("s4", "m1", "A", 80, "miss", 0.2), ("s5", "m1", "H", 20, "save", 0.5),
             ("s6", "m2", "B", 30, "save", 0.05), ("s7", "m2", "B", 40, "save", 0.05)]
    db.upsert(c, "shots", pl.DataFrame([dict(source="sofascore", shot_id=s, match_id=m, player_id="x", team_id=t, minute=mi,
                                             outcome=o, xg=x) for s, m, t, mi, o, x in shots]), ["source", "shot_id"])
    return c


def test_on_target_goal_probability_is_calibrated_and_increasing_in_xg():
    """xG is for every shot; a shot on target is likelier to go in. The refit matches the goals actually scored."""
    xg = np.array([0.05, 0.1, 0.2, 0.3, 0.4, 0.6, 0.05, 0.1, 0.5, 0.7])
    goal = np.array([0, 0, 1, 0, 1, 1, 0, 1, 0, 1])
    p = sh.on_target_goal_prob(xg, goal)
    assert p.sum() == pytest.approx(goal.sum(), rel=1e-4)
    order = np.argsort(xg)
    assert np.all(np.diff(p[order]) >= -1e-12)
    # too few shots or no goals: fall back to the raw xG
    assert sh.on_target_goal_prob(np.array([0.1, 0.2]), np.array([0, 0])) == pytest.approx([0.1, 0.2])


def test_shot_stopping_counts_goals_conceded_against_expected_goals_in_each_keepers_spell(tmp_path):
    c = _gk_db(tmp_path)
    df = sh.metric_frame(c, "shot_stopping", ["GK"], rate=False)
    rows = {(r["player_id"], r["value"]): r["exposure"] for r in df.iter_rows(named=True)}
    # every shot on target in the tournament calibrates the probabilities: s1 s2 s3 s5 s6 s7 (s4 missed)
    xg = np.array([0.1, 0.3, 0.4, 0.5, 0.05, 0.05])
    p = dict(zip(["s1", "s2", "s3", "s5", "s6", "s7"], sh.on_target_goal_prob(xg, np.array([0, 1, 0, 0, 0, 0]))))
    # m1: k (starter, 60') faced s1 (saved) and s2 (goal)
    assert rows[("k", 1.0)] == pytest.approx(p["s1"] + p["s2"])
    # m1: k2 came on for the last 30': s3 saved; the miss and H's own shot do not count
    assert rows[("k2", 0.0)] == pytest.approx(p["s3"])
    # m2: two easy saves
    assert rows[("k", 0.0)] == pytest.approx(p["s6"] + p["s7"])
    assert set(df["opp_weakness"].to_list()) == {0.0}  # shot difficulty is already in the exposure


def test_shot_stopping_is_reported_as_goals_prevented():
    """The model estimates goals conceded per expected goal (lower is better); the site shows 1 - that ratio."""
    assert sh.goals_prevented(np.array([0.8, 1.0, 1.25])) == pytest.approx([0.2, 0.0, -0.25])


def test_count_model_uses_the_exposure_column(rng):
    """Same saves, different difficulty: the keeper who made them on harder shots rates higher."""
    rows = []
    for i in range(30):
        hard = i < 15
        for _ in range(4):
            rows.append(dict(player_id=f"k{i}", role="GK", minutes=90, value=3.0, opp_weakness=0.0,
                             exposure=2.4 if hard else 3.6))
    post = post_of(pl.DataFrame(rows))
    hard_mean = np.mean([post[f"k{i}"]["mean_p90"] for i in range(15)])
    easy_mean = np.mean([post[f"k{i}"]["mean_p90"] for i in range(15, 30)])
    assert hard_mean > easy_mean


def _matches(rng, dispersion: float, players: int = 60, matches: int = 6, mean: float = 8.0) -> pl.DataFrame:
    """Players with different true rates; variance between a player's matches = dispersion x mean."""
    rate = mean * np.exp(0.3 * rng.normal(size=players))
    shape = np.repeat(rate, matches) / dispersion
    y = rng.gamma(shape, dispersion)
    return pl.DataFrame(dict(player_id=np.repeat([f"p{i}" for i in range(players)], matches).tolist(),
                             role=["CM"] * (players * matches), minutes=[90.0] * (players * matches),
                             value=y.tolist(), opp_weakness=rng.normal(size=players * matches).tolist()))


@pytest.mark.parametrize("true", [0.3, 1.0, 2.0])
def test_dispersion_measures_variation_between_a_players_matches(rng, true):
    assert sh.dispersion(_matches(rng, true), "count")["CM"] == pytest.approx(true, rel=0.2)


def test_dispersion_of_a_rate_is_one_for_plain_binomial_counts(rng):
    n = np.full(360, 30)
    p = np.repeat(rng.uniform(0.6, 0.9, 60), 6)
    df = pl.DataFrame(dict(player_id=np.repeat([f"p{i}" for i in range(60)], 6).tolist(), role=["CB"] * 360,
                           minutes=[90.0] * 360, successes=rng.binomial(n, p).tolist(), attempts=n.tolist(),
                           opp_weakness=[0.0] * 360))
    assert sh.dispersion(df, "rate")["CB"] == pytest.approx(1.0, rel=0.2)


def test_dispersion_falls_back_to_one_without_repeated_matches(rng):
    assert sh.dispersion(_matches(rng, 2.0, matches=1), "count") == {"CM": 1.0}


def test_noisier_metric_gives_wider_intervals_and_a_steady_one_is_not_flattened(rng):
    def fit(true):
        df = _matches(rng, true, players=40, matches=4)
        ids = df["player_id"].unique(maintain_order=True).to_list()
        s = sh.summarize(sh.fit_count_metric(df, draws=300), ids)
        return (s["hi90"] - s["lo90"]).mean(), s["mean_p90"].std()

    (steady_width, steady_sd), (noisy_width, _) = fit(0.3), fit(3.0)
    assert noisy_width > 1.5 * steady_width
    assert steady_sd > 1.5  # true sd of the rates is about 2.5


def test_dispersion_of_rare_events_is_not_biased_by_the_opponent_effect(rng):
    df = pl.DataFrame(base_rows(rng, n_players=600, matches=4, rate=0.3, opp=[-1.2, 0.0, 0.4, 1.2], gamma=1.2))
    assert sh.dispersion(df, "count")["ST"] == pytest.approx(1.0, abs=0.08)
