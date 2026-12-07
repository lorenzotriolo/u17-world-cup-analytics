import math

import polars as pl
import pytest

from u17 import db
from u17.models import obscurity


def _squad(c, rows):
    """Official FIFA list: (player_id, team_code, number, club, club_country)."""
    db.replace(c, "squad_list", pl.DataFrame([dict(team_code=t, number=n, club=cl, club_country=cc)
                                               for _, t, n, cl, cc in rows]))
    db.replace(c, "squad_links", pl.DataFrame([dict(player_id=p, team_code=t, number=n) for p, t, n, _, _ in rows]))


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "o.duckdb")
    db.init_schema(c)
    db.init_source_tables(c)
    db.upsert(c, "teams", pl.DataFrame([dict(team_id=t, name=t) for t in ("ESP", "MID", "NEW")]), ["team_id"])
    db.upsert(c, "nation_context", pl.DataFrame([
        dict(team_id="ESP", nation="spain", fifa_rank=1, u17_appearances=15),
        dict(team_id="MID", nation="mid", fifa_rank=60, u17_appearances=3),
        dict(team_id="NEW", nation="new", fifa_rank=150, u17_appearances=0),
    ]), ["team_id"])
    db.upsert(c, "players", pl.DataFrame([
        dict(player_id="star", name="Star", team_id="ESP"),
        dict(player_id="gem", name="Gem", team_id="NEW"),
        dict(player_id="mid", name="Mid", team_id="MID"),
        dict(player_id="ghost", name="Ghost", team_id="MID"),  # not on the FIFA list, no SofaScore
    ]), ["player_id"])
    _squad(c, [("star", "ESP", 10, "Real Madrid", "ESP"),        # big academy, matched by name
               ("gem", "NEW", 7, "Tiny FC", "NZL"),             # country not in the tier list: smallest football
               ("mid", "MID", 8, "Some Club", "FRA")])          # unknown club name, French football: tier 1
    db.upsert(c, "ss_players", pl.DataFrame([
        dict(ss_player_id="s1", name="Star", user_count=5000),
        dict(ss_player_id="s2", name="Gem", user_count=3),
        dict(ss_player_id="s3", name="Mid", user_count=100),
    ]), ["ss_player_id"])
    db.replace(c, "player_links", pl.DataFrame(dict(
        player_id=["star", "gem", "mid", "ghost"], ss_player_id=["s1", "s2", "s3", None],
        tm_id=["t1", "t2", None, None])))
    return c


@pytest.fixture
def tiers(tmp_path):
    p = tmp_path / "country_tiers.csv"
    p.write_text("fifa,tier\nESP,1\nFRA,1\n", encoding="utf-8")
    return p


def rows(con):
    return {r[0]: dict(zip(("nation", "club", "media", "total"), r[1:]))
            for r in con.execute("select player_id, nation, club, media, total from player_obscurity").fetchall()}


def test_known_spanish_academy_player_below_unknown_nation_minor_league(con, tiers):
    obscurity.run(con, tiers)
    r = rows(con)
    assert r["star"]["total"] < r["gem"]["total"]
    assert r["star"]["club"] == 0.0 and r["gem"]["club"] == 1.0
    assert r["star"]["nation"] < r["mid"]["nation"] < r["gem"]["nation"]


def test_club_level_from_the_country_on_the_fifa_list(con, tiers):
    obscurity.run(con, tiers)
    assert rows(con)["mid"]["club"] == 0.0  # club name unknown to us, but it plays in French football


def test_transfermarkt_never_enters_the_index(con, tiers):
    """Transfermarkt covers only some players, mostly from big leagues: its gaps are not random."""
    obscurity.run(con, tiers)
    before = rows(con)
    db.upsert(con, "tm_clubs", pl.DataFrame([dict(club_id="c1", name="Elsewhere", league_name="LaLiga", tier=1)]),
              ["club_id"])
    db.upsert(con, "tm_players", pl.DataFrame([
        dict(tm_id="t1", name="Star", club_id="c1", market_value_eur=2_000_000.0),
        dict(tm_id="t2", name="Gem", club_id="c1", market_value_eur=None)]), ["tm_id"])
    obscurity.run(con, tiers)
    assert rows(con) == before


def test_values_in_unit_interval(con, tiers):
    obscurity.run(con, tiers)
    for r in rows(con).values():
        for v in r.values():
            assert 0.0 <= v <= 1.0 and not math.isnan(v)


def test_missing_sources_give_documented_defaults(con, tiers):
    obscurity.run(con, tiers)
    r = rows(con)
    assert r["ghost"]["club"] == pytest.approx(obscurity.UNKNOWN_CLUB)
    assert r["ghost"]["media"] == pytest.approx(obscurity.UNKNOWN)


def test_media_is_followers_only(con, tiers):
    obscurity.run(con, tiers)
    r = rows(con)
    assert r["star"]["media"] == 0.0 and r["gem"]["media"] == 1.0  # most and fewest followers


def test_weights_from_settings(con, tiers):
    obscurity.run(con, tiers, weights=dict(nation=1.0, club=0.0, media=0.0))
    r = rows(con)
    assert r["gem"]["total"] == pytest.approx(r["gem"]["nation"])


def test_default_country_tiers_cover_the_big_leagues():
    t = obscurity.load_country_tiers()
    assert t["ESP"] == 1 and t["ENG"] == 1 and t["BRA"] == 2 and t["JPN"] == 3
