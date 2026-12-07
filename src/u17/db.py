"""DuckDB schema and upsert helper. All ids are VARCHAR (source ids as strings)."""

from __future__ import annotations

from pathlib import Path

import duckdb
import polars as pl

SCHEMA = """
create table if not exists teams (
    team_id varchar primary key, name varchar, short_name varchar, grp varchar,
    confederation varchar, fifa_rank integer, country_code varchar
);
create table if not exists matches (
    match_id varchar primary key, stage varchar, round_label varchar, grp varchar, kickoff_utc timestamp,
    home_id varchar, away_id varchar, home_goals integer, away_goals integer, went_et boolean,
    pens_home integer, pens_away integer, status varchar
);
create table if not exists players (
    player_id varchar primary key, fotmob_id varchar, name varchar, team_id varchar, age integer,
    country_code varchar, club_name varchar, usual_position integer
);
create table if not exists lineups (
    match_id varchar, player_id varchar, team_id varchar, started boolean, minutes integer, position_id integer,
    primary key (match_id, player_id)
);
create table if not exists player_match_stats (
    match_id varchar, player_id varchar, source varchar, metric varchar, value double, attempts double,
    primary key (match_id, player_id, source, metric)
);
create table if not exists team_match_stats (
    match_id varchar, team_id varchar, source varchar, metric varchar, value double,
    primary key (match_id, team_id, source, metric)
);
create table if not exists shots (
    source varchar, shot_id varchar, match_id varchar, player_id varchar, team_id varchar, minute integer,
    x double, y double, situation varchar, body_part varchar, outcome varchar, xg double,
    primary key (source, shot_id)
);
create table if not exists standings (
    grp varchar, team_id varchar, played integer, w integer, d integer, l integer, gf integer, ga integer,
    gd integer, pts integer, rank integer, primary key (grp, team_id)
);
create table if not exists bracket (
    match_id varchar primary key, stage varchar, home_id varchar, away_id varchar, winner_id varchar,
    draw_order integer
);
"""


def connect(path: Path = Path("data/u17.duckdb"), read_only: bool = False) -> duckdb.DuckDBPyConnection:
    path = Path(path)
    if not read_only:
        path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(path), read_only=read_only)


# Tables filled from SofaScore (shot maps, player profiles) and Transfermarkt (nation context) by the
# data collection, which is not part of this repository. The models read them.
SOURCE_SCHEMA = """
create table if not exists ss_events (
    ss_event_id varchar primary key, match_id varchar, home_name varchar, away_name varchar, start_utc timestamp
);
create table if not exists ss_players (
    ss_player_id varchar primary key, name varchar, short_name varchar, dob date, height_cm integer,
    user_count integer, country_code varchar, position varchar
);
create table if not exists ss_appearances (
    ss_event_id varchar, ss_player_id varchar, team_name varchar, minutes integer, position varchar,
    substitute boolean, rating double, primary key (ss_event_id, ss_player_id)
);
create table if not exists ss_shots (
    shot_id varchar primary key, ss_event_id varchar, ss_player_id varchar, is_home boolean, minute integer,
    x double, y double, situation varchar, body_part varchar, outcome varchar, xg double,
    goal_type varchar
);
create table if not exists tm_players (
    tm_id varchar primary key, name varchar, dob date, team_vid varchar, team_name varchar, position varchar,
    club_id varchar, club_name varchar, height_cm integer, foot varchar, caps integer, market_value_eur double
);
create table if not exists tm_clubs (
    club_id varchar primary key, name varchar, league_name varchar, tier integer
);
create table if not exists nation_context (
    team_id varchar primary key, nation varchar, fifa_rank integer, fifa_points integer, confederation varchar,
    u17_appearances integer
);
"""


def init_source_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(SOURCE_SCHEMA)


def init_schema(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(SCHEMA)
    con.execute("alter table bracket add column if not exists draw_order integer")
    con.execute("alter table players add column if not exists shirt_number integer")


def upsert(con: duckdb.DuckDBPyConnection, table: str, df: pl.DataFrame, keys: list[str]) -> int:
    """Replace rows whose key matches a row of df, then insert df (columns matched by name)."""
    if df.is_empty():
        return 0
    con.register("_upsert_df", df.to_arrow())
    try:
        cond = " and ".join(f"t.{k} = d.{k}" for k in keys)
        con.execute(f"delete from {table} t using _upsert_df d where {cond}")
        cols = ", ".join(df.columns)
        con.execute(f"insert into {table} ({cols}) select {cols} from _upsert_df")
    finally:
        con.unregister("_upsert_df")
    return df.height


def replace(con: duckdb.DuckDBPyConnection, table: str, df: pl.DataFrame, ddl: str | None = None) -> int:
    """Fully replace a derived table (model outputs)."""
    con.register("_replace_df", df.to_arrow())
    try:
        con.execute(f"create or replace table {table} as select * from _replace_df")
    finally:
        con.unregister("_replace_df")
    return df.height
