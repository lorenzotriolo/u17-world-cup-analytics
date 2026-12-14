"""Role per player (GK, CB, FB, CM, AM_W, ST) and the per-role metric weights from config/roles.toml.

FotMob's positionId is a pitch grid: tens = line from own goal (1 = keeper ... 11 = lone striker),
units = column across the pitch (1 and 9 at the touchlines, 5 in the middle).
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import polars as pl

from u17 import db

ROLES = ("GK", "CB", "FB", "CM", "AM_W", "ST")
SQUAD_POSITION_ROLE = {0: "GK", 1: "CB", 2: "CM", 3: "ST"}  # FotMob usualPlayingPositionId
KNOWN_FOTMOB_METRICS = (
    "accurate_crosses", "accurate_passes", "aerials_won", "assists", "big_chances_created", "big_chances_missed",
    "blocked_shots", "chances_created", "clearances", "defensive_actions", "dispossessed", "dribbled_past",
    "dribbles_succeeded", "duel_lost", "duel_won", "fouls", "goals", "goals_conceded", "ground_duels_won",
    "headed_clearance", "interceptions", "keeper_diving_save", "keeper_high_claim", "keeper_sweeper",
    "long_balls_accurate", "minutes_played", "passes_into_final_third", "punches", "rating", "recoveries", "saves",
    "saves_inside_box", "shot_accuracy", "shots_off_target", "shots_on_target", "tackles", "total_shots", "touches",
    "touches_opp_box", "was_fouled",
)
DERIVED_METRICS = ("save_rate", "xg", "shot_stopping")  # save_rate: shrinkage.DERIVED_RATES; xg: models.xg;
# shot_stopping: shrinkage.shot_stopping_frame


@dataclass(frozen=True)
class RolesConfig:
    weights: dict[str, dict[str, float]]
    rate_metrics: tuple[str, ...]
    defensive_metrics: tuple[str, ...] = ()
    rating: dict[str, dict[str, float]] = field(default_factory=dict)  # extra weights of the tournament rating

    def metrics(self) -> set[str]:
        return {m for w in self.weights.values() for m in w}

    def rating_weights(self, role: str) -> dict[str, float]:
        """Weights of the tournament rating: the role weights, with the [rating.<role>] ones on top."""
        return {**self.weights.get(role, {}), **self.rating.get(role, {})}


def load_config(path: Path = Path("config/roles.toml")) -> RolesConfig:
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    return RolesConfig(weights={r: {m: float(v) for m, v in w.items()} for r, w in raw["roles"].items()},
                       rate_metrics=tuple(raw.get("rate_metrics", [])),
                       defensive_metrics=tuple(raw.get("defensive_metrics", [])),
                       rating={r: {m: float(v) for m, v in w.items()} for r, w in raw.get("rating", {}).items()})


def role_for_position(pos: int | None) -> str | None:
    if pos is None:
        return None
    row, col = divmod(int(pos), 10)
    wide, touchline = col in (1, 2, 8, 9), col in (1, 9)
    if row <= 1:
        return "GK"
    if row == 3:
        return "FB" if wide else "CB"
    if row in (4, 5, 6):
        return "FB" if wide else "CM"
    if row == 7:
        return "FB" if touchline else "AM_W" if wide else "CM"
    if row == 8:
        return "AM_W"
    if row in (9, 10):
        return "ST" if col in (4, 5, 6) else "AM_W"
    return "ST"


def assign(con: duckdb.DuckDBPyConnection) -> None:
    minutes: dict[str, dict[str, int]] = {}
    for pid, pos, mins in con.execute("select player_id, position_id, minutes from lineups").fetchall():
        role = role_for_position(pos)
        if role:
            minutes.setdefault(pid, {}).setdefault(role, 0)
            minutes[pid][role] += mins or 0
    rows = []
    for pid, usual in con.execute("select player_id, usual_position from players").fetchall():
        by_role = minutes.get(pid)
        role = max(by_role, key=by_role.get) if by_role else SQUAD_POSITION_ROLE.get(usual)
        if role:
            rows.append(dict(player_id=pid, role=role))
    db.replace(con, "player_roles", pl.DataFrame(rows, schema=dict(player_id=pl.Utf8, role=pl.Utf8)))
