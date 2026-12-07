"""Hidden gems: strong role performance + high obscurity + enough minutes to trust the estimate."""

from __future__ import annotations

import json
from dataclasses import dataclass

import duckdb
import polars as pl

from u17 import db
from u17.config import load_settings
from u17.models.roles import RolesConfig, load_config

OBSCURITY_REASON_MIN = 0.6
N_METRIC_REASONS = 3


@dataclass(frozen=True)
class GemRules:
    min_minutes: float
    min_p_top20: float
    min_obscurity: float

    @classmethod
    def from_settings(cls) -> "GemRules":
        m = load_settings().model
        return cls(m.gem_min_minutes, m.gem_min_p_top20, m.gem_min_obscurity)


def run(con: duckdb.DuckDBPyConnection, rules: GemRules | None = None, cfg: RolesConfig | None = None) -> None:
    rules = rules or GemRules.from_settings()
    cfg = cfg or load_config()
    base = con.execute("""
        with mins as (select player_id, sum(value) as minutes from player_match_stats
                      where metric = 'minutes_played' and source = 'fotmob' group by 1)
        select p.player_id, p.role, coalesce(m.minutes, 0), p.p_top20, o.total, o.nation, o.club, o.media
        from player_performance p
        join player_obscurity o using (player_id)
        left join mins m using (player_id)
    """).fetchall()
    z: dict[str, list[tuple[str, float]]] = {}
    for pid, metric, zm in con.execute("select player_id, metric, z_mean from player_metric_z").fetchall():
        z.setdefault(pid, []).append((metric, zm))

    rows = []
    for pid, role, minutes, p_top, total, nation, club, media in base:
        is_gem = minutes >= rules.min_minutes and p_top >= rules.min_p_top20 and total >= rules.min_obscurity
        weights = cfg.weights.get(role, {})
        contrib = sorted(((m, zm * weights.get(m, 0.0), zm) for m, zm in z.get(pid, []) if m in weights),
                         key=lambda t: t[1], reverse=True)
        reasons = [dict(kind="metric", metric=m, z=round(zm, 2)) for m, _, zm in contrib[:N_METRIC_REASONS]]
        reasons += [dict(kind="obscurity", component=c, value=round(v, 2))
                    for c, v in (("nation", nation), ("club", club), ("media", media)) if v > OBSCURITY_REASON_MIN]
        rows.append(dict(player_id=pid, role=role, minutes=float(minutes), p_top20=p_top, obscurity=total,
                         gem=bool(is_gem), reasons=json.dumps(reasons)))
    db.replace(con, "hidden_gems", pl.DataFrame(rows, schema=dict(
        player_id=pl.Utf8, role=pl.Utf8, minutes=pl.Float64, p_top20=pl.Float64, obscurity=pl.Float64,
        gem=pl.Boolean, reasons=pl.Utf8)))
