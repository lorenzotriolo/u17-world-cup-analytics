import json
import tomllib
from pathlib import Path

import duckdb
import pytest

from u17.site_export import export_site


@pytest.fixture
def src(tmp_path):
    path = tmp_path / "src.duckdb"
    c = duckdb.connect(str(path))
    c.execute("create table teams (team_id varchar, name varchar, grp varchar)")
    c.execute("insert into teams values ('t_ita', 'Italy U17', 'A'), ('t_rou', 'Romania U17', 'A')")
    c.execute("create table players (player_id varchar, name varchar, team_id varchar)")
    c.execute("insert into players values ('p1', 'Uno Rossi', 't_ita'), ('p2', 'Due Bianchi', 't_ita'), "
              "('p3', 'Trei Popescu', 't_rou'), ('p4', 'Patru Ionescu', 't_rou')")
    c.execute("create table lineups (match_id varchar, player_id varchar, team_id varchar, minutes integer)")
    c.execute("insert into lineups values ('m1', 'p1', 't_ita', 90), ('m2', 'p1', 't_ita', 45), ('m1', 'p3', 't_rou', 90)")
    c.execute("create table squad_list (team_code varchar, number integer, pos varchar, names varchar, display varchar,"
              " dob date, club varchar, club_country varchar, height integer)")
    c.execute("""insert into squad_list values
        ('ITA', 1, 'GK', 'ROSSI Uno', 'Uno Rossi', '2009-03-01', 'AC Milan', 'ITA', 190),
        ('ITA', 2, 'DF', 'BIANCHI Due', 'Due Bianchi', '2010-01-01', 'Juventus', 'ITA', 180),
        ('ROU', 3, 'FW', 'POPESCU Trei', 'Trei Popescu', '2009-06-01', 'Genoa', 'ITA', 178),
        ('ROU', 4, 'MF', 'IONESCU Patru', 'Patru Ionescu', '2009-06-01', 'FCSB', 'ROU', 175)""")
    c.execute("create table squad_links (player_id varchar, team_code varchar, number integer, score double)")
    c.execute("insert into squad_links values ('p1','ITA',1,100), ('p2','ITA',2,100), ('p3','ROU',3,100), ('p4','ROU',4,100)")
    c.execute("create table coaches (team_code varchar, role varchar, display varchar)")
    c.execute("insert into coaches values ('ITA', 'Head coach', 'Mister Italia')")
    # raw tables that must never be exported
    c.execute("create table shots (match_id varchar, x double)")
    c.execute("create table ss_players (ss_player_id varchar, name varchar)")
    c.execute("create table meta (last_update_utc timestamp, matches_finished integer)")
    c.execute("insert into meta values ('2026-12-05 10:00:00', 96)")
    c.close()
    return path


def test_exports_only_derived(src, tmp_path):
    out = tmp_path / "site_data"
    files = export_site(src, out)
    names = {Path(f).stem for f in files}
    assert {"players", "squads", "clubs_by_country", "codes", "glossary", "meta", "teams"} <= names
    assert not names & {"shots", "ss_players", "lineups", "squad_list", "squad_links"}
    p1 = next(p for p in json.loads((out / "players.json").read_text("utf-8")) if p["player_id"] == "p1")
    assert p1["minutes"] == 135 and p1["club"] == "AC Milan" and p1["club_country"] == "ITA"
    assert p1["birth_year"] == 2009 and p1["height"] == 190
    assert "dob" not in p1  # only the year and quarter leave the machine
    assert p1["birth_quarter"] == 1


def test_exports_relative_age_summary(src, tmp_path):
    out = tmp_path / "site_data"
    export_site(src, out)
    r = json.loads((out / "rae.json").read_text("utf-8"))
    assert r["overall"]["n"] == 4 and r["overall"]["counts"][:5] == [1, 2, 0, 0, 1]  # Jan 2010 is a year younger
    assert {g["group"] for g in r["by_confederation"]} == {"UEFA"}
    assert "quarter_by_player" not in r


def test_clubs_by_country_counts_foreigners(src, tmp_path):
    out = tmp_path / "site_data"
    export_site(src, out)
    rows = json.loads((out / "clubs_by_country.json").read_text("utf-8"))
    italy = {r["team_code"]: r["n"] for r in rows if r["club_country"] == "ITA"}
    assert italy == {"ITA": 2, "ROU": 1}
    squads = {s["team_code"]: s for s in json.loads((out / "squads.json").read_text("utf-8"))}
    assert squads["ROU"]["abroad"] == 1 and squads["ITA"]["abroad"] == 0
    assert squads["ITA"]["coach"] == "Mister Italia" and squads["ITA"]["iso2"] == "it"
    assert squads["ITA"]["avg_height"] == 185.0


def test_glossary_covers_metrics_and_features():
    from u17.models import roles, styles

    g = tomllib.loads(Path("config/glossary_it.toml").read_text("utf-8"))
    metrics = {m for w in roles.load_config().weights.values() for m in w}
    for m in metrics:
        assert set(g["metric"][m]) == {"title", "what", "read", "example", "limit"}, m
    for f in styles.FEATURES:
        assert f in g["feature"], f


def test_meta_names_the_emblem_file_when_present(src, tmp_path):
    out = tmp_path / "site" / "data"
    export_site(src, out)
    assert json.loads((out / "meta.json").read_text("utf-8")).get("emblem") is None
    (tmp_path / "site" / "assets").mkdir(parents=True)
    (tmp_path / "site" / "assets" / "emblem.png").write_bytes(b"png")
    export_site(src, out)
    assert json.loads((out / "meta.json").read_text("utf-8"))["emblem"] == "assets/emblem.png"


def test_meta_carries_the_gem_rule(src, tmp_path):
    out = tmp_path / "site_data"
    export_site(src, out, gem_rule={"min_minutes": 270, "min_p_top20": 0.6, "min_obscurity": 0.7})
    rule = json.loads((out / "meta.json").read_text("utf-8"))["gem_rule"]
    assert rule == {"min_minutes": 270, "min_p_top20": 0.6, "min_obscurity": 0.7}
    export_site(src, out)  # defaults come from the model settings
    assert json.loads((out / "meta.json").read_text("utf-8"))["gem_rule"]["min_minutes"] == 90  # shrinkage does the rest


def test_site_works_without_the_fifa_pdf(tmp_path):
    path = tmp_path / "bare.duckdb"
    c = duckdb.connect(str(path))
    c.execute("create table teams (team_id varchar, name varchar, grp varchar)")
    c.execute("insert into teams values ('t_ita', 'Italy U17', 'A')")
    c.execute("create table players (player_id varchar, name varchar, team_id varchar)")
    c.close()
    out = tmp_path / "site_data"
    export_site(path, out)
    squads = json.loads((out / "squads.json").read_text("utf-8"))
    assert squads == [dict(team_code="ITA", team_id="t_ita", name_it="Italia", iso2="it", confederation="UEFA",
                           coach=None, n=0, avg_age=None, avg_height=None, abroad=0, free_agents=0, club_countries={})]
    assert json.loads((out / "clubs_by_country.json").read_text("utf-8")) == []


def test_glossary_has_sim_and_pizza_entries():
    import tomllib

    g = tomllib.loads(Path("config/glossary_it.toml").read_text("utf-8"))
    for key in ("concept.simulation", "concept.posterior", "concept.prior_results", "index.p_win",
                "index.expected_stage", "index.percentile", "concept.pizza"):
        sec, name = key.split(".")
        entry = g[sec][name]
        assert {"title", "what", "read", "example", "limit"} <= set(entry), key
        assert all(entry[f].strip() for f in ("title", "what", "read", "example", "limit"))


def test_meta_carries_role_metrics_in_weight_order(src, tmp_path):
    """The player page orders its split table by what matters most for the role (config/roles.toml)."""
    out = tmp_path / "site_data"
    export_site(src, out)
    roles = json.loads((out / "meta.json").read_text("utf-8"))["role_metrics"]
    assert roles["ST"][0] == "xg" and set(roles) == {"GK", "CB", "FB", "CM", "AM_W", "ST"}


def test_players_carry_tournament_totals(src, tmp_path):
    """Goals, assists and cards travel as tournament totals only, never per match."""
    c = duckdb.connect(str(src))
    c.execute("create table player_match_stats (match_id varchar, player_id varchar, source varchar, metric varchar, value double)")
    c.execute("""insert into player_match_stats values ('m1','p1','fotmob','goals',1), ('m2','p1','fotmob','goals',2),
                 ('m1','p1','fotmob','assists',1), ('m1','p1','fotmob','yellow_cards',1), ('m2','p1','fotmob','red_cards',1),
                 ('m1','p1','xg','xg',0.7)""")
    c.close()
    out = tmp_path / "site_data"
    export_site(src, out)
    ps = {p["player_id"]: p for p in json.loads((out / "players.json").read_text("utf-8"))}
    assert (ps["p1"]["goals"], ps["p1"]["assists"], ps["p1"]["yellow_cards"], ps["p1"]["red_cards"]) == (3, 1, 1, 1)
    assert (ps["p2"]["goals"], ps["p2"]["yellow_cards"]) == (0, 0)


def test_players_without_match_stats_still_export(src, tmp_path):
    out = tmp_path / "site_data"
    export_site(src, out)
    p1 = next(p for p in json.loads((out / "players.json").read_text("utf-8")) if p["player_id"] == "p1")
    assert p1["goals"] == 0 and p1["red_cards"] == 0
