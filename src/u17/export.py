"""Public export: derived tables only, for a dashboard that may be published.

No raw source data leaves the machine: no per-match player stats, shots, lineups, source-specific tables or raw
files. Players are reduced to id, name, team, role and birth year.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

DERIVED_TABLES = (
    "teams", "matches", "standings", "bracket", "team_strength", "player_performance", "player_obscurity",
    "hidden_gems", "team_style", "team_style_map", "style_trends", "player_metric_post", "meta",
    "sim_odds", "sim_slots", "sim_race", "sim_surprise", "player_splits", "player_share", "player_similar",
    "player_xg", "team_xg", "player_rating", "player_rating_phase", "team_formation", "team_lineup", "team_best_xi",
    "team_strength_bayes",
)


def export_public(src: Path, out: Path) -> list[str]:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()  # our own previous export
    con = duckdb.connect(str(out))
    try:
        con.execute(f"attach '{Path(src).as_posix()}' as src (read_only)")
        have = {r[0] for r in con.execute(
            "select table_name from information_schema.tables where table_catalog = 'src'").fetchall()}
        copied = []
        for t in DERIVED_TABLES:
            if t in have:
                con.execute(f"create table main.{t} as select * from src.{t}")
                copied.append(t)
        role = "r.role" if "player_roles" in have else "null::varchar"
        join = "left join src.player_roles r using (player_id)" if "player_roles" in have else ""
        by = "null::integer"
        if {"player_links", "ss_players"} <= have:
            by = "year(s.dob)"
            join += (" left join src.player_links l using (player_id)"
                     " left join src.ss_players s on s.ss_player_id = l.ss_player_id")
        con.execute(f"create table main.players_public as select p.player_id, p.name, p.team_id, {role} as role, "
                    f"{by} as birth_year from src.players p {join}")
        con.execute("detach src")
        return [*copied, "players_public"]
    finally:
        con.close()
