"""
Author: L. Saetta
Date last modified: 2026-12-18
License: MIT
Description: Tests of SchemaReader: tables, views and synonyms of a "facade" schema (no DB).
"""

from text2sql_core.introspection import SchemaReader
from text2sql_core.models import ForeignKey


def _column(table, name, nullable="Y", comment=None):
    """Return an ALL_TAB_COLUMNS row of a NUMBER column."""
    return (table, name, "NUMBER", 22, 0, None, 10, 0, nullable, comment)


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
