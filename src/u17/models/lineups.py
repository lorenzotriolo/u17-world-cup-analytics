"""Formations and typical line-up of each team, from the starters' pitch positions.

FotMob's positionId is a pitch grid: tens = line from own goal (1 = keeper ... 11 = lone striker), units = column
across the pitch. A formation is the number of outfield starters on each line, from the back ("4-1-3-2").
The typical line-up uses the team's most used formation: for each of its positions, the player who started there
most often in those matches (more minutes break ties), each player in one position only. Positions and players are
matched together (an optimal assignment), so players who swapped places never leave a position empty.

The best line-up (team_best_xi) keeps the most used formation and puts in each position the best tournament rating
(models.rating) among the players who fit it: those whose role is usually played there (ROLE_SHARE of the starters
in that position across the tournament) or who started there or in the mirrored position on the other flank.
A player without a rating (under 90 minutes) or who does not fit is picked only when nobody else can fill the spot.
"""

from __future__ import annotations

from collections import Counter, defaultdict

import duckdb
import numpy as np
import polars as pl
from scipy.optimize import linear_sum_assignment

from u17 import db

ROLE_SHARE = 0.15   # a role fits a position if at least this share of the tournament's starters there had it
MIN_SEEN = 10       # positions seen fewer times borrow the role shares of their whole line
UNRATED = -3.0      # value of a player without a rating: below any rated player who fits
MISFIT = -1e3       # a position a player neither started in nor fits by role: only to avoid an empty spot


def formation(positions: list[int]) -> str:
    lines = Counter(p // 10 for p in positions if p and p // 10 > 1)
    return "-".join(str(lines[k]) for k in sorted(lines))


def mirror(pos: int) -> int:
    """The same position on the other flank (32 <-> 38, 83 <-> 87); central columns map to themselves."""
    line, col = divmod(pos, 10)
    return line * 10 + (10 - col) if 1 <= col <= 9 else pos


def roles_at(seen: list[tuple[int, str]]) -> dict[int, set[str]]:
    """seen: (position_id, role) of every start. Roles that fit each position (see ROLE_SHARE, MIN_SEEN)."""
    by_pos: dict[int, Counter] = defaultdict(Counter)
    by_line: dict[int, Counter] = defaultdict(Counter)
    for pos, role in seen:
        by_pos[pos][role] += 1
        by_line[pos // 10][role] += 1
    out = {}
    for pos, cnt in by_pos.items():
        use = cnt if sum(cnt.values()) >= MIN_SEEN else by_line[pos // 10]
        n = sum(use.values())
        out[pos] = {r for r, k in use.items() if k / n >= ROLE_SHARE}
    return out


def best_xi(slots: list[int], players: list[dict], fits: dict[int, set[str]]) -> list[tuple[int, str]]:
    """slots: position_ids of the formation. players: player_id, role, rating (None if unrated), starts
    {position_id: n}. Returns (position_id, player_id), each player once, maximising the ratings of fitting players."""
    if not slots or not players:
        return []

    def value(pos: int, p: dict) -> float:
        starts = p["starts"].get(pos, 0) + p["starts"].get(mirror(pos), 0)
        r = p["rating"] if p["rating"] is not None else UNRATED
        fit = starts > 0 or p["role"] in fits.get(pos, set())
        return (r if fit else MISFIT + r) + 0.01 * starts

    v = np.array([[value(pos, p) for p in players] for pos in slots])
    rows_i, cols_j = linear_sum_assignment(v, maximize=True)
    return [(slots[i], players[j]["player_id"]) for i, j in zip(rows_i, cols_j)]


def run(con: duckdb.DuckDBPyConnection) -> None:
    rows = con.execute("""select match_id, team_id, player_id, position_id, coalesce(minutes, 0)
                          from lineups where started and position_id is not null
                          order by team_id, match_id""").fetchall()
    matches: dict[tuple[str, str], list[tuple[str, int, float]]] = defaultdict(list)
    for mid, tid, pid, pos, mins in rows:
        matches[(tid, mid)].append((pid, int(pos), float(mins)))
    by_team: dict[str, list[tuple[str, list[tuple[str, int, float]]]]] = defaultdict(list)
    for (tid, mid), xi in matches.items():
        by_team[tid].append((formation([p for _, p, _ in xi]), xi))

    have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
    role = dict(con.execute("select player_id, role from player_roles").fetchall()) if "player_roles" in have else {}
    rating = dict(con.execute("select player_id, rating from player_rating").fetchall()) \
        if "player_rating" in have else {}
    fits = roles_at([(int(pos), role[pid]) for _, _, pid, pos, _ in rows if pid in role])
    starts_at: dict[str, Counter] = defaultdict(Counter)
    for _, _, pid, pos, _ in rows:
        starts_at[pid][int(pos)] += 1
    squad: dict[str, set[str]] = defaultdict(set)
    for tid, pid in con.execute("select distinct team_id, player_id from lineups where coalesce(minutes, 0) > 0").fetchall():
        squad[tid].add(pid)

    form_rows, xi_rows, best_rows = [], [], []
    for tid, games in sorted(by_team.items()):
        used = Counter(f for f, _ in games)
        for f, n in used.items():
            form_rows.append(dict(team_id=tid, formation=f, matches=n))
        top = max(used, key=lambda f: (used[f], max(i for i, (g, _) in enumerate(games) if g == f)))  # tie: latest
        starts: Counter = Counter()
        minutes: Counter = Counter()
        positions: set[int] = set()
        for f, xi in games:
            if f != top:
                continue
            for pid, pos, mins in xi:
                starts[(pos, pid)] += 1
                minutes[(pos, pid)] += mins
                positions.add(pos)
        pos_list = sorted(positions)
        players = sorted({pid for _, pid in starts})
        # value of putting a player in a position: starts there first, minutes there next, his starts in the
        # formation anywhere last (so a position nobody else can fill goes to a regular, not to anyone)
        anywhere = Counter()
        for (pos, pid), n in starts.items():
            anywhere[pid] += n
        value = np.array([[starts[(pos, pid)] * 1e6 + minutes[(pos, pid)] + anywhere[pid] * 1e-3 for pid in players]
                          for pos in pos_list])
        rows_i, cols_j = linear_sum_assignment(value, maximize=True)
        for i, j in zip(rows_i, cols_j):
            pos, pid = pos_list[i], players[j]
            xi_rows.append(dict(team_id=tid, formation=top, position_id=pos, player_id=pid, starts=starts[(pos, pid)],
                                matches=used[top]))
        side = [dict(player_id=p, role=role.get(p), rating=rating.get(p), starts=dict(starts_at[p]))
                for p in sorted(squad[tid])]
        for pos, pid in best_xi(pos_list, side, fits):
            best_rows.append(dict(team_id=tid, formation=top, position_id=pos, player_id=pid, rating=rating.get(pid),
                                  starts=starts_at[pid][pos] + (starts_at[pid][mirror(pos)] if mirror(pos) != pos else 0),
                                  matches=len(games)))
    db.replace(con, "team_formation", pl.DataFrame(form_rows, schema=dict(
        team_id=pl.Utf8, formation=pl.Utf8, matches=pl.Int64)))
    db.replace(con, "team_lineup", pl.DataFrame(xi_rows, schema=dict(
        team_id=pl.Utf8, formation=pl.Utf8, position_id=pl.Int64, player_id=pl.Utf8, starts=pl.Int64,
        matches=pl.Int64)))
    db.replace(con, "team_best_xi", pl.DataFrame(best_rows, schema=dict(
        team_id=pl.Utf8, formation=pl.Utf8, position_id=pl.Int64, player_id=pl.Utf8, rating=pl.Float64,
        starts=pl.Int64, matches=pl.Int64)))
