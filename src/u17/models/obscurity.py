"""Obscurity score in [0, 1] (1 = most obscure): nation, club and media components.

- nation = mean(percentile of senior FIFA rank among tournament teams, 1 − percentile of past U17 World Cup
  appearances). Best past stage is not available (dropped in Task 6).
- club = (tier − 1) / 4, from the club on the official FIFA squad list: config/club_tiers.csv (regex on the club
  name, for the big academies) or else config/country_tiers.csv (the football of the club's country; a country not
  listed is tier 5); a player not on the FIFA list = UNKNOWN_CLUB.
- media = 1 − percentile of SofaScore followers; no SofaScore profile = UNKNOWN. Wikipedia is not used (its API
  refused our client).

Transfermarkt never enters the index: it covers only some of the players, mostly those in the big leagues, so its
gaps are not random and would make whole regions look obscure. Its values are shown for information only.
- total = weighted mean with settings.model.obscurity_weights.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

import duckdb
import numpy as np
import polars as pl

from u17 import db
from u17.config import load_settings
from u17.names import person_key

UNKNOWN = 0.5
UNKNOWN_CLUB = 0.75
LAST_TIER = 5


def _pct(values: dict[str, float | None]) -> dict[str, float]:
    """Percentile rank in [0, 1] (ties averaged); None stays missing."""
    known = {k: v for k, v in values.items() if v is not None}
    if len(known) < 2:
        return {k: UNKNOWN for k in known}
    keys = list(known)
    arr = np.array([known[k] for k in keys], dtype=float)
    order = arr.argsort(kind="stable")
    ranks = np.empty(len(arr))
    ranks[order] = np.arange(len(arr))
    for v in np.unique(arr):  # average ties
        m = arr == v
        ranks[m] = ranks[m].mean()
    return dict(zip(keys, ranks / (len(arr) - 1)))


def _read_csv(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_country_tiers(path: Path = Path("config/country_tiers.csv")) -> dict[str, int]:
    return {r["fifa"]: int(r["tier"]) for r in _read_csv(path)}


def club_tier(club_name: str | None, country: str | None, country_tiers: dict[str, int],
              club_patterns: list[tuple[re.Pattern, int]]) -> int | None:
    """Tier 1 (most followed) to 5: a known academy by name, else the club's country; None if nothing is known."""
    key = person_key(club_name)
    if key:
        for pat, tier in club_patterns:
            if pat.search(key):
                return tier
    return country_tiers.get(country, LAST_TIER) if country else None


def run(con: duckdb.DuckDBPyConnection, country_tiers_csv: Path = Path("config/country_tiers.csv"),
        weights: dict[str, float] | None = None, club_tiers_csv: Path = Path("config/club_tiers.csv")) -> None:
    weights = weights or load_settings().model.obscurity_weights
    country_tiers = load_country_tiers(country_tiers_csv)
    club_patterns = [(re.compile(r["club_pattern"]), int(r["tier"])) for r in _read_csv(club_tiers_csv)]

    nations = con.execute("select team_id, fifa_rank, u17_appearances from nation_context").fetchall()
    rank_pct = _pct({t: r for t, r, _ in nations})
    app_pct = _pct({t: a for t, _, a in nations})

    have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
    squad_cols, squad_join = "null, null", ""
    if {"squad_list", "squad_links"} <= have:  # official FIFA list: the club and its country for every player
        squad_cols = "sq.club, sq.club_country"
        squad_join = ("left join squad_links k on k.player_id = p.player_id "
                      "left join squad_list sq on sq.team_code = k.team_code and sq.number = k.number")
    players = con.execute(f"""
        select p.player_id, p.team_id, {squad_cols}, sp.user_count
        from players p
        left join player_links l using (player_id)
        left join ss_players sp on sp.ss_player_id = l.ss_player_id
        {squad_join}
    """).fetchall()
    follower_pct = _pct({pid: uc for pid, *_, uc in players})

    rows = []
    for pid, team, club, country, _ in players:
        nation = np.mean([rank_pct.get(team, UNKNOWN), 1 - app_pct[team] if team in app_pct else UNKNOWN])
        tier = club_tier(club, country, country_tiers, club_patterns)
        club_s = (tier - 1) / 4 if tier else UNKNOWN_CLUB
        media = 1 - follower_pct[pid] if pid in follower_pct else UNKNOWN
        total = (weights["nation"] * nation + weights["club"] * club_s + weights["media"] * media) / sum(weights.values())
        rows.append(dict(player_id=pid, nation=float(nation), club=float(club_s), media=float(media), total=float(total)))
    db.replace(con, "player_obscurity", pl.DataFrame(rows, schema=dict(
        player_id=pl.Utf8, nation=pl.Float64, club=pl.Float64, media=pl.Float64, total=pl.Float64)))
