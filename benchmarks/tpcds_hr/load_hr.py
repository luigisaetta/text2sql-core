"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Create and load the 14 synthetic HR tables in the schema TPCDS, or drop them.

Connects as TPCDS (tpcds_business_names/db.py): creating tables needs the owner, not the
read-only data user. Steps: create the tables (hr_tables.sql), insert the generated rows,
add and validate the foreign keys (hr_foreign_keys.sql), gather the statistics, grant
READ to the data DB user of .env (T2S_DATA_DB_USER). Run from the repository root:

    # only print the number of rows of each table (no database)
    PYTHONPATH=benchmarks uv run python -m tpcds_hr.load_hr --plan
    # create and load the tables (refused if one of them exists)
    PYTHONPATH=benchmarks uv run python -m tpcds_hr.load_hr
    # drop the HR tables: back to the TPC-DS schema only
    PYTHONPATH=benchmarks uv run python -m tpcds_hr.load_hr --drop
"""

from __future__ import annotations

import argparse
import os
import re
import time
from pathlib import Path

import oracledb
from tpcds_business_names.db import OWNER, connect

from text2sql_core.config import safe_identifier

from .generate import generate

HERE = Path(__file__).resolve().parent
TABLES_FILE = HERE / "hr_tables.sql"
FOREIGN_KEYS_FILE = HERE / "hr_foreign_keys.sql"
BATCH = 10_000


def statements(path: Path) -> list[str]:
    """Split a SQL file into statements, without the comment lines and the semicolons.

    Args:
        path: The SQL file.

    Returns:
        The statements, in order.
    """
    lines = [line for line in path.read_text().splitlines() if not line.startswith("--")]
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


def table_columns() -> dict[str, list[str]]:
    """Read the tables and their columns, in order, from hr_tables.sql.

    Returns:
        Table name -> column names.
    """
    tables = {}
    for ddl in statements(TABLES_FILE):
        name = re.match(r"create table\s+(\w+)", ddl, re.I).group(1).upper()
        body = ddl[ddl.index("(") + 1 : ddl.rindex(")")]
        columns = []
        for line in body.splitlines():
            first = line.strip().split(" ", 1)[0]
            if first and first.lower() != "primary":
                columns.append(first.upper())
        tables[name] = columns
    return tables


def existing_tables(cursor: oracledb.Cursor, names: list[str]) -> list[str]:
    """Return which of the HR tables already exist in the schema.

    Args:
        cursor: An open cursor as TPCDS.
        names: The HR table names.

    Returns:
        The existing ones.
    """
    cursor.execute("SELECT table_name FROM user_tables")
    present = {row[0] for row in cursor}
    return [name for name in names if name in present]


def insert_rows(cursor: oracledb.Cursor, table: str, columns: list[str], rows: list[dict]):
    """Insert the rows of one table in batches.

    Args:
        cursor: An open cursor as TPCDS.
        table: The table name (from hr_tables.sql).
        columns: Its columns, in order.
        rows: The generated rows, dicts by column name.
    """
    binds = ", ".join(f":{n}" for n in range(1, len(columns) + 1))
    sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({binds})"
    values = [tuple(row[column] for column in columns) for row in rows]
    for start in range(0, len(values), BATCH):
        cursor.executemany(sql, values[start : start + BATCH])


def load(connection: oracledb.Connection) -> None:
    """Create, load, constrain, analyze and grant the HR tables.

    Args:
        connection: A connection as TPCDS.

    Raises:
        RuntimeError: If an HR table already exists (drop them first with --drop).
    """
    tables = table_columns()
    cursor = connection.cursor()
    present = existing_tables(cursor, list(tables))
    if present:
        raise RuntimeError(f"already there: {', '.join(present)}; drop them first with --drop")
    print("1. generate the rows")
    rows = generate()
    print("2. create and load the tables")
    for ddl in statements(TABLES_FILE):
        cursor.execute(ddl)
    for table, columns in tables.items():
        started = time.perf_counter()
        insert_rows(cursor, table, columns, rows[table])
        connection.commit()
        elapsed = time.perf_counter() - started
        print(f"  {table:<24} {len(rows[table]):>8,} rows in {elapsed:5.1f}s")
    print("3. foreign keys")
    for ddl in statements(FOREIGN_KEYS_FILE):
        cursor.execute(ddl)
    print(f"  {len(statements(FOREIGN_KEYS_FILE))} added and validated")
    print("4. statistics")
    for table in tables:
        cursor.callproc("DBMS_STATS.GATHER_TABLE_STATS", [OWNER, table])
    # the user name cannot be bound: it is checked as a plain identifier
    reader = safe_identifier(os.environ["T2S_DATA_DB_USER"])
    print("5. read access for", reader)
    for table in tables:
        cursor.execute(f"GRANT READ ON {table} TO {reader}")
    print("done: reindex the schema (t2sql index) to add the HR tables to the index")


def drop(connection: oracledb.Connection) -> None:
    """Drop the HR tables that exist, with their constraints.

    Args:
        connection: A connection as TPCDS.
    """
    cursor = connection.cursor()
    present = existing_tables(cursor, list(table_columns()))
    for table in present:
        cursor.execute(f"DROP TABLE {table} CASCADE CONSTRAINTS PURGE")
        print(f"  dropped {table}")
    print(f"{len(present)} tables dropped")


def plan() -> None:
    """Print the number of rows that would be loaded, without the database."""
    rows = generate()
    for table in table_columns():
        print(f"  {table:<24} {len(rows[table]):>8,} rows")
    print(f"  {'total':<24} {sum(map(len, rows.values())):>8,} rows")


def main() -> None:
    """Load, drop, or print the plan."""
    parser = argparse.ArgumentParser(description="Load the synthetic HR tables in TPCDS.")
    parser.add_argument("--drop", action="store_true", help="drop the HR tables")
    parser.add_argument("--plan", action="store_true", help="only print the rows (no DB)")
    args = parser.parse_args()
    if args.plan:
        plan()
        return
    with connect() as connection:
        if args.drop:
            drop(connection)
        else:
            load(connection)


if __name__ == "__main__":
    main()
