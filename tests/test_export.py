import polars as pl

from u17 import db, export


def test_export_excludes_raw_tables(tmp_path):
    src = tmp_path / "full.duckdb"
    c = db.connect(src)
    db.init_schema(c)
    db.upsert(c, "teams", pl.DataFrame([dict(team_id="T", name="Spain U17")]), ["team_id"])
    db.upsert(c, "players", pl.DataFrame([dict(player_id="p", name="Pablo", team_id="T", club_name="secret")]),
              ["player_id"])
    db.upsert(c, "player_match_stats", pl.DataFrame([dict(match_id="m", player_id="p", source="fotmob",
                                                          metric="goals", value=1.0)]),
              ["match_id", "player_id", "source", "metric"])
    db.replace(c, "player_roles", pl.DataFrame(dict(player_id=["p"], role=["ST"])))
    import datetime as dt
    db.replace(c, "player_links", pl.DataFrame(dict(player_id=["p"], ss_player_id=["s"], tm_id=[None]),
                                               schema=dict(player_id=pl.Utf8, ss_player_id=pl.Utf8, tm_id=pl.Utf8)))
    db.replace(c, "ss_players", pl.DataFrame(dict(ss_player_id=["s"], dob=[dt.date(2009, 5, 4)])))
    db.replace(c, "hidden_gems", pl.DataFrame(dict(player_id=["p"], gem=[True])))
    c.close()

    out = tmp_path / "public" / "derived.duckdb"
    export.export_public(src, out)
    e = db.connect(out, read_only=True)
    tables = {r[0] for r in e.execute("select table_name from information_schema.tables").fetchall()}
    assert "player_match_stats" not in tables and "shots" not in tables and "lineups" not in tables
    assert {"teams", "hidden_gems", "players_public"} <= tables
    assert e.execute("select name, team_id, role, birth_year from players_public").fetchall() == [("Pablo", "T", "ST", 2009)]
    cols = {r[0] for r in e.execute("select column_name from information_schema.columns "
                                    "where table_name = 'players_public'").fetchall()}
    assert cols == {"player_id", "name", "team_id", "role", "birth_year"}  # no club, no full date of birth


def test_export_overwrites_previous(tmp_path):
    src = tmp_path / "full.duckdb"
    c = db.connect(src)
    db.init_schema(c)
    c.close()
    out = tmp_path / "derived.duckdb"
    export.export_public(src, out)
    export.export_public(src, out)
    assert out.exists()
