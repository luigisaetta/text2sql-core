"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Tests of the synthetic HR tables: the rows match the DDL and the data is consistent.

The rows are generated once for the module (a few seconds), without a database.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

import pytest
from tpcds_hr import reference as ref
from tpcds_hr.generate import generate
from tpcds_hr.load_hr import FOREIGN_KEYS_FILE, TABLES_FILE, statements, table_columns
from tpcds_hr.simulation import JULIAN_OFFSET, date_key

COLUMN = re.compile(r"^\s*(\w+)\s+(\w+)(?:\((\d+)(?:,\d+)?\))?(.*)$")
# The TPC-DS tables that the HR tables reference: the keys that exist there.
TPCDS_KEYS = {
    "SHOPS": set(ref.SHOPS),
    "DEPOTS": set(ref.DEPOTS),
    "CONTACT_CENTERS": set(ref.CONTACT_CENTERS),
    "CALENDAR": set(range(date_key(dt.date(1900, 1, 2)), date_key(dt.date(2100, 1, 1)) + 1)),
}


@pytest.fixture(scope="module")
def rows():
    """The generated rows, once for the module."""
    return generate()


def column_specs() -> dict[str, dict[str, tuple[str, int | None, bool]]]:
    """Read type, length and nullability of every column from hr_tables.sql.

    Returns:
        Table -> column -> (type, length or None, not null).
    """
    specs: dict[str, dict] = {}
    for ddl in statements(TABLES_FILE):
        table = re.match(r"create table\s+(\w+)", ddl, re.I).group(1).upper()
        specs[table] = {}
        for line in ddl[ddl.index("(") + 1 : ddl.rindex(")")].splitlines():
            match = COLUMN.match(line)
            if match and match.group(1).lower() != "primary":
                name, kind, length, rest = match.groups()
                size = int(length) if length else None
                specs[table][name.upper()] = (kind.lower(), size, "not null" in rest)
    return specs


def foreign_keys() -> list[tuple[str, str, str, str]]:
    """Read the foreign keys from hr_foreign_keys.sql.

    Returns:
        (table, column, referenced table, referenced column) tuples.
    """
    pattern = re.compile(
        r"alter table (\w+) .* foreign key \((\w+)\) references (\w+) \((\w+)\)", re.I
    )
    return [pattern.search(ddl).groups() for ddl in statements(FOREIGN_KEYS_FILE)]


def test_the_rows_have_the_columns_of_the_ddl(rows):
    """Every table of the DDL has rows, with exactly its columns."""
    columns = table_columns()
    assert sorted(rows) == sorted(columns)
    for table, names in columns.items():
        assert rows[table], table
        for row in rows[table]:
            assert list(row) == names, table


def test_the_values_fit_the_columns(rows):
    """No null in a NOT NULL column, no text longer than its column."""
    for table, columns in column_specs().items():
        for row in rows[table]:
            for name, (kind, size, not_null) in columns.items():
                value = row[name]
                assert value is not None or not not_null, (table, name)
                if kind in ("varchar2", "char") and value is not None:
                    assert len(value) <= size, (table, name, value)


def test_every_foreign_key_points_to_a_row(rows):
    """The foreign keys can be validated: each value exists in the referenced table."""
    for table, column, target, target_column in foreign_keys():
        if target in TPCDS_KEYS:
            keys = TPCDS_KEYS[target]
        else:
            keys = {row[target_column] for row in rows[target]}
        missing = {row[column] for row in rows[table]} - keys - {None}
        assert not missing, (table, column, sorted(missing)[:5])


def test_the_primary_keys_are_unique(rows):
    """The first column of each table is its primary key."""
    for table, names in table_columns().items():
        keys = [row[names[0]] for row in rows[table]]
        assert len(keys) == len(set(keys)), table


def test_the_assignments_follow_the_employment(rows):
    """One assignment at a time, from the hire to the termination."""
    staff = {row["STAFF_KEY"]: row for row in rows["STAFF_MEMBERS"]}
    by_staff = defaultdict(list)
    for row in rows["STAFF_ASSIGNMENTS"]:
        by_staff[row["STAFF_KEY"]].append(row)
    assert set(by_staff) == set(staff)
    for key, assignments in by_staff.items():
        assignments.sort(key=lambda row: row["VALID_FROM"])
        assert assignments[0]["VALID_FROM"] == staff[key]["HIRE_DATE"]
        assert assignments[-1]["VALID_TO"] == staff[key]["TERMINATION_DATE"]
        for before, after in zip(assignments, assignments[1:], strict=False):
            assert before["VALID_TO"] < after["VALID_FROM"]
        for row in assignments:
            sites = [row["SHOP_KEY"], row["DEPOT_KEY"], row["CONTACT_CENTER_KEY"]]
            assert sum(site is not None for site in sites) <= 1
        assert staff[key]["LINE_MANAGER_KEY"] != key


def test_the_payroll_is_paid_while_employed(rows):
    """A payroll row only for a month worked, with net = gross - tax - benefits."""
    staff = {row["STAFF_KEY"]: row for row in rows["STAFF_MEMBERS"]}
    for row in rows["MONTHLY_PAYROLL"]:
        person = staff[row["STAFF_KEY"]]
        month_end = dt.date.fromordinal(row["PAY_DATE_KEY"] - JULIAN_OFFSET)
        assert person["HIRE_DATE"] <= month_end
        end = person["TERMINATION_DATE"]
        assert end is None or end >= month_end.replace(day=1)
        parts = row["BASE_PAY"] + row["OVERTIME_PAY"] + row["BONUS_PAY"]
        assert row["GROSS_PAY"] == pytest.approx(parts, abs=0.02)
        net = row["GROSS_PAY"] - row["TAX_WITHHELD"] - row["BENEFITS_DEDUCTION"]
        assert row["NET_PAY"] == pytest.approx(net, abs=0.02)


def test_the_absences_do_not_overlap(rows):
    """The absences of a person never overlap and end within the period."""
    by_staff = defaultdict(list)
    for row in rows["ABSENCES"]:
        assert row["START_DATE"] <= row["END_DATE"] <= ref.END
        by_staff[row["STAFF_KEY"]].append((row["START_DATE"], row["END_DATE"]))
    for spans in by_staff.values():
        spans.sort()
        for (_start, end), (start, _end) in zip(spans, spans[1:], strict=False):
            assert end < start


def test_the_structure_of_the_data(rows):
    """The org units, the restructuring and the yearly reviews are there."""
    units = {row["UNIT_NAME"]: row for row in rows["ORG_UNITS"]}
    assert units[ref.CLOSED_UNIT]["CLOSED_DATE"] == ref.CLOSURE_DATE
    assert len([u for u in units.values() if u["PARENT_UNIT_KEY"] is None]) == 1
    reasons = {row["ASSIGNMENT_REASON"] for row in rows["STAFF_ASSIGNMENTS"]}
    assert reasons == {"Hire", "Promotion", "Restructuring"}
    years = {row["REVIEW_YEAR"] for row in rows["PERFORMANCE_REVIEWS"]}
    assert years == set(range(ref.START.year, ref.END.year + 1))
    statuses = {row["STATUS"] for row in rows["OPEN_POSITIONS"]}
    assert statuses == {"Filled", "Cancelled", "Open"}


def test_the_same_seed_gives_the_same_rows(rows):
    """The data can be dropped and loaded again identical."""
    assert generate() == rows
