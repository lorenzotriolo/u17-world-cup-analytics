import datetime as dt

import duckdb
import pytest

from u17.models import rae


def test_age_quarter_counts_from_the_start_of_the_age_band_not_the_calendar_year():
    """March 2010 is a year younger than March 2009: they must not share a quarter."""
    assert rae.age_quarter(dt.date(2009, 1, 1)) == 1
    assert rae.age_quarter(dt.date(2009, 3, 31)) == 1
    assert rae.age_quarter(dt.date(2009, 4, 1)) == 2
    assert rae.age_quarter(dt.date(2009, 12, 31)) == 4
    assert rae.age_quarter(dt.date(2010, 3, 15)) == 5
    assert rae.age_quarter(dt.date(2011, 10, 1)) == 12


def test_months_after_cutoff():
    assert rae.months_after(dt.date(2009, 1, 31)) == 0
    assert rae.months_after(dt.date(2010, 3, 1)) == 14


def test_wilson_interval_contains_the_share_and_stays_in_0_1():
    lo, hi = rae.wilson(0, 10)
    assert lo == 0 and 0 < hi < 0.3
    lo, hi = rae.wilson(5, 10)
    assert lo < 0.5 < hi and pytest.approx(lo + hi) == 1.0
    assert rae.wilson(0, 0) == (None, None)


def test_quarter_summary_uniform_is_not_significant():
    s = rae.quarter_summary([1, 2, 3, 4] * 25)
    assert s["n"] == 100 and s["counts"] == [25, 25, 25, 25]
    assert s["p_value"] == pytest.approx(1.0) and s["q1_q4_ratio"] == pytest.approx(1.0)


def test_quarter_summary_skewed_is_significant():
    s = rae.quarter_summary([1] * 40 + [2] * 25 + [3] * 20 + [4] * 15)
    assert s["p_value"] < 0.01 and s["q1_q4_ratio"] == pytest.approx(40 / 15)


def test_quarter_summary_handles_empty_and_missing_q4():
    assert rae.quarter_summary([])["n"] == 0
    assert rae.quarter_summary([1, 1, 2])["q1_q4_ratio"] is None


def test_band_distribution_covers_every_quarter_of_the_window():
    d = rae.band_distribution([1, 1, 2, 5, 12])
    assert d["n"] == 5 and len(d["counts"]) == 12
    assert d["counts"][0] == 2 and d["counts"][4] == 1 and d["counts"][11] == 1
    assert d["share"][0] == pytest.approx(0.4) and d["lo"][0] < 0.4 < d["hi"][0]


def test_by_year_tests_quarters_inside_each_birth_year_separately():
    """The classic relative-age test is only fair inside one birth year: 2009 and 2010 are tested on their own."""
    qs = [1] * 30 + [2] * 20 + [3] * 15 + [4] * 10 + [5] * 5 + [6] * 5 + [7] * 5 + [8] * 5
    out = {r["year"]: r for r in rae.by_year(qs, min_n=20)}
    assert out[2009]["counts"] == [30, 20, 15, 10] and out[2009]["p_value"] < 0.01
    assert out[2010]["counts"] == [5, 5, 5, 5] and out[2010]["p_value"] == pytest.approx(1.0)
    assert 2011 not in out  # too few players for a test


def test_by_group_reports_mean_relative_age_and_birth_years():
    rows = [dict(g="A", aq=1, months=1)] * 3 + [dict(g="A", aq=5, months=13)] + [dict(g="B", aq=9, months=26)] * 2
    out = {r["group"]: r for r in rae.by_group(rows, "g")}
    assert out["A"]["n"] == 4 and out["A"]["years"] == [3, 1, 0]
    assert out["A"]["months"] == pytest.approx(4.0) and out["A"]["months_lo"] < 4 < out["A"]["months_hi"]
    assert out["B"]["years"] == [0, 0, 2]


def test_mean_ci_uses_t_interval_and_needs_two_values():
    m = rae.mean_ci([1.0, 2.0, 3.0])
    assert m["mean"] == pytest.approx(2.0) and m["lo"] < 2.0 < m["hi"]
    assert rae.mean_ci([1.5])["lo"] is None


def _perf(scores_by_aq, role="CM"):
    return [dict(player_id=f"{role}{aq}_{i}", role=role, aq=aq, months=3 * (aq - 1), score=s, lo=s - 1, hi=s + 1,
                 minutes=180) for aq, scores in scores_by_aq.items() for i, s in enumerate(scores)]


def test_performance_by_half_year_band_and_slope_per_year_younger():
    rows = _perf({1: [0.0, 0.2], 2: [0.4], 3: [0.1, 0.3], 5: [0.5, 0.7], 6: [0.9], 9: [1.0, 1.2]}) + _perf({1: [0.0, 1.0]}, "ST")
    p = rae.performance(rows)
    b = {r["band"]: r for r in p["by_band"]}
    assert b[0]["n"] == 5  # 2009 Jan-Jun: quarters 1-2, both roles
    assert b[2]["n"] == 3 and b[2]["mean"] == pytest.approx(0.7)  # 2010 Jan-Jun
    assert b[4]["n"] == 2  # born 2011
    roles = {(r["role"], r["band"]): r for r in p["by_role"]}
    assert roles[("ST", 0)]["n"] == 2 and ("ST", 2) not in roles
    assert p["slope_per_year"]["value"] > 0 and p["slope_per_year"]["lo"] < p["slope_per_year"]["value"]
    gap = p["younger_minus_2009"]  # born 2010 or later minus born 2009
    assert gap["diff"] == pytest.approx((0.5 + 0.7 + 0.9 + 1.0 + 1.2) / 5 - (0.0 + 0.2 + 0.4 + 0.1 + 0.3 + 0.0 + 1.0) / 7)


def test_younger_stars_are_born_a_year_after_the_cutoff_and_rank_in_the_top_quarter():
    rows = [dict(player_id=f"p{i}", role="CM", aq=1 + i % 4, months=3 * (i % 4), score=i / 10, lo=0, hi=1, minutes=200)
            for i in range(20)]
    rows += [dict(player_id="young_star", role="ST", aq=6, months=16, score=5.0, lo=4, hi=6, minutes=300),
             dict(player_id="young_avg", role="ST", aq=6, months=16, score=0.0, lo=-1, hi=1, minutes=300),
             dict(player_id="late_2009", role="ST", aq=4, months=11, score=4.0, lo=3, hi=5, minutes=300)]
    out = rae.young_stars(rows, top_share=0.25)
    assert [r["player_id"] for r in out] == ["young_star"]  # Dec 2009 is not "a year younger"
    assert out[0]["aq"] == 6 and out[0]["rank"] == 1 and "months" not in out[0]


def test_team_mix_and_family_summary():
    rows = ([dict(team_code="AAA", height=180, aq=1, months=1, cluster=0)] * 3 +
            [dict(team_code="AAA", height=170, aq=5, months=13, cluster=0)] +
            [dict(team_code="BBB", height=175, aq=2, months=4, cluster=1)] * 2 +
            [dict(team_code="CCC", height=185, aq=1, months=0, cluster=None)])
    teams, fams = rae.team_mix(rows)
    a = next(t for t in teams if t["team_code"] == "AAA")
    assert a["n"] == 4 and a["avg_height"] == pytest.approx(177.5) and a["months"] == pytest.approx(4.0)
    f = {r["cluster"]: r for r in fams}
    assert set(f) == {0, 1} and f[0]["players"] == 4 and f[0]["months"] == pytest.approx(4.0)
    assert f[0]["share_2009"] == pytest.approx(0.75)


@pytest.fixture
def con(tmp_path):
    c = duckdb.connect(str(tmp_path / "r.duckdb"))
    c.execute("create table squad_list (team_code varchar, number integer, pos varchar, dob date, height integer)")
    c.execute("""insert into squad_list values
        ('ITA', 1, 'GK', '2009-02-01', 190), ('ITA', 2, 'DF', '2009-05-01', 182),
        ('ITA', 3, 'FW', '2009-11-20', 176), ('ARG', 4, 'MF', '2010-01-15', 172),
        ('ARG', 5, 'FW', '2009-12-01', 170)""")
    c.execute("create table squad_links (player_id varchar, team_code varchar, number integer)")
    c.execute("insert into squad_links values ('p1','ITA',1), ('p2','ITA',2), ('p3','ITA',3), ('p4','ARG',4)")
    c.execute("create table lineups (player_id varchar, minutes integer)")
    c.execute("insert into lineups values ('p1', 90), ('p2', 45), ('p3', 90), ('p3', 90), ('p4', 120)")
    c.execute("create table player_performance (player_id varchar, role varchar, score_mean double,"
              " score_lo90 double, score_hi90 double, p_top20 double)")
    c.execute("insert into player_performance values ('p1','GK',0.1,-0.2,0.4,0.2), ('p2','CB',0.9,0.5,1.3,0.9),"
              " ('p3','ST',1.5,1.0,2.0,0.95), ('p4','CM',-0.3,-0.8,0.2,0.05)")
    # p6 is not on the FIFA list (no squad link): SofaScore gives the date of birth
    c.execute("insert into player_performance values ('p6','ST',2.0,1.2,2.8,0.99)")
    c.execute("insert into lineups values ('p6', 180)")
    c.execute("create table player_links (player_id varchar, ss_player_id varchar)")
    c.execute("insert into player_links values ('p1', 's1'), ('p6', 's6')")
    c.execute("create table ss_players (ss_player_id varchar, dob date)")
    c.execute("insert into ss_players values ('s1', '2009-08-08'), ('s6', '2010-10-10')")
    c.execute("create table team_style_map (team_id varchar, pc1 double, pc2 double, cluster integer)")
    c.execute("insert into team_style_map values ('t_ita', 0, 0, 2), ('t_arg', 1, 1, 0)")
    yield c
    c.close()


def test_build_reads_the_database(con):
    out = rae.build(con, {"ITA": "t_ita", "ARG": "t_arg"}, {"ITA": "UEFA", "ARG": "CONMEBOL"}, min_minutes=90)
    o = out["overall"]
    assert o["n"] == 5 and o["counts"][:5] == [1, 1, 0, 2, 1]  # Jan 2010 is the fifth quarter, not the first
    assert out["eligible_from_year"] == 2009
    assert {r["year"] for r in out["by_year"]} <= {2009, 2010}
    assert {r["group"] for r in out["by_confederation"]} == {"UEFA", "CONMEBOL"}
    # p2 played 45' (below the floor), p5 has no score; p6 counts through its SofaScore date
    assert out["performance"]["n"] == 4 and out["min_minutes"] == 90
    assert out["quarter_by_player"] == {"p1": 1, "p2": 2, "p3": 4, "p4": 1, "p6": 4}  # calendar quarter; FIFA date wins
    assert [x["player_id"] for x in out["young_stars"]] == ["p6"]
    assert {f["cluster"] for f in out["families"]} == {0, 2}
    assert "dob" not in str(out) and "born" not in str(out)  # no dates leave the machine


def test_slope_interval_widens_when_teammates_are_alike():
    """Thirty teams of ten: age and level are shared inside a team, so there are 30 cases, not 300."""
    rows = [dict(role="CM", aq=1 + (k % 8), months=3 * (k % 8) + i % 3, score=(k * 7 % 11) / 10 + 0.01 * (i % 4),
                 team=f"T{k}") for k in range(30) for i in range(10)]
    grouped = rae.performance(rows)["slope_per_year"]
    alone = rae.performance([{**r, "team": None} for r in rows])["slope_per_year"]
    assert grouped["value"] == pytest.approx(alone["value"])
    assert grouped["hi"] - grouped["lo"] > 2 * (alone["hi"] - alone["lo"])
