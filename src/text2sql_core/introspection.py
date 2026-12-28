"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Read schema metadata from the Oracle data dictionary.

Everything is read with a few bulk queries (not one query per table) and the DDL is
rebuilt from the dictionary, so there is no fragile text parsing of DBMS_METADATA output.

Synonyms: a synonym of the owner that points to a table or view of another schema is
indexed under the synonym name, with the columns, comments and keys of its target. So a
"facade" schema made of synonyms (and views) gives one schema over several others.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass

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

# synonyms of the owner to a table or view that the reading user can see; synonyms over
# a database link and synonyms of synonyms are not followed
_SYNONYMS_SQL = """
SELECT s.synonym_name, s.table_owner, s.table_name, o.object_type
  FROM all_synonyms s
  JOIN all_objects o ON o.owner = s.table_owner AND o.object_name = s.table_name
 WHERE s.owner = :owner AND s.db_link IS NULL AND o.object_type IN ('TABLE', 'VIEW')
 ORDER BY s.synonym_name
"""

_COLUMNS_SQL = """
SELECT c.table_name, c.column_name, c.data_type, c.data_length, c.char_length,
       c.char_used, c.data_precision, c.data_scale, c.nullable, cc.comments, c.num_distinct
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

# one row per column of each FK, with the matching referenced column (the referenced
# table may be in another schema, e.g. when both tables are exposed by synonyms)
_FOREIGN_KEYS_SQL = """
SELECT c.constraint_name, c.table_name, cc.column_name, r.owner, r.table_name, rc.column_name
  FROM all_constraints c
  JOIN all_cons_columns cc ON cc.owner = c.owner AND cc.constraint_name = c.constraint_name
  JOIN all_constraints r ON r.owner = c.r_owner AND r.constraint_name = c.r_constraint_name
  JOIN all_cons_columns rc ON rc.owner = r.owner AND rc.constraint_name = r.constraint_name
                          AND rc.position = cc.position
 WHERE c.owner = :owner AND c.constraint_type = 'R'
 ORDER BY c.constraint_name, cc.position
"""

# columns never read as sample values
_LOB_TYPES = {"CLOB", "NCLOB", "BLOB", "BFILE", "LONG", "LONG RAW", "XMLTYPE", "VECTOR"}

# text columns whose distinct values can be listed ([index] column_values)
_TEXT_TYPES = {"VARCHAR2", "NVARCHAR2", "CHAR", "NCHAR"}
# a column with a longer value is not a code column: its values are not listed
MAX_VALUE_CHARS = 40
# maximum time of the query that reads the values of one column, in seconds
VALUES_TIMEOUT_S = 30
# a listed column repeats its values: rows per value, on average. A column whose values
# are almost all different (names, addresses of a small table) is not a code column
MIN_ROWS_PER_VALUE = 2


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


@dataclass(frozen=True)
class _Source:
    """Where the metadata of an indexed object is read from.

    For a table or view of the owner it is the object itself; for a synonym, its target.
    """

    owner: str
    name: str
    is_view: bool


class SchemaReader:
    """Read the tables, the synonyms and (optionally) the views of one schema owner."""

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
            include_views: Read the views of the owner too (synonyms to views are
                always read).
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
            primary_keys = self._read_primary_keys(cur, objects)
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
                    is_view=objects[name].is_view,
                )
            )
        synonyms = sum(1 for source in objects.values() if source.owner != self.owner)
        log.info("Read %d tables (%d synonyms) from schema %s", len(tables), synonyms, self.owner)
        return tables

    def existing_names(self) -> set[str]:
        """List every table, view and synonym of the schema, ignoring the filters.

        The indexer removes from the index only the tables that are no longer here, so a
        filtered run (e.g. --include) does not drop the tables it did not read.

        Returns:
            The names of all the tables, views and indexable synonyms of the owner.
        """
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(_OBJECTS_SQL, owner=self.owner, include_views=1)
            names = {name for name, _ in cur}
            return names | set(self._read_synonyms(cur))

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

    def read_column_values(
        self, table: TableInfo, max_values: int, exclude: re.Pattern | None = None
    ) -> dict[str, list[str]]:
        """Read the distinct values of the low-cardinality text columns of a table.

        Only text columns that are not part of a key are read, and only if the statistics
        do not already say they have more than max_values values. A column with more
        values, a value longer than MAX_VALUE_CHARS, values that do not repeat
        (MIN_ROWS_PER_VALUE) or a failed query is left out.

        Args:
            table: The table to read.
            max_values: Most values of a listed column.
            exclude: Regex on "TABLE.COLUMN": the matching columns are not read.

        Returns:
            Column name -> its values, sorted; only the columns that qualify.
        """
        values = {}
        for column in value_candidates(table, max_values, exclude):
            column_values = self._read_distinct(table, column, max_values)
            if column_values:
                values[column.name] = column_values
        return values

    def _read_distinct(self, table: TableInfo, column: Column, max_values: int) -> list[str] | None:
        """Read the distinct values of one column, if they are few, short and repeated.

        Args:
            table: The table.
            column: The column.
            max_values: Most values accepted.

        Returns:
            The values, sorted, or None if there are none, too many, too long ones or
            values that do not repeat, or the query fails.
        """
        name = _quote(column.name)
        sql = (
            f"SELECT {name}, COUNT(*) FROM {_quote(self.owner)}.{_quote(table.name)} "
            f"WHERE {name} IS NOT NULL GROUP BY {name} FETCH FIRST :n ROWS ONLY"
        )
        try:
            with self.pool.acquire() as conn:
                conn.call_timeout = VALUES_TIMEOUT_S * 1000
                with conn.cursor() as cur:
                    # one more than accepted, to know that there are too many
                    cur.execute(sql, n=max_values + 1)
                    rows = cur.fetchall()
        except oracledb.DatabaseError as e:
            log.warning("Cannot read the values of %s.%s: %s", table.name, column.name, e)
            return None
        if not rows or len(rows) > max_values:
            return None
        if sum(count for _, count in rows) < MIN_ROWS_PER_VALUE * len(rows):
            return None
        values = [str(value) for value, _ in rows]
        if column.data_type.startswith(("CHAR", "NCHAR")):
            # CHAR values are padded with blanks, which Oracle ignores in comparisons
            values = [value.rstrip() for value in values]
        if any(len(value) > MAX_VALUE_CHARS for value in values):
            return None
        return sorted(values)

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

    def _read_objects(self, cur: oracledb.Cursor) -> dict[str, _Source]:
        """Read the selected tables, views and synonyms.

        Args:
            cur: An open cursor.

        Returns:
            Name in the index -> where its metadata is read.
        """
        cur.execute(_OBJECTS_SQL, owner=self.owner, include_views=int(self.include_views))
        objects = {name: _Source(self.owner, name, flag == "Y") for name, flag in cur}
        objects.update(self._read_synonyms(cur))
        return {name: source for name, source in objects.items() if self._is_selected(name)}

    def _read_synonyms(self, cur: oracledb.Cursor) -> dict[str, _Source]:
        """Read the synonyms of the owner that can be indexed, without duplicates.

        A synonym to an object of the owner itself is skipped, because the object is
        indexed directly; so is a second synonym to an object already exposed by another
        synonym (the first in alphabetical order wins).

        Args:
            cur: An open cursor.

        Returns:
            Synonym name -> its target.
        """
        cur.execute(_SYNONYMS_SQL, owner=self.owner)
        synonyms: dict[str, _Source] = {}
        exposed: dict[tuple[str, str], str] = {}
        for name, target_owner, target_name, object_type in cur:
            target = (target_owner, target_name)
            if target_owner == self.owner:
                log.info("Synonym %s skipped: %s is in the same schema", name, target_name)
            elif target in exposed:
                log.info("Synonym %s skipped: same target as %s", name, exposed[target])
            else:
                exposed[target] = name
                synonyms[name] = _Source(target_owner, target_name, object_type == "VIEW")
        return synonyms

    def _read_columns(
        self, cur: oracledb.Cursor, objects: dict[str, _Source]
    ) -> dict[str, list[Column]]:
        """Read the columns (with comments) of the selected objects.

        Args:
            cur: An open cursor.
            objects: The selected objects.

        Returns:
            Name in the index -> columns in table order.
        """
        names = _names_by_source(objects)
        columns: dict[str, list[Column]] = defaultdict(list)
        for owner in _source_owners(objects):
            cur.execute(_COLUMNS_SQL, owner=owner)
            for row in cur:
                name = names.get((owner, row[0]))
                if name is not None:
                    columns[name].append(_column(*row[1:]))
        return columns

    def _read_table_comments(
        self, cur: oracledb.Cursor, objects: dict[str, _Source]
    ) -> dict[str, str]:
        """Read the table comments.

        Args:
            cur: An open cursor.
            objects: The selected objects.

        Returns:
            Name in the index -> comment.
        """
        names = _names_by_source(objects)
        comments: dict[str, str] = {}
        for owner in _source_owners(objects):
            cur.execute(_TABLE_COMMENTS_SQL, owner=owner)
            for table, comment in cur:
                name = names.get((owner, table))
                if name is not None:
                    comments[name] = comment
        return comments

    def _read_primary_keys(
        self, cur: oracledb.Cursor, objects: dict[str, _Source]
    ) -> dict[str, list[str]]:
        """Read the primary key columns (declared view constraints included).

        Args:
            cur: An open cursor.
            objects: The selected objects.

        Returns:
            Name in the index -> primary key columns in key order.
        """
        names = _names_by_source(objects)
        primary_keys: dict[str, list[str]] = defaultdict(list)
        for owner in _source_owners(objects):
            cur.execute(_PRIMARY_KEYS_SQL, owner=owner)
            for table, column in cur:
                name = names.get((owner, table))
                if name is not None:
                    primary_keys[name].append(column)
        return primary_keys

    def _read_foreign_keys(
        self, cur: oracledb.Cursor, objects: dict[str, _Source]
    ) -> dict[str, list[ForeignKey]]:
        """Read the foreign keys between selected objects.

        A foreign key between two targets becomes a foreign key between the names in the
        index (e.g. between two synonyms); one to an object that is not selected is dropped.

        Args:
            cur: An open cursor.
            objects: The selected objects.

        Returns:
            Name in the index -> its foreign keys.
        """
        names = _names_by_source(objects)
        # the query returns one row per FK column: group the rows by constraint
        by_constraint: dict[tuple[str, str], dict] = {}
        for owner in _source_owners(objects):
            cur.execute(_FOREIGN_KEYS_SQL, owner=owner)
            for constraint, table, column, ref_owner, ref_table, ref_column in cur:
                fk = by_constraint.setdefault(
                    (owner, constraint),
                    {
                        "table": names.get((owner, table)),
                        "ref_table": names.get((ref_owner, ref_table)),
                        "columns": [],
                        "ref_columns": [],
                    },
                )
                fk["columns"].append(column)
                fk["ref_columns"].append(ref_column)

        foreign_keys: dict[str, list[ForeignKey]] = defaultdict(list)
        for fk in by_constraint.values():
            if fk["table"] is not None and fk["ref_table"] is not None:
                foreign_keys[fk["table"]].append(
                    ForeignKey(
                        from_table=fk["table"],
                        from_columns=tuple(fk["columns"]),
                        to_table=fk["ref_table"],
                        to_columns=tuple(fk["ref_columns"]),
                    )
                )
        return foreign_keys


def _names_by_source(objects: dict[str, _Source]) -> dict[tuple[str, str], str]:
    """Map each source object back to its name in the index.

    Args:
        objects: Name in the index -> source.

    Returns:
        (source owner, source name) -> name in the index.
    """
    return {(source.owner, source.name): name for name, source in objects.items()}


def _source_owners(objects: dict[str, _Source]) -> list[str]:
    """List the schemas the metadata must be read from.

    Args:
        objects: Name in the index -> source.

    Returns:
        The owners of the sources, sorted.
    """
    return sorted({source.owner for source in objects.values()})


def _column(
    name: str,
    data_type: str,
    data_length: int | None,
    char_length: int | None,
    char_used: str | None,
    precision: int | None,
    scale: int | None,
    nullable: str,
    comment: str | None,
    num_distinct: int | None,
) -> Column:
    """Build a column from a row of ALL_TAB_COLUMNS.

    Args:
        name: Column name.
        data_type: DATA_TYPE.
        data_length: DATA_LENGTH.
        char_length: CHAR_LENGTH.
        char_used: CHAR_USED.
        precision: DATA_PRECISION.
        scale: DATA_SCALE.
        nullable: "Y" or "N".
        comment: Column comment.
        num_distinct: NUM_DISTINCT of the statistics, None without statistics.

    Returns:
        The column.
    """
    return Column(
        name=name,
        data_type=format_type(data_type, data_length, char_length, char_used, precision, scale),
        nullable=nullable == "Y",
        comment=comment,
        num_distinct=num_distinct,
    )


def value_candidates(
    table: TableInfo, max_values: int, exclude: re.Pattern | None = None
) -> list[Column]:
    """Choose the columns of a table whose distinct values may be listed.

    Text columns only, not in the primary key nor in a foreign key (their values are
    keys, not codes with a meaning), not excluded, and with at most max_values values
    according to the statistics (a column without statistics is a candidate: the query
    that reads its values checks the number).

    Args:
        table: The table.
        max_values: Most values of a listed column.
        exclude: Regex on "TABLE.COLUMN": the matching columns are skipped.

    Returns:
        The candidate columns, in table order.
    """
    key_columns = set(table.primary_key)
    for foreign_key in table.foreign_keys:
        key_columns.update(foreign_key.from_columns)
    candidates = []
    for column in table.columns:
        if column.data_type.split("(")[0] not in _TEXT_TYPES or column.name in key_columns:
            continue
        if exclude and exclude.search(f"{table.name}.{column.name}"):
            continue
        if column.num_distinct is not None and column.num_distinct > max_values:
            continue
        candidates.append(column)
    return candidates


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
