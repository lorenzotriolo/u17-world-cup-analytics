"""Data quality checks over the canonical tables. Results go to `quality_issues`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import duckdb
import polars as pl

from u17 import db


@dataclass(frozen=True)
class Issue:
    check: str
    severity: Literal["error", "warn"]
    detail: str


MINUTES_TOLERANCE = 0.05


def _goals_sum(con) -> list[Issue]:
    # Own goals are credited to nobody in the scorer's team, so a shortfall is only a warning.
    rows = con.execute("""
        with g as (
            select s.match_id, l.team_id, sum(s.value) goals from player_match_stats s
            join lineups l using (match_id, player_id)
            where s.metric = 'goals' and s.source = 'fotmob' group by 1, 2)
        select m.match_id, m.home_goals, m.away_goals, coalesce(h.goals, 0), coalesce(a.goals, 0) from matches m
        left join g h on h.match_id = m.match_id and h.team_id = m.home_id
        left join g a on a.match_id = m.match_id and a.team_id = m.away_id
        where m.status = 'finished' and m.match_id in (select match_id from lineups)
          and (coalesce(h.goals, 0) <> m.home_goals or coalesce(a.goals, 0) <> m.away_goals)
    """).fetchall()
    return [Issue("goals_sum", "warn", f"{mid}: score {hg}-{ag}, player goals {ph:g}-{pa:g} (own goals?)")
            for mid, hg, ag, ph, pa in rows]


def _team_minutes(con) -> list[Issue]:
    rows = con.execute("""
        select m.match_id, l.team_id, sum(s.value) mins, case when m.went_et then 120 else 90 end dur
        from matches m join lineups l using (match_id)
        join player_match_stats s on s.match_id = l.match_id and s.player_id = l.player_id
             and s.metric = 'minutes_played' and s.source = 'fotmob'
        where m.status = 'finished' group by 1, 2, 4
    """).fetchall()
    out = []
    for mid, team, mins, dur in rows:
        expected = 11 * dur
        if abs(mins - expected) > MINUTES_TOLERANCE * expected:
            out.append(Issue("team_minutes", "warn", f"{mid} team {team}: {mins:g} minutes, expected ~{expected}"
                                                     " (red card?)"))
    return out


def _missing(con) -> list[Issue]:
    out = []
    for check, table in (("missing_lineup", "lineups"), ("missing_stats", "player_match_stats")):
        rows = con.execute(f"select match_id from matches where status = 'finished' "
                           f"and match_id not in (select match_id from {table}) order by 1").fetchall()
        out += [Issue(check, "error", f"{mid}: finished but no rows in {table}") for (mid,) in rows]
    return out


def _duplicates(con) -> list[Issue]:
    rows = con.execute("""
        select match_id, player_id, metric, source, count(*) from player_match_stats
        group by 1, 2, 3, 4 having count(*) > 1
    """).fetchall()
    return [Issue("duplicate_stats", "error", f"{mid}/{pid}/{metric}/{src}: {n} rows") for mid, pid, metric, src, n in rows]


def run(con: duckdb.DuckDBPyConnection) -> list[Issue]:
    issues = _missing(con) + _duplicates(con) + _goals_sum(con) + _team_minutes(con)
    df = pl.DataFrame([dict(check_name=i.check, severity=i.severity, detail=i.detail) for i in issues],
                      schema=dict(check_name=pl.Utf8, severity=pl.Utf8, detail=pl.Utf8))
    db.replace(con, "quality_issues", df)
    return issues
