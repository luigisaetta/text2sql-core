"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Shared pytest fixtures: a small sales schema with foreign keys.
"""

import pytest

from text2sql_core.models import Column, ForeignKey, TableInfo


def _t(name, cols, comment, pk=(), fks=()):
    """Build a TableInfo; columns ending in _ID are NUMBER, the others VARCHAR2."""
    return TableInfo(
        name=name,
        columns=[Column(c, "NUMBER" if c.endswith("_ID") else "VARCHAR2(100)") for c in cols],
        comment=comment,
        primary_key=tuple(pk),
        foreign_keys=list(fks),
    )


@pytest.fixture
def sales_schema():
    """CUSTOMERS <- ORDERS -> ORDER_ITEMS -> PRODUCTS, plus an unrelated table."""
    return [
        _t(
            "CUSTOMERS",
            ["CUSTOMER_ID", "NAME", "COUNTRY"],
            "Customers of the company",
            pk=["CUSTOMER_ID"],
        ),
        _t(
            "ORDERS",
            ["ORDER_ID", "CUSTOMER_ID", "ORDER_DATE"],
            "Sales orders header",
            pk=["ORDER_ID"],
            fks=[ForeignKey("ORDERS", ("CUSTOMER_ID",), "CUSTOMERS", ("CUSTOMER_ID",))],
        ),
        _t(
            "ORDER_ITEMS",
            ["ORDER_ID", "PRODUCT_ID", "QUANTITY", "AMOUNT"],
            "Order lines",
            fks=[
                ForeignKey("ORDER_ITEMS", ("ORDER_ID",), "ORDERS", ("ORDER_ID",)),
                ForeignKey("ORDER_ITEMS", ("PRODUCT_ID",), "PRODUCTS", ("PRODUCT_ID",)),
            ],
        ),
        _t(
            "PRODUCTS",
            ["PRODUCT_ID", "PRODUCT_NAME", "CATEGORY"],
            "Product catalog",
            pk=["PRODUCT_ID"],
        ),
        _t(
            "EMPLOYEES", ["EMPLOYEE_ID", "FIRST_NAME", "SALARY"], "HR employees", pk=["EMPLOYEE_ID"]
        ),
    ]
