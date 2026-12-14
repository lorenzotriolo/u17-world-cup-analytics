"""Tournament rating: what a player did in the tournament, as opposed to the role score's estimate of his level.

The role score (models.performance) shrinks every metric through a hierarchical model, so rare events such as goals
and assists, which over 3-8 matches cannot be told apart from luck, end up close to the role average. That is the
right answer to "how good is he", not to "who had the best tournament". The rating answers the second question:

- per metric, the player's observed production, with two matches of role-average production added (counts: K
  units of exposure, rates: K_ATTEMPTS attempts, goals prevented: K expected goals) so one lucky match is not a rate;
- half of it is per 90 minutes (efficiency), half is the tournament total (contribution: more minutes, more weight);
  rates such as pass accuracy count the same in both halves;
- each half is z-scored across the role's players with at least REF_MINUTES, then weighted with the role weights
  plus the [rating.<role>] weights of config/roles.toml (goals and assists count more for attacking roles).

The same metric definitions as the role score are used (models.shrinkage.metric_frame): defensive volume is scaled
by the opponent's possession, goals prevented compare goals conceded with the expected goals of the shots on target.
There is no opponent adjustment: the rating describes what happened. Matches are weighed by stage (STAGE_WEIGHT):
what a player does in a knockout match counts a little more, up to 1.5 times a group match for the final. The step is
kept small on purpose: the total half of the rating already favours the teams that went far (more matches, more
actions), and with +0.25 a round the rankings filled up with semi-finalists (20 of the top 50 against 17 with +0.1).

The same rating is also computed on one phase alone (PHASES: the group stage, the knockout matches), to follow how
players did over time: table player_rating_phase, the site's team of the tournament by phase. Within a phase,
minutes and z-scores are those of that phase.
"""

from __future__ import annotations

import duckdb
import numpy as np
import polars as pl

from u17 import db
from u17.models import shrinkage
from u17.models.roles import RolesConfig, load_config

K = 2.0             # prior exposure: two matches (or two expected goals for goals prevented)
K_ATTEMPTS = 20.0   # prior attempts for rates
W_PER90 = 0.5       # share of the rating from per-90 production; the rest is the tournament total
REF_MINUTES = 180   # the players the z-scores are taken over (two full matches)
MIN_MINUTES = 90    # players rated
# Weight of a match by stage: +0.1 a round after the group stage; the third-place match counts like a round of 16.
STAGE_WEIGHT = dict(group=1.0, r32=1.1, r16=1.2, qf=1.3, sf=1.4, third=1.2, final=1.5)
PHASES = dict(group=("group",), knockout=("r32", "r16", "qf", "sf", "third", "final"))

SCHEMA = dict(player_id=pl.Utf8, role=pl.Utf8, minutes=pl.Float64, rating=pl.Float64, per90=pl.Float64,
              total=pl.Float64)


def _z(x: np.ndarray, ref: np.ndarray) -> np.ndarray:
    sd = x[ref].std()
    return (x - x[ref].mean()) / sd if sd > 0 else np.zeros_like(x)


def role_rating(frame: pl.DataFrame, minutes: pl.DataFrame, weights: dict[str, float], kinds: dict[str, str], *,
                min_minutes: float = MIN_MINUTES, ref_minutes: float = REF_MINUTES) -> pl.DataFrame:
    """Rating of the players of one role.

    frame: player_id, metric, y, n (totals over the tournament). For kind "count" n is exposure in 90-minute units,
    for "rate" y = successes and n = attempts, for "stopping" y = goals conceded and n = expected goals.
    minutes: player_id, minutes (tournament total). Returns player_id, minutes, rating, per90, total.
    """
    mins = minutes.filter(pl.col("minutes") >= min_minutes).sort("player_id")
    ids = mins["player_id"].to_list()
    if len(ids) < 2:
        return pl.DataFrame(schema={k: v for k, v in SCHEMA.items() if k != "role"})
    m_arr = mins["minutes"].to_numpy()
    ref = m_arr >= ref_minutes
    if ref.sum() < 2:
        ref = np.ones_like(ref)
    pos = {p: i for i, p in enumerate(ids)}
    w = {m: v for m, v in weights.items() if v > 0 and m in kinds}
    z_per90, z_total = np.zeros(len(ids)), np.zeros(len(ids))
    for metric, wt in w.items():
        y, n = np.zeros(len(ids)), np.zeros(len(ids))
        for r in frame.filter(pl.col("metric") == metric).iter_rows(named=True):
            if r["player_id"] in pos:
                y[pos[r["player_id"]]] += r["y"] or 0.0
                n[pos[r["player_id"]]] += r["n"] or 0.0
        kind = kinds[metric]
        if kind == "rate":
            p0 = y.sum() / n.sum() if n.sum() > 0 else 0.0
            per90 = total = (y + K_ATTEMPTS * p0) / (n + K_ATTEMPTS)
        else:
            r0 = y.sum() / n.sum() if n.sum() > 0 else 0.0
            per90 = (y + K * r0) / (n + K)
            if kind == "stopping":  # goals prevented: higher is better
                per90, total = 1.0 - per90, n - y
            else:
                total = y
        z_per90 += wt * _z(per90, ref)
        z_total += wt * _z(total, ref)
    wsum = sum(w.values()) or 1.0
    per90_score, total_score = z_per90 / wsum, z_total / wsum
    return pl.DataFrame(dict(player_id=ids, minutes=m_arr, rating=W_PER90 * per90_score + (1 - W_PER90) * total_score,
                             per90=per90_score, total=total_score))


def weighted_totals(rows: pl.DataFrame, stage: dict[str, str]) -> pl.DataFrame:
    """rows: player_id, match_id, y, n (one per player-match). Returns player_id, y, n summed over matches, each match
    multiplied by the weight of its stage (STAGE_WEIGHT; a match of unknown stage counts once)."""
    w = rows["match_id"].map_elements(lambda m: STAGE_WEIGHT.get(stage.get(m, ""), 1.0), return_dtype=pl.Float64)
    return (rows.with_columns(w.alias("w"))
            .group_by("player_id")
            .agg((pl.col("y").cast(pl.Float64) * pl.col("w")).sum().alias("y"),
                 (pl.col("n").cast(pl.Float64) * pl.col("w")).sum().alias("n")))


def in_phase(rows: pl.DataFrame, stage: dict[str, str], phase: str | None) -> pl.DataFrame:
    """rows with a match_id column, limited to the matches of one phase (key of PHASES); phase None keeps them all."""
    if phase is None:
        return rows
    keep = [m for m, s in stage.items() if s in PHASES[phase]]
    return rows.filter(pl.col("match_id").cast(pl.Utf8).is_in(keep))


def _kind(metric: str, cfg: RolesConfig) -> str:
    if metric == shrinkage.SHOT_STOPPING:
        return "stopping"
    return "rate" if metric in cfg.rate_metrics else "count"


def _totals(con: duckdb.DuckDBPyConnection, metric: str, role: str, cfg: RolesConfig,
            stage: dict[str, str] | None = None, phase: str | None = None) -> pl.DataFrame:
    kind = _kind(metric, cfg)
    if stage is None:
        stage = dict(con.execute("select match_id, stage from matches").fetchall())
    df = shrinkage.metric_frame(con, metric, [role], kind == "rate",
                                "attack" if metric in cfg.defensive_metrics else "weakness", keep_match=True)
    if df.is_empty():
        return pl.DataFrame(schema=dict(player_id=pl.Utf8, metric=pl.Utf8, y=pl.Float64, n=pl.Float64))
    if kind == "rate":
        y, n = pl.col("successes"), pl.col("attempts")
    else:
        y = pl.col("value")
        n = pl.col("exposure") if "exposure" in df.columns else pl.col("minutes") / 90.0
    rows = df.select("player_id", pl.col("match_id").cast(pl.Utf8), y.cast(pl.Float64).alias("y"), n.cast(pl.Float64).alias("n"))
    return (weighted_totals(in_phase(rows, stage, phase), stage).with_columns(pl.lit(metric).alias("metric"))
            .select("player_id", "metric", "y", "n"))


def _rate(con: duckdb.DuckDBPyConnection, cfg: RolesConfig, stage: dict[str, str],
          phase: str | None = None) -> pl.DataFrame:
    """Ratings of every role over the whole tournament (phase None) or over one phase."""
    minutes = con.sql("""select s.player_id, r.role, s.match_id, s.value::double as minutes from player_match_stats s
                         join player_roles r using (player_id)
                         where s.metric = 'minutes_played' and s.source = 'fotmob' and s.value > 0""").pl()
    minutes = (in_phase(minutes, stage, phase).group_by("player_id", "role")
               .agg(pl.col("minutes").sum()))
    out = []
    for role in cfg.weights:
        weights = cfg.rating_weights(role)
        kinds = {m: _kind(m, cfg) for m in weights}
        frame = pl.concat([_totals(con, m, role, cfg, stage, phase) for m in weights])
        rated = role_rating(frame, minutes.filter(pl.col("role") == role).drop("role"), weights, kinds)
        out.append(rated.with_columns(pl.lit(role).alias("role")).select(list(SCHEMA)))
    return pl.concat(out) if out else pl.DataFrame(schema=SCHEMA)


def run(con: duckdb.DuckDBPyConnection, cfg: RolesConfig | None = None) -> None:
    cfg = cfg or load_config()
    stage = dict(con.execute("select match_id, stage from matches").fetchall())
    db.replace(con, "player_rating", _rate(con, cfg, stage))
    by_phase = [_rate(con, cfg, stage, ph).with_columns(pl.lit(ph).alias("phase")) for ph in PHASES]
    db.replace(con, "player_rating_phase", pl.concat(by_phase))
