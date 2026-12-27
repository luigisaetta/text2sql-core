"""
Author: L. Saetta
Date last modified: 2026-12-27
License: MIT
Description: Connect as the owner of the TPC-DS schema, with the data DB settings of .env.

The owner (TPCDS) uses the password of T2S_DATA_DB_PASSWORD and the DSN and the wallet of
the data DB: the renames need ALTER on the tables, which the read-only data user lacks.
"""

from __future__ import annotations

import os
from pathlib import Path

import oracledb
from dotenv import load_dotenv

from text2sql_core.config import DBSettings
from text2sql_core.db import connection_params

OWNER = "TPCDS"


def connect() -> oracledb.Connection:
    """Open a connection as the TPCDS owner, with the data DB settings of .env.

    Returns:
        The connection.

    Raises:
        KeyError: If T2S_DATA_DB_PASSWORD or T2S_DATA_DB_DSN is not set.
    """
    load_dotenv(Path.cwd() / ".env")
    settings = DBSettings(
        user=OWNER,
        password=os.environ["T2S_DATA_DB_PASSWORD"],
        dsn=os.environ["T2S_DATA_DB_DSN"],
        wallet_dir=os.environ.get("T2S_DATA_DB_WALLET_DIR") or None,
        wallet_password=os.environ.get("T2S_DATA_DB_WALLET_PASSWORD") or None,
    )
    return oracledb.connect(**connection_params(settings))
