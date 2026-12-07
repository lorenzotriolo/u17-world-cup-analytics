"""JSON for the static site (site/data/): derived data only, like export.export_public.

Players leave the machine as name, team, role, birth year and quarter, club, club country, height, minutes and
tournament totals of goals, assists and cards: no date of birth, no per-match stats, shots or source-specific records.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import tomllib
from pathlib import Path

import duckdb

from u17.export import DERIVED_TABLES
from u17.models.roles import load_config
from u17.models import rae
from u17.names import nation_key

TOURNAMENT_START = dt.date(2026, 11, 19)
GLOSSARIES = {lang: Path(f"config/glossary_{lang}.toml") for lang in ("it", "en", "es")}

TOTALS = ("goals", "assists", "yellow_cards", "red_cards")  # tournament totals per player (FotMob)


CODES_CSV = Path("config/fifa_codes.csv")


def fifa_codes(path: Path = CODES_CSV) -> list[dict]:
    import csv

    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _default(o):
    if isinstance(o, (dt.datetime, dt.date)):
        return o.isoformat()
    return str(o)


def _records(con, sql: str) -> list[dict]:
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _write(out: Path, name: str, data) -> Path:
    path = out / f"{name}.json"
    path.write_text(json.dumps(_clean(data), ensure_ascii=False, default=_default, separators=(",", ":")), encoding="utf-8")
    return path


def _clean(x):
    if isinstance(x, float):
        return None if (math.isnan(x) or math.isinf(x)) else round(x, 4)  # 4 digits: smaller files, same charts
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_clean(v) for v in x]
    return x


def _samples(con) -> dict:
    """{"teams": [team_id], "today": [tournament], "start": [tournament]}; a tournament is a list of
    [stage, draw_order or group, home, away, home_goals, away_goals, winner] with teams as indexes into "teams"
    (winner -1 for a group draw)."""
    teams: dict[str, int] = {}
    ix = lambda t: -1 if t is None else teams.setdefault(t, len(teams))  # noqa: E731
    out: dict = {"today": [], "start": []}
    for mode, payload in con.execute("select mode, payload from sim_samples order by mode, i").fetchall():
        out.setdefault(mode, []).append([[s, d, ix(h), ix(a), hg, ag, ix(w)]
                                         for s, d, h, a, hg, ag, w in json.loads(payload)])
    return {"teams": list(teams), **out}


def export_site(db: Path, out: Path, gem_rule: dict | None = None) -> list[str]:
    if gem_rule is None:
        from u17.config import ModelSettings

        m = ModelSettings()
        gem_rule = {"min_minutes": m.gem_min_minutes, "min_p_top20": m.gem_min_p_top20, "min_obscurity": m.gem_min_obscurity}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db), read_only=True)
    try:
        have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
        written = [_write(out, t, _records(con, f"select * from {t}")) for t in DERIVED_TABLES if t in have]
        if "sim_samples" in have:
            written.append(_write(out, "sim_samples", _samples(con)))

        code_rows = fifa_codes()
        by_nation = {nation_key(r["name_en"]): r["fifa"] for r in code_rows}
        team_code = {tid: by_nation.get(nation_key(name)) for tid, name in
                     con.execute("select team_id, name from teams").fetchall()} if "teams" in have else {}

        squad = {"squad_list", "squad_links"} <= have
        role = "r.role" if "player_roles" in have else "null"
        joins = "left join player_roles r using (player_id) " if "player_roles" in have else ""
        if squad:
            joins += ("left join squad_links k using (player_id) "
                      "left join squad_list s on s.team_code = k.team_code and s.number = k.number ")
        by_ss = "null"
        if {"player_links", "ss_players"} <= have:
            joins += ("left join player_links l using (player_id) "
                      "left join ss_players ss on ss.ss_player_id = l.ss_player_id ")
            by_ss = "year(ss.dob)"
        minutes = ("left join (select player_id, sum(minutes) as minutes from lineups group by 1) m using (player_id) "
                   if "lineups" in have else "")
        if "player_match_stats" in have:
            joins += ("left join (select player_id, " + ", ".join(
                f"sum(value) filter (where metric = '{t}') as {t}" for t in TOTALS)
                + " from player_match_stats where source = 'fotmob' group by 1) tot using (player_id) ")
        totals = ", ".join(f"cast(coalesce({'tot.' + t if 'player_match_stats' in have else 'null'}, 0) as integer) as {t}"
                           for t in TOTALS)
        sq = (lambda c: f"s.{c}") if squad else (lambda c: "null")
        players = _records(con, f"""
            select p.player_id, p.name, p.team_id, {role} as role,
                   coalesce({'year(s.dob)' if squad else 'null'}, {by_ss}) as birth_year,
                   {sq('club')} as club, {sq('club_country')} as club_country, {sq('height')} as height,
                   {sq('number')} as number, {sq('pos')} as pos,
                   {'coalesce(m.minutes, 0)' if minutes else '0'} as minutes, {totals}
            from players p {joins} {minutes}""")
        info = {r["fifa"]: r for r in code_rows}
        quarters = {}
        if squad:
            ages = rae.build(con, {c: t for t, c in team_code.items() if c},
                             {c: r.get("confederation") for c, r in info.items()})
            quarters = ages.pop("quarter_by_player")
            written.append(_write(out, "rae", ages))
        for p in players:
            p["team_code"] = team_code.get(p["team_id"])
            p["birth_quarter"] = quarters.get(p["player_id"])
        written.append(_write(out, "players", players))

        if not squad:
            # No FIFA squad list yet: the site still needs every team's code, name and flag.
            written.append(_write(out, "squads", [dict(
                team_code=code, team_id=tid, name_it=info.get(code, {}).get("name_it", code),
                iso2=info.get(code, {}).get("iso2"), confederation=info.get(code, {}).get("confederation"),
                coach=None, n=0, avg_age=None, avg_height=None, abroad=0, free_agents=0, club_countries={})
                for tid, code in sorted(team_code.items(), key=lambda kv: kv[1] or "") if code]))
            written.append(_write(out, "clubs_by_country", []))
        if squad:
            rows = _records(con, "select team_code, dob, club_country, height from squad_list")
            coach = dict(con.execute("select team_code, display from coaches where role = 'Head coach'").fetchall()) \
                if "coaches" in have else {}
            team_id = {c: t for t, c in team_code.items() if c}
            squads = []
            for code in sorted({r["team_code"] for r in rows}):
                mine = [r for r in rows if r["team_code"] == code]
                ages = [(TOURNAMENT_START - r["dob"]).days / 365.25 for r in mine if r["dob"]]
                heights = [r["height"] for r in mine if r["height"]]
                abroad = [r["club_country"] for r in mine if r["club_country"] and r["club_country"] != code]
                countries: dict[str, int] = {}
                for r in mine:
                    if r["club_country"]:
                        countries[r["club_country"]] = countries.get(r["club_country"], 0) + 1
                squads.append(dict(
                    team_code=code, team_id=team_id.get(code), name_it=info.get(code, {}).get("name_it", code),
                    iso2=info.get(code, {}).get("iso2"), confederation=info.get(code, {}).get("confederation"),
                    coach=coach.get(code), n=len(mine),
                    avg_age=round(sum(ages) / len(ages), 1) if ages else None,
                    avg_height=round(sum(heights) / len(heights), 1) if heights else None,
                    abroad=len(abroad), free_agents=sum(1 for r in mine if not r["club_country"]),
                    club_countries=dict(sorted(countries.items(), key=lambda kv: -kv[1]))))
            written.append(_write(out, "squads", squads))
            written.append(_write(out, "clubs_by_country", _records(con, """
                select club_country, team_code, count(*) as n from squad_list
                where club_country is not null group by 1, 2 order by 1, 3 desc""")))
            if "coaches" in have:
                written.append(_write(out, "coaches", _records(con, "select * from coaches")))

        written.append(_write(out, "codes", code_rows))
        written.append(_write(out, "glossary", {lang: tomllib.loads(f.read_text(encoding="utf-8"))
                                               for lang, f in GLOSSARIES.items() if f.exists()}))
        meta = _records(con, "select * from meta")[0] if "meta" in have else {}
        # The emblem is a FIFA trademark kept only locally (git-ignored): tell the site whether it exists.
        meta["emblem"] = next((f"assets/{f.name}" for f in sorted((out.parent / "assets").glob("emblem.*"))), None)
        meta["gem_rule"] = gem_rule
        meta["role_metrics"] = {r: [m for m, _ in sorted(w.items(), key=lambda kv: -kv[1])]  # most weight first
                                for r, w in load_config().weights.items()}
        meta["site_exported_utc"] = dt.datetime.now(dt.UTC).replace(tzinfo=None, microsecond=0)
        written.append(_write(out, "meta", meta))
        return [str(p) for p in written]
    finally:
        con.close()
