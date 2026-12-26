"""Label placement for the report's hidden-gems map (report/make_data.py)."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("make_data", Path(__file__).parents[1] / "report" / "make_data.py")
md = importlib.util.module_from_spec(spec)
spec.loader.exec_module(md)

# the six labelled gems after the semi-finals: Joseph, Muhoozi and Magala sit almost on one line
POINTS = [("Chole", 0.817, 1.506), ("Diawara", 0.614, 1.312), ("Joseph", 0.677, 1.017),
          ("Muhoozi", 0.751, 0.988), ("Magala", 0.789, 0.958), ("Erkinov", 0.631, 0.934)]


def _boxes(placed):
    return [md.label_box(d["anchor"], d["radar"], d["score"] + d["dy"], d["label"]) for d in placed]


def test_crowded_labels_do_not_overlap():
    boxes = _boxes(md.place_labels(POINTS))
    assert not any(md.overlap(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:])


def test_label_stays_next_to_its_point_when_there_is_room():
    placed = md.place_labels([("Chole", 0.817, 1.506), ("Diawara", 0.614, 1.312)])
    assert all(d["dy"] == 0 for d in placed)


def test_moved_label_gets_a_leader_line():
    placed = md.place_labels(POINTS)
    moved = [d for d in placed if d["dy"]]
    assert moved
    tikz = md.radar_nodes(placed)
    assert tikz.count("\\draw") == len(moved)


def _odds_db(rows):
    import duckdb

    con = duckdb.connect()
    con.execute("create table teams (team_id varchar, name varchar)")
    con.execute("insert into teams values ('ITA', 'Italy U17'), ('ESP', 'Spain U17'), ('FRA', 'France U17')")
    con.execute("create table sim_odds (checkpoint varchar, team_id varchar, p_win double)")
    con.execute("create table sim_race (checkpoint varchar, cutoff_utc timestamp, team_id varchar, p_win double)")
    con.executemany("insert into sim_odds values (?, ?, ?)", [(c, t, p) for c, t, p, _ in rows])
    con.executemany("insert into sim_race values (?, ?, ?, ?)", [(c, ts, t, p) for c, t, p, ts in rows if c != "today"])
    return con


def test_title_odds_after_the_final_use_the_last_real_forecast():
    con = _odds_db([("pre", "ITA", 0.059, "2026-11-19"), ("pre", "ESP", 0.13, "2026-11-19"), ("pre", "FRA", 0.088, "2026-11-19"),
                    ("sf", "ITA", 0.41, "2026-12-10"), ("sf", "ESP", 0.59, "2026-12-10"), ("sf", "FRA", 0.0, "2026-12-10"),
                    ("final", "ITA", 1.0, "2026-12-13"), ("final", "ESP", 0.0, "2026-12-13"), ("final", "FRA", 0.0, "2026-12-13"),
                    ("today", "ITA", 1.0, None), ("today", "ESP", 0.0, None), ("today", "FRA", 0.0, None)])
    rows = md.title_odds(con)
    assert [r["team"] for r in rows] == ["Italy", "Spain"]  # top team drawn last
    assert rows[1] == dict(team="Spain", pre=13.0, now=59.0)


def test_title_odds_during_the_tournament_use_today():
    con = _odds_db([("pre", "ITA", 0.059, "2026-11-19"), ("pre", "ESP", 0.13, "2026-11-19"),
                    ("today", "ITA", 0.3, None), ("today", "ESP", 0.7, None)])
    assert md.title_odds(con)[-1] == dict(team="Spain", pre=13.0, now=70.0)


def _line(*names):
    return [dict(name=n, team="ITA", rating=1.0) for n in names]


def test_team_of_the_tournament_drawn_line_by_line_attack_on_top():
    lines = [_line("Wing One", "Strike Er", "Wing Two"), _line("A M", "B M", "C M"),
             _line("F One", "C One", "C Two", "F Two"), _line("Keep Er")]
    tikz = md.xi_nodes(lines)
    assert tikz.count("\\xiplayer") == 11
    ys = [float(s.split(",")[1].split(")")[0]) for s in tikz.split("\\xiplayer")[1:]]
    assert ys[0] > ys[3] > ys[6] > ys[10]          # attack at the top, goalkeeper at the bottom
    xs = [float(s.split("(")[1].split(",")[0]) for s in tikz.split("\\xiplayer")[1:]]
    assert xs[0] == -xs[2] and xs[1] == 0 and xs[10] == 0  # each line centred
    assert "{Strike Er}" not in tikz and "{Er}" in tikz        # surname only, as on the site


def test_title_race_rows_follow_the_checkpoints_in_order():
    import duckdb

    con = duckdb.connect()
    con.execute("create table teams (team_id varchar, name varchar)")
    con.execute("insert into teams values ('i', 'Italy U17'), ('s', 'Spain U17')")
    con.execute("create table sim_race (checkpoint varchar, label_key varchar, cutoff_utc timestamp, team_id varchar, p_win double)")
    con.execute("""insert into sim_race values ('g1', '', '2026-11-21', 'i', 0.08), ('pre', '', '2026-11-19', 'i', 0.059),
                   ('pre', '', '2026-11-19', 's', 0.13), ('g1', '', '2026-11-21', 's', 0.18)""")
    rows = md.title_race(con, ["Italy", "Spain"])
    assert [r["step"] for r in rows] == [0, 1]
    assert rows[0]["Italy"] == 5.9 and rows[1]["Spain"] == 18.0


def _game(p, hg, ag, pens=None, stage="group"):
    return dict(p=p, home_goals=hg, away_goals=ag, pens=pens, stage=stage)


def test_forecast_score_counts_favourites_only_where_somebody_won():
    s = md.forecast_score([_game((0.6, 0.2, 0.2), 2, 0), _game((0.6, 0.2, 0.2), 0, 1), _game((0.6, 0.2, 0.2), 1, 1)])
    assert (s["n"], s["decided"], s["called"]) == (3, 2, 1)
    assert (s["ko_n"], s["ko_called"]) == (0, 0)


def test_forecast_score_a_shootout_counts_for_the_team_that_advances():
    s = md.forecast_score([_game((0.5, 0.3, 0.2), 0, 0, pens=(3, 2), stage="qf"),
                           _game((0.5, 0.3, 0.2), 0, 0, pens=(2, 3), stage="qf")])
    assert (s["decided"], s["ko_n"], s["ko_called"]) == (0, 2, 1)


def test_forecast_score_log_loss_against_the_symmetric_base_rate():
    games = [_game((0.5, 0.25, 0.25), 1, 0), _game((0.25, 0.5, 0.25), 0, 0)]
    s = md.forecast_score(games)
    assert abs(s["log_loss"] - 0.6931) < 1e-3
    # one draw in two matches: base rate 0.25 / 0.5 / 0.25
    assert abs(s["base_log_loss"] - (1.3863 + 0.6931) / 2) < 1e-3
