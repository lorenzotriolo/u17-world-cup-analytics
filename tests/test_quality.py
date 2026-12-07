import polars as pl
import pytest

from u17 import db, quality


def _match(mid, hg, ag, status="finished"):
    return dict(match_id=mid, stage="group", home_id="H", away_id="A", home_goals=hg, away_goals=ag, status=status)


def _team(con, mid, team, goals, minutes=90, n=11, prefix=None):
    prefix = prefix or f"{team}{mid}"
    lu, st = [], []
    for i in range(n):
        pid = f"{prefix}_{i}"
        lu.append(dict(match_id=mid, player_id=pid, team_id=team, started=True, minutes=minutes))
        st.append(dict(match_id=mid, player_id=pid, source="fotmob", metric="minutes_played", value=float(minutes)))
        st.append(dict(match_id=mid, player_id=pid, source="fotmob", metric="goals", value=float(goals if i == 0 else 0)))
    db.upsert(con, "lineups", pl.DataFrame(lu), ["match_id", "player_id"])
    db.upsert(con, "player_match_stats", pl.DataFrame(st), ["match_id", "player_id", "source", "metric"])


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "q.duckdb")
    db.init_schema(c)
    db.upsert(c, "matches", pl.DataFrame([_match("m1", 2, 1)]), ["match_id"])
    _team(c, "m1", "H", 2)
    _team(c, "m1", "A", 1)
    return c


def checks(issues):
    return {(i.check, i.severity) for i in issues}


def test_clean_db_has_no_issues(con):
    assert quality.run(con) == []


def test_goals_mismatch_is_warning(con):
    db.upsert(con, "matches", pl.DataFrame([_match("m1", 3, 1)]), ["match_id"])
    assert ("goals_sum", "warn") in checks(quality.run(con))


def test_team_minutes_out_of_range_is_warning(con):
    _team(con, "m1", "A", 1, minutes=60, prefix="Am1")
    assert ("team_minutes", "warn") in checks(quality.run(con))


def test_finished_match_without_lineup_is_error(con):
    db.upsert(con, "matches", pl.DataFrame([_match("m2", 0, 0)]), ["match_id"])
    issues = quality.run(con)
    assert ("missing_lineup", "error") in checks(issues)
    assert ("missing_stats", "error") in checks(issues)


def test_scheduled_match_without_lineup_is_fine(con):
    db.upsert(con, "matches", pl.DataFrame([_match("m3", None, None, status="scheduled")]), ["match_id"])
    assert quality.run(con) == []


def test_duplicate_stat_rows_are_error(tmp_path):
    c = db.connect(tmp_path / "d.duckdb")
    db.init_schema(c)
    db.upsert(c, "matches", pl.DataFrame([_match("m1", 0, 0)]), ["match_id"])
    c.execute("drop table player_match_stats")  # the real table's primary key would refuse duplicates
    c.execute("create table player_match_stats (match_id varchar, player_id varchar, source varchar, "
              "metric varchar, value double)")
    c.execute("insert into player_match_stats values ('m1','p','fotmob','goals',0), ('m1','p','fotmob','goals',0)")
    assert ("duplicate_stats", "error") in checks(quality.run(c))


def test_issues_written_to_table(con):
    db.upsert(con, "matches", pl.DataFrame([_match("m1", 3, 1)]), ["match_id"])
    quality.run(con)
    assert con.execute("select count(*) from quality_issues where check_name='goals_sum'").fetchall()[0][0] == 1
