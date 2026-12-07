"""Group standings, best third-placed teams and knockout winners."""

from __future__ import annotations

import logging

import polars as pl

log = logging.getLogger(__name__)


def compute_standings(matches: pl.DataFrame) -> pl.DataFrame:
    """Group tables from finished group matches. Tiebreak: pts, goal difference, goals for, team id."""
    gm = matches.filter((pl.col("stage") == "group") & (pl.col("grp").is_not_null()))
    teams = pl.concat([
        gm.select(pl.col("grp"), pl.col("home_id").alias("team_id")),
        gm.select(pl.col("grp"), pl.col("away_id").alias("team_id")),
    ]).unique()
    fin = gm.filter(pl.col("status") == "finished")
    side = pl.concat([
        fin.select("grp", pl.col("home_id").alias("team_id"), pl.col("home_goals").alias("gf"), pl.col("away_goals").alias("ga")),
        fin.select("grp", pl.col("away_id").alias("team_id"), pl.col("away_goals").alias("gf"), pl.col("home_goals").alias("ga")),
    ])
    agg = side.group_by("grp", "team_id").agg(
        played=pl.len(),
        w=(pl.col("gf") > pl.col("ga")).sum(),
        d=(pl.col("gf") == pl.col("ga")).sum(),
        l=(pl.col("gf") < pl.col("ga")).sum(),
        gf=pl.col("gf").sum(),
        ga=pl.col("ga").sum(),
    )
    st = (
        teams.join(agg, on=["grp", "team_id"], how="left")
        .with_columns(pl.col(c).fill_null(0).cast(pl.Int32) for c in ["played", "w", "d", "l", "gf", "ga"])
        .with_columns(gd=pl.col("gf") - pl.col("ga"), pts=pl.col("w") * 3 + pl.col("d"))
    )
    h2h = _head_to_head(st, fin)
    st = (
        st.join(h2h, on=["grp", "team_id"], how="left")
        .sort(["grp", "pts", "h2h_pts", "h2h_gd", "h2h_gf", "gd", "gf", "team_id"],
              descending=[False, True, True, True, True, True, True, False])
        .drop("h2h_pts", "h2h_gd", "h2h_gf")
    )
    return st.with_columns(rank=pl.int_range(1, pl.len() + 1).over("grp").cast(pl.Int32))


def _head_to_head(st: pl.DataFrame, fin: pl.DataFrame) -> pl.DataFrame:
    """FIFA 2026-style tiebreak: mini-table among teams level on points (h2h pts, gd, gf)."""
    rows = []
    for (grp, pts), tied in st.group_by(["grp", "pts"]):
        ids = set(tied["team_id"].to_list())
        mini = {t: [0, 0, 0] for t in ids}
        if len(ids) > 1:
            for m in fin.filter(
                (pl.col("grp") == grp) & pl.col("home_id").is_in(list(ids)) & pl.col("away_id").is_in(list(ids))
            ).iter_rows(named=True):
                h, a, hg, ag = m["home_id"], m["away_id"], m["home_goals"], m["away_goals"]
                mini[h][0] += 3 if hg > ag else (1 if hg == ag else 0)
                mini[a][0] += 3 if ag > hg else (1 if hg == ag else 0)
                mini[h][1] += hg - ag
                mini[a][1] += ag - hg
                mini[h][2] += hg
                mini[a][2] += ag
        rows += [dict(grp=grp, team_id=t, h2h_pts=v[0], h2h_gd=v[1], h2h_gf=v[2]) for t, v in mini.items()]
    schema = dict(grp=pl.Utf8, team_id=pl.Utf8, h2h_pts=pl.Int64, h2h_gd=pl.Int64, h2h_gf=pl.Int64)
    return pl.DataFrame(rows, schema=schema)


def best_thirds(standings: pl.DataFrame, n: int = 8) -> pl.DataFrame:
    return (
        standings.filter(pl.col("rank") == 3)
        .sort(["pts", "gd", "gf"], descending=True)
        .head(n)
    )


def winner(m: dict) -> str | None:
    if m.get("status") != "finished" or m.get("home_goals") is None:
        return None
    if m["home_goals"] != m["away_goals"]:
        return m["home_id"] if m["home_goals"] > m["away_goals"] else m["away_id"]
    ph, pa = m.get("pens_home"), m.get("pens_away")
    if ph is not None and pa is not None and ph != pa:
        return m["home_id"] if ph > pa else m["away_id"]
    return None


PLAYOFF_STAGE = {"1/16": "r32", "1/8": "r16", "1/4": "qf", "1/2": "sf", "final": "final"}
KO_ORDER = ["r32", "r16", "qf", "sf", "final"]
STAGE_SIZE = {"r32": 16, "r16": 8, "qf": 4, "sf": 2, "final": 1, "third": 1}


def next_slot(stage: str, draw_order: int) -> tuple[str, int, str] | None:
    """Where the winner of matchup `draw_order` of `stage` plays next: (stage, draw_order, side)."""
    i = KO_ORDER.index(stage)
    if i == len(KO_ORDER) - 1:
        return None
    return KO_ORDER[i + 1], (draw_order + 1) // 2, "home" if draw_order % 2 else "away"


def draw_orders(playoff: dict | None) -> tuple[dict[str, int], dict[tuple[str, frozenset], int]]:
    """FotMob playoff block -> draw order by match id, and by (stage, team pair) for matchups without a match id."""
    by_id: dict[str, int] = {}
    by_pair: dict[tuple[str, frozenset], int] = {}
    for rnd in (playoff or {}).get("rounds", []):
        stage = PLAYOFF_STAGE.get(rnd.get("stage"))
        if not stage:
            continue
        for mu in rnd.get("matchups", []):
            order = 1 if stage == "final" else mu.get("drawOrder")
            if order is None:
                continue
            for m in mu.get("matches") or []:
                if m.get("matchId") is not None:
                    by_id[str(m["matchId"])] = int(order)
            if mu.get("homeTeamId") and mu.get("awayTeamId"):
                by_pair[(stage, frozenset({str(mu["homeTeamId"]), str(mu["awayTeamId"])}))] = int(order)
    return by_id, by_pair


def compute_bracket(matches: pl.DataFrame, playoff: dict | None = None) -> pl.DataFrame:
    by_id, by_pair = draw_orders(playoff)
    ko = matches.filter(pl.col("stage") != "group")
    rows = []
    for m in ko.iter_rows(named=True):
        order = by_id.get(str(m["match_id"]))
        if order is None and m["home_id"] and m["away_id"]:
            order = by_pair.get((m["stage"], frozenset({str(m["home_id"]), str(m["away_id"])})))
        rows.append(dict(match_id=m["match_id"], stage=m["stage"], home_id=m["home_id"], away_id=m["away_id"],
                         winner_id=winner(m), draw_order=order))
    # matches FotMob did not place but whose teams are known: give them the free draw orders of their round,
    # in match id order (a placeholder with no teams yet stays unplaced: the simulation plays it anyway)
    guessed = 0
    unplaced = lambda r: r["draw_order"] is None and r["home_id"] and r["away_id"]  # noqa: E731
    for stage in {r["stage"] for r in rows if unplaced(r) and r["stage"] in STAGE_SIZE}:
        same = [r for r in rows if r["stage"] == stage]
        free = iter(sorted(set(range(1, STAGE_SIZE[stage] + 1)) - {r["draw_order"] for r in same}))
        for r in sorted((r for r in same if unplaced(r)), key=lambda r: str(r["match_id"])):
            r["draw_order"] = next(free, None)
            guessed += r["draw_order"] is not None
    if guessed:
        log.warning("bracket: %d knockout matches placed by match id order (FotMob draw order missing)", guessed)
    schema = dict(match_id=pl.Utf8, stage=pl.Utf8, home_id=pl.Utf8, away_id=pl.Utf8, winner_id=pl.Utf8,
                  draw_order=pl.Int32)
    return pl.DataFrame(rows, schema=schema)
