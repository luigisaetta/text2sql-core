"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Read schema metadata from the Oracle data dictionary.

Everything is read with a few bulk queries (not one query per table) and the DDL is
rebuilt from the dictionary, so there is no fragile text parsing of DBMS_METADATA output.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict

import oracledb

from .config import safe_identifier
from .models import Column, ForeignKey, TableInfo

log = logging.getLogger(__name__)

_OBJECTS_SQL = """
SELECT table_name, 'N' FROM all_tables
 WHERE owner = :owner AND nested = 'NO' AND secondary = 'N'
   AND table_name NOT LIKE 'BIN$%' AND table_name NOT LIKE 'DR$%'
UNION ALL
SELECT view_name, 'Y' FROM all_views WHERE owner = :owner AND :include_views = 1
"""

_COLUMNS_SQL = """
SELECT c.table_name, c.column_name, c.data_type, c.data_length, c.char_length,
       c.char_used, c.data_precision, c.data_scale, c.nullable, cc.comments
  FROM all_tab_columns c
  LEFT JOIN all_col_comments cc
    ON cc.owner = c.owner AND cc.table_name = c.table_name AND cc.column_name = c.column_name
 WHERE c.owner = :owner
 ORDER BY c.table_name, c.column_id
"""

_TABLE_COMMENTS_SQL = """
SELECT table_name, comments FROM all_tab_comments
 WHERE owner = :owner AND comments IS NOT NULL
"""

_PRIMARY_KEYS_SQL = """
SELECT c.table_name, cc.column_name
  FROM all_constraints c
  JOIN all_cons_columns cc ON cc.owner = c.owner AND cc.constraint_name = c.constraint_name
 WHERE c.owner = :owner AND c.constraint_type = 'P'
 ORDER BY c.table_name, cc.position
"""

# one row per column of each FK, with the matching referenced column
_FOREIGN_KEYS_SQL = """
SELECT c.constraint_name, c.table_name, cc.column_name, r.table_name, rc.column_name
  FROM all_constraints c
  JOIN all_cons_columns cc ON cc.owner = c.owner AND cc.constraint_name = c.constraint_name
  JOIN all_constraints r ON r.owner = c.r_owner AND r.constraint_name = c.r_constraint_name
  JOIN all_cons_columns rc ON rc.owner = r.owner AND rc.constraint_name = r.constraint_name
                          AND rc.position = cc.position
 WHERE c.owner = :owner AND c.constraint_type = 'R' AND r.owner = c.owner
 ORDER BY c.constraint_name, cc.position
"""

# columns never read as sample values
_LOB_TYPES = {"CLOB", "NCLOB", "BLOB", "BFILE", "LONG", "LONG RAW", "XMLTYPE", "VECTOR"}


def format_type(
    data_type: str,
    data_length: int | None,
    char_length: int | None,
    char_used: str | None,
    precision: int | None,
    scale: int | None,
) -> str:
    """Format a column type the way it would appear in a CREATE TABLE.

    Args:
        data_type: DATA_TYPE from ALL_TAB_COLUMNS.
        data_length: DATA_LENGTH (bytes).
        char_length: CHAR_LENGTH (characters).
        char_used: CHAR_USED: "C" for character semantics, "B" for bytes.
        precision: DATA_PRECISION.
        scale: DATA_SCALE.

    Returns:
        The type, e.g. "VARCHAR2(100 CHAR)" or "NUMBER(10,2)".
    """
    if data_type in ("VARCHAR2", "NVARCHAR2", "CHAR", "NCHAR"):
        unit = " CHAR" if char_used == "C" else ""
        return f"{data_type}({char_length or data_length}{unit})"
    if data_type == "NUMBER":
        if precision is None:
            return "NUMBER"
        if scale:
            return f"NUMBER({precision},{scale})"
        return f"NUMBER({precision})"
    if data_type == "RAW":
        return f"RAW({data_length})"
    return data_type


class SchemaReader:
    """Read the tables (and optionally the views) of one schema owner."""

    def __init__(
        self,
        pool: oracledb.ConnectionPool,
        owner: str,
        include: str | None = None,
        exclude: str | None = None,
        include_views: bool = False,
    ):
        """Create the reader.

        Args:
            pool: Pool of the (read-only) data DB user.
            owner: Schema owner to read.
            include: Regex: only tables whose name matches are read.
            exclude: Regex: tables whose name matches are skipped.
            include_views: Read views too.
        """
        self.pool = pool
        self.owner = safe_identifier(owner)
        self.include = re.compile(include, re.IGNORECASE) if include else None
        self.exclude = re.compile(exclude, re.IGNORECASE) if exclude else None
        self.include_views = include_views

    def read_schema(self) -> list[TableInfo]:
        """Read all the selected tables with columns, comments, primary and foreign keys.

        Returns:
            The tables, sorted by name.
        """
        with self.pool.acquire() as conn, conn.cursor() as cur:
            objects = self._read_objects(cur)
            columns = self._read_columns(cur, objects)
            comments = self._read_table_comments(cur, objects)
            primary_keys = self._read_primary_keys(cur)
            foreign_keys = self._read_foreign_keys(cur, objects)

        tables = []
        for name in sorted(objects):
            tables.append(
                TableInfo(
                    name=name,
                    columns=columns.get(name, []),
                    comment=comments.get(name),
                    primary_key=tuple(primary_keys.get(name, [])),
                    foreign_keys=foreign_keys.get(name, []),
                    is_view=objects[name],
                )
            )
        log.info("Read %d tables from schema %s", len(tables), self.owner)
        return tables

    def existing_names(self) -> set[str]:
        """List every table and view of the schema, ignoring the include/exclude filters.

        The indexer removes from the index only the tables that are no longer here, so a
        filtered run (e.g. --include) does not drop the tables it did not read.

        Returns:
            The names of all the tables and views of the owner.
        """
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(_OBJECTS_SQL, owner=self.owner, include_views=1)
            return {name for name, _ in cur}

    def read_samples(self, table: TableInfo, n_rows: int = 3, max_chars: int = 40) -> list[tuple]:
        """Read a few rows of a table, used only to improve its summary.

        LOB columns are skipped and values are truncated.

        Args:
            table: The table to read.
            n_rows: Number of rows.
            max_chars: Maximum length of each value.

        Returns:
            A header tuple with the column names followed by the rows, or [] on error.
        """
        names = [c.name for c in table.columns if c.data_type.split("(")[0] not in _LOB_TYPES]
        if not names:
            return []
        column_list = ", ".join(_quote(name) for name in names)
        sql = (
            f"SELECT {column_list} FROM {_quote(self.owner)}.{_quote(table.name)} "
            "FETCH FIRST :n ROWS ONLY"
        )
        try:
            with self.pool.acquire() as conn, conn.cursor() as cur:
                cur.execute(sql, n=n_rows)
                rows = cur.fetchall()
        except oracledb.DatabaseError as e:
            log.warning("Cannot read samples from %s: %s", table.name, e)
            return []
        result = [tuple(names)]
        for row in rows:
            result.append(tuple(_truncate(value, max_chars) for value in row))
        return result

    # ---------------------------------------------------------------- helpers
    def _is_selected(self, name: str) -> bool:
        """Apply the include/exclude filters.

        Args:
            name: Table name.

        Returns:
            True if the table must be read.
        """
        if self.include and not self.include.search(name):
            return False
        if self.exclude and self.exclude.search(name):
            return False
        return True

    def _read_objects(self, cur: oracledb.Cursor) -> dict[str, bool]:
        """Read the names of the selected tables (and views).

        Args:
            cur: An open cursor.

        Returns:
            Table name -> True if it is a view.
        """
        cur.execute(_OBJECTS_SQL, owner=self.owner, include_views=int(self.include_views))
        return {name: flag == "Y" for name, flag in cur if self._is_selected(name)}

    def _read_columns(self, cur: oracledb.Cursor, objects: dict) -> dict[str, list[Column]]:
        """Read the columns (with comments) of the selected tables.

        Args:
            cur: An open cursor.
            objects: The selected tables.

        Returns:
            Table name -> columns in table order.
        """
        columns: dict[str, list[Column]] = defaultdict(list)
        cur.execute(_COLUMNS_SQL, owner=self.owner)
        for row in cur:
            table, column, dtype, dlen, clen, cused, precision, scale, nullable, comment = row
            if table not in objects:
                continue
            columns[table].append(
                Column(
                    name=column,
                    data_type=format_type(dtype, dlen, clen, cused, precision, scale),
                    nullable=nullable == "Y",
                    comment=comment,
                )
            )
        return columns

    def _read_table_comments(self, cur: oracledb.Cursor, objects: dict) -> dict[str, str]:
        """Read the table comments.

        Args:
            cur: An open cursor.
            objects: The selected tables.

        Returns:
            Table name -> comment.
        """
        cur.execute(_TABLE_COMMENTS_SQL, owner=self.owner)
        return {table: comment for table, comment in cur if table in objects}

    def _read_primary_keys(self, cur: oracledb.Cursor) -> dict[str, list[str]]:
        """Read the primary key columns.

        Args:
            cur: An open cursor.

        Returns:
            Table name -> primary key columns in key order.
        """
        primary_keys: dict[str, list[str]] = defaultdict(list)
        cur.execute(_PRIMARY_KEYS_SQL, owner=self.owner)
        for table, column in cur:
            primary_keys[table].append(column)
        return primary_keys

    def _read_foreign_keys(
        self, cur: oracledb.Cursor, objects: dict
    ) -> dict[str, list[ForeignKey]]:
        """Read the foreign keys between selected tables.

        Args:
            cur: An open cursor.
            objects: The selected tables.

        Returns:
            Table name -> its foreign keys.
        """
        # the query returns one row per FK column: group the rows by constraint name
        by_constraint: dict[str, dict] = {}
        cur.execute(_FOREIGN_KEYS_SQL, owner=self.owner)
        for constraint, table, column, ref_table, ref_column in cur:
            fk = by_constraint.setdefault(
                constraint,
                {"table": table, "ref_table": ref_table, "columns": [], "ref_columns": []},
            )
            fk["columns"].append(column)
            fk["ref_columns"].append(ref_column)

        foreign_keys: dict[str, list[ForeignKey]] = defaultdict(list)
        for fk in by_constraint.values():
            if fk["table"] in objects and fk["ref_table"] in objects:
                foreign_keys[fk["table"]].append(
                    ForeignKey(
                        from_table=fk["table"],
                        from_columns=tuple(fk["columns"]),
                        to_table=fk["ref_table"],
                        to_columns=tuple(fk["ref_columns"]),
                    )
                )
        return foreign_keys


def _quote(identifier: str) -> str:
    """Quote an identifier read from the dictionary (it may be mixed case or contain $ or #).

    Args:
        identifier: Table or column name.

    Returns:
        The identifier in double quotes, with inner quotes escaped.
    """
    return '"' + identifier.replace('"', '""') + '"'


def _truncate(value: object, max_chars: int) -> str | None:
    """Convert a sample value to a short string.

    Args:
        value: Any value fetched from the DB.
        max_chars: Maximum length.

    Returns:
        The value as a string, truncated with "...", or None.
    """
    if value is None:
        return None
    text = str(value)
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."
