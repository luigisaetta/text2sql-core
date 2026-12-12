"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Connections and pools for python-oracledb (thin mode, no Instant Client needed).
"""

from __future__ import annotations

import oracledb

from .config import DBSettings

# return CLOBs as str: index documents are small enough
oracledb.defaults.fetch_lobs = False


def connection_params(settings: DBSettings) -> dict:
    """Build the connection arguments, with the wallet if one is configured (mTLS).

    Args:
        settings: User, password, DSN and optional wallet.

    Returns:
        Keyword arguments for oracledb.connect / oracledb.create_pool.
    """
    params: dict = {"user": settings.user, "password": settings.password, "dsn": settings.dsn}
    if settings.wallet_dir:
        params["config_dir"] = settings.wallet_dir
        params["wallet_location"] = settings.wallet_dir
        params["wallet_password"] = settings.wallet_password
    return params


def connect(settings: DBSettings) -> oracledb.Connection:
    """Open a single connection (used by the preflight checks).

    Args:
        settings: User, password, DSN and optional wallet.

    Returns:
        The connection.
    """
    return oracledb.connect(**connection_params(settings))


def create_pool(
    settings: DBSettings, min_size: int = 1, max_size: int = 4
) -> oracledb.ConnectionPool:
    """Create a connection pool.

    Args:
        settings: User, password, DSN and optional wallet.
        min_size: Minimum number of connections.
        max_size: Maximum number of connections.

    Returns:
        The pool.
    """
    params = connection_params(settings)
    return oracledb.create_pool(**params, min=min_size, max=max_size, increment=1)
