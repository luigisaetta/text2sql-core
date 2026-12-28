"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Tests of SchemaReader: tables, views and synonyms of a "facade" schema (no DB).
"""

import re

import oracledb

from text2sql_core.introspection import SchemaReader, value_candidates
from text2sql_core.models import Column, ForeignKey, TableInfo


def _column(table, name, nullable="Y", comment=None):
    """Return an ALL_TAB_COLUMNS row of a NUMBER column."""
    return (table, name, "NUMBER", 22, 0, None, 10, 0, nullable, comment, None)


# dictionary rows by (query, owner): FACADE has one table and some synonyms to SH and TPCDS
DICTIONARY = {
    ("objects", "FACADE"): [("NOTES", "N"), ("V_LOCAL", "Y")],
    ("synonyms", "FACADE"): [
        ("CUSTOMERS", "SH", "CUSTOMERS", "TABLE"),
        ("CUSTOMERS_COPY", "SH", "CUSTOMERS", "TABLE"),
        ("MY_NOTES", "FACADE", "NOTES", "TABLE"),
        ("PROFITS", "SH", "PROFITS", "VIEW"),
        ("SALES", "SH", "SALES", "TABLE"),
        ("STORE", "TPCDS", "STORE", "TABLE"),
    ],
    ("columns", "FACADE"): [_column("NOTES", "NOTE_ID"), _column("V_LOCAL", "X")],
    ("columns", "SH"): [
        _column("COUNTRIES", "COUNTRY_ID"),
        _column("CUSTOMERS", "CUST_ID", "N", "customer id"),
        _column("CUSTOMERS", "COUNTRY_ID"),
        _column("PROFITS", "PROFIT"),
        _column("SALES", "CUST_ID"),
        _column("SALES", "STORE_ID"),
    ],
    ("columns", "TPCDS"): [_column("STORE", "S_STORE_SK")],
    ("comments", "SH"): [("CUSTOMERS", "the customers"), ("COUNTRIES", "not exposed")],
    ("primary_keys", "SH"): [("CUSTOMERS", "CUST_ID"), ("COUNTRIES", "COUNTRY_ID")],
    ("primary_keys", "TPCDS"): [("STORE", "S_STORE_SK")],
    ("foreign_keys", "SH"): [
        ("SALES_CUST_FK", "SALES", "CUST_ID", "SH", "CUSTOMERS", "CUST_ID"),
        ("SALES_STORE_FK", "SALES", "STORE_ID", "TPCDS", "STORE", "S_STORE_SK"),
        ("CUST_COUNTRY_FK", "CUSTOMERS", "COUNTRY_ID", "SH", "COUNTRIES", "COUNTRY_ID"),
    ],
}

# a fragment that identifies each dictionary query of introspection.py
QUERY_MARKERS = {
    "all_synonyms": "synonyms",
    "all_views": "objects",
    "all_tab_columns": "columns",
    "all_tab_comments": "comments",
    "constraint_type = 'P'": "primary_keys",
    "constraint_type = 'R'": "foreign_keys",
}


class FakeCursor:
    """Cursor that answers the dictionary queries from DICTIONARY."""

    def __init__(self, executed):
        """Record every query in the shared list."""
        self.executed = executed
        self.rows = []

    def execute(self, sql, **binds):
        """Pick the rows of the query for the bound owner."""
        query = next(name for marker, name in QUERY_MARKERS.items() if marker in sql)
        self.executed.append((query, binds))
        rows = DICTIONARY.get((query, binds["owner"]), [])
        if query == "objects" and not binds["include_views"]:
            rows = [row for row in rows if row[1] == "N"]
        self.rows = list(rows)

    def __iter__(self):
        """Iterate over the rows of the last query."""
        return iter(self.rows)

    def __enter__(self):
        """Use the object in a with block."""
        return self

    def __exit__(self, *exc):
        """Do nothing on exit."""
        return False


class FakeConnection:
    """Connection that opens fake cursors."""

    def __init__(self, executed):
        """Share the list of executed queries with the cursors."""
        self.executed = executed

    def cursor(self):
        """Open a cursor."""
        return FakeCursor(self.executed)

    def __enter__(self):
        """Use the object in a with block."""
        return self

    def __exit__(self, *exc):
        """Do nothing on exit."""
        return False


class FakePool:
    """Pool that records the queries of its connections."""

    def __init__(self):
        """Start with no queries."""
        self.executed = []

    def acquire(self):
        """Return a connection."""
        return FakeConnection(self.executed)


def _read(**options):
    """Read the FACADE schema and return the tables by name, with the pool."""
    pool = FakePool()
    tables = SchemaReader(pool, "FACADE", **options).read_schema()
    return {table.name: table for table in tables}, pool


def test_synonyms_are_indexed_under_their_name():
    """A synonym gets the columns, comments and primary key of its target."""
    tables, _ = _read()

    assert sorted(tables) == ["CUSTOMERS", "NOTES", "PROFITS", "SALES", "STORE"]
    customers = tables["CUSTOMERS"]
    assert [c.name for c in customers.columns] == ["CUST_ID", "COUNTRY_ID"]
    assert customers.columns[0].comment == "customer id"
    assert customers.columns[0].nullable is False
    assert customers.comment == "the customers"
    assert customers.primary_key == ("CUST_ID",)
    assert tables["STORE"].primary_key == ("S_STORE_SK",)


def test_duplicate_synonyms_are_skipped():
    """A second synonym to the same target and a synonym to the owner's own table are skipped."""
    tables, _ = _read()

    assert "CUSTOMERS_COPY" not in tables
    assert "MY_NOTES" not in tables
    assert "NOTES" in tables


def test_synonym_to_a_view_is_a_view():
    """A synonym to a view is read as a view, even without include_views."""
    tables, _ = _read()

    assert tables["PROFITS"].is_view is True
    assert tables["CUSTOMERS"].is_view is False


def test_foreign_keys_are_mapped_between_synonyms():
    """FKs between targets become FKs between synonyms, also across schemas."""
    tables, _ = _read()

    assert tables["SALES"].foreign_keys == [
        ForeignKey("SALES", ("CUST_ID",), "CUSTOMERS", ("CUST_ID",)),
        ForeignKey("SALES", ("STORE_ID",), "STORE", ("S_STORE_SK",)),
    ]
    # COUNTRIES is not exposed by the facade: its FK is dropped
    assert tables["CUSTOMERS"].foreign_keys == []


def test_metadata_is_read_once_per_source_schema():
    """Columns, comments and keys are read with one bulk query per schema, not per table."""
    _, pool = _read()

    column_owners = [binds["owner"] for query, binds in pool.executed if query == "columns"]
    assert column_owners == ["FACADE", "SH", "TPCDS"]


def test_views_of_the_owner_need_include_views():
    """The views of the owner are read only with include_views."""
    without, _ = _read()
    with_views, _ = _read(include_views=True)

    assert "V_LOCAL" not in without
    assert with_views["V_LOCAL"].is_view is True


def test_filters_apply_to_synonym_names():
    """include and exclude match the name in the index, i.e. the synonym name."""
    tables, _ = _read(include="^S", exclude="ORE$")

    assert sorted(tables) == ["SALES"]
    # FKs to objects not read in this run are dropped, as for tables
    assert tables["SALES"].foreign_keys == []


def test_existing_names_include_synonyms():
    """Synonyms count as existing, so the indexer does not prune them."""
    names = SchemaReader(FakePool(), "FACADE", include="^NOTES$").existing_names()

    assert names == {"NOTES", "V_LOCAL", "CUSTOMERS", "PROFITS", "SALES", "STORE"}


def test_num_distinct_is_read_from_the_dictionary():
    """NUM_DISTINCT of ALL_TAB_COLUMNS reaches the column."""
    DICTIONARY[("columns", "FACADE")].append(
        ("NOTES", "KIND", "VARCHAR2", 10, 10, "B", None, None, "Y", None, 3)
    )
    try:
        tables, _ = _read()
    finally:
        DICTIONARY[("columns", "FACADE")].pop()
    assert tables["NOTES"].columns[-1] == Column("KIND", "VARCHAR2(10)", num_distinct=3)


def _values_table():
    """A table with a key, a foreign key, a number and three text columns."""
    return TableInfo(
        "ABSENCES",
        [
            Column("ABSENCE_ID", "VARCHAR2(10)"),
            Column("TYPE_CODE", "VARCHAR2(10)"),
            Column("DAYS", "NUMBER"),
            Column("STATUS", "VARCHAR2(20)", num_distinct=3),
            Column("NOTE", "VARCHAR2(400)", num_distinct=5000),
            Column("FLAG", "CHAR(1)"),
        ],
        primary_key=("ABSENCE_ID",),
        foreign_keys=[ForeignKey("ABSENCES", ("TYPE_CODE",), "ABSENCE_TYPES", ("CODE",))],
    )


def test_value_candidates_are_text_columns_with_few_values():
    """Keys, numbers, excluded columns and columns with many values are skipped."""
    table = _values_table()
    assert [c.name for c in value_candidates(table, 20)] == ["STATUS", "FLAG"]
    exclude = re.compile(r"\.FLAG$", re.IGNORECASE)
    assert [c.name for c in value_candidates(table, 20, exclude)] == ["STATUS"]
    assert [c.name for c in value_candidates(table, 2)] == ["FLAG"]


class ValuesCursor:
    """Cursor answering the DISTINCT queries with fixed values per column."""

    def __init__(self, pool):
        """Answer from the values of the pool."""
        self.pool = pool
        self.rows = []

    def execute(self, sql, **binds):
        """Return (value, rows) of the column named in the query, up to the bound n."""
        self.pool.executed.append((sql, binds))
        column = sql.split('"')[1]
        answer = self.pool.values[column]
        if isinstance(answer, Exception):
            raise answer
        self.rows = [(value, self.pool.rows_per_value) for value in answer][: binds["n"]]

    def fetchall(self):
        """Return the rows of the last query."""
        return self.rows

    def __enter__(self):
        """Use the object in a with block."""
        return self

    def __exit__(self, *exc):
        """Do nothing on exit."""
        return False


class ValuesConnection:
    """Connection that records its call timeout."""

    def __init__(self, pool):
        """Share the pool state."""
        self.pool = pool
        self.call_timeout = 0

    def cursor(self):
        """Open a cursor."""
        self.pool.timeouts.append(self.call_timeout)
        return ValuesCursor(self.pool)

    def __enter__(self):
        """Use the object in a with block."""
        return self

    def __exit__(self, *exc):
        """Do nothing on exit."""
        return False


class ValuesPool:
    """Pool whose queries return the given values per column."""

    def __init__(self, values, rows_per_value=5):
        """Keep the values (a list, or an exception to raise) of each column."""
        self.values = values
        self.rows_per_value = rows_per_value
        self.executed = []
        self.timeouts = []

    def acquire(self):
        """Return a connection."""
        return ValuesConnection(self)


def test_column_values_are_read_with_a_limit_and_a_timeout():
    """Few short values are kept; too many, too long or failed columns are dropped."""
    pool = ValuesPool(
        {
            "STATUS": ["Rejected", "Approved", "Pending"],
            "FLAG": ["Y", "N"],
        }
    )
    reader = SchemaReader(pool, "HR")
    values = reader.read_column_values(_values_table(), 3)
    assert values == {"STATUS": ["Approved", "Pending", "Rejected"], "FLAG": ["N", "Y"]}
    sql, binds = pool.executed[0]
    assert sql.startswith('SELECT "STATUS", COUNT(*) FROM "HR"."ABSENCES"')
    assert 'GROUP BY "STATUS"' in sql
    assert binds == {"n": 4}
    assert pool.timeouts == [30000, 30000]

    pool.values = {"STATUS": ["A", "B", "C", "D"], "FLAG": ["x" * 41]}
    assert reader.read_column_values(_values_table(), 3) == {}

    pool.values = {"STATUS": oracledb.DatabaseError("ORA-01013"), "FLAG": []}
    assert reader.read_column_values(_values_table(), 3) == {}


def test_values_that_do_not_repeat_are_not_listed():
    """A column with about one row per value (names of a small table) is left out."""
    pool = ValuesPool({"STATUS": ["Approved", "Rejected"], "FLAG": []}, rows_per_value=1)
    reader = SchemaReader(pool, "HR")
    assert reader.read_column_values(_values_table(), 20) == {}
    pool.rows_per_value = 2
    assert reader.read_column_values(_values_table(), 20) == {"STATUS": ["Approved", "Rejected"]}


def test_char_values_lose_their_padding():
    """CHAR values are padded with blanks: the listed values are trimmed."""
    pool = ValuesPool({"STATUS": [], "FLAG": ["Y  ", "N  "]})
    values = SchemaReader(pool, "HR").read_column_values(_values_table(), 20)
    assert values == {"FLAG": ["N", "Y"]}
