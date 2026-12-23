"""
Author: L. Saetta
Date last modified: 2026-12-23
License: MIT
Description: Schema index stored in Oracle Database (VECTOR column + optional Oracle Text).

The index lives in a schema separate from the data (the "store" user). Tables are
small (one row per table of the data schema), so exact vector search is fine; add an
HNSW/IVF vector index only for very large schemas.
"""

from __future__ import annotations

import array
import json
import logging
import re
from typing import Protocol

import oracledb

from .config import safe_identifier
from .models import Example, ForeignKey, IndexedTable, TableInfo

log = logging.getLogger(__name__)

ORA_NAME_ALREADY_USED = 955


class SchemaStore(Protocol):
    """Storage interface: OracleSchemaStore below, an in-memory version in the tests."""

    def get_fingerprints(self, owner: str) -> dict[str, str]:
        """Return table name -> fingerprint for the indexed tables of a schema."""
        ...

    def upsert(self, owner: str, table: TableInfo, summary: str, embedding: list[float]) -> None:
        """Insert or replace one table in the index."""
        ...

    def delete(self, owner: str, names: list[str]) -> None:
        """Remove tables from the index."""
        ...

    def vector_search(self, owner: str, embedding: list[float], k: int) -> list[tuple[str, float]]:
        """Return the k tables closest to the embedding, as (name, score), best first."""
        ...

    def text_search(self, owner: str, question: str, k: int) -> list[tuple[str, float]]:
        """Return up to k tables matching the question keywords, as (name, score)."""
        ...

    def similarities(
        self, owner: str, embedding: list[float], names: list[str]
    ) -> dict[str, float]:
        """Return name -> similarity to the embedding for the given indexed tables."""
        ...

    def get_tables(self, owner: str, names: list[str]) -> dict[str, IndexedTable]:
        """Return the indexed tables with the given names."""
        ...

    def get_foreign_keys(self, owner: str) -> list[ForeignKey]:
        """Return all the relations stored in the index."""
        ...

    def add_example(self, owner: str, question: str, sql: str, embedding: list[float]) -> None:
        """Store a few-shot example."""
        ...

    def search_examples(self, owner: str, embedding: list[float], k: int) -> list[Example]:
        """Return the k examples whose question is closest to the embedding."""
        ...


def to_vector(embedding: list[float]) -> array.array:
    """Convert an embedding to the type python-oracledb binds to a VECTOR column.

    Args:
        embedding: The embedding.

    Returns:
        A float32 array.
    """
    return array.array("f", embedding)


def text_query(question: str) -> str | None:
    """Build a safe Oracle Text query from a question.

    Each word is escaped with {} and the words are combined with ACCUM
    (tables matching more words score higher).

    Args:
        question: The user question.

    Returns:
        The CONTAINS query, or None if the question has no usable words.
    """
    words = re.findall(r"[A-Za-z0-9_]{3,}", question)
    unique_words = list(dict.fromkeys(w.upper() for w in words))[:30]
    if not unique_words:
        return None
    return " ACCUM ".join("{" + w + "}" for w in unique_words)


def store_table_names(prefix: str) -> tuple[str, str]:
    """Return the names of the index table and of the examples table.

    Args:
        prefix: Prefix of the index table names, e.g. "T2S_".

    Returns:
        (index table, examples table).

    Raises:
        ValueError: If the prefix is not a simple Oracle identifier.
    """
    prefix = safe_identifier(prefix)
    return f"{prefix}SCHEMA_INDEX", f"{prefix}EXAMPLES"


class OracleSchemaStore:
    """Schema index and few-shot examples in Oracle Database (23ai or later)."""

    def __init__(
        self, pool: oracledb.ConnectionPool, prefix: str = "T2S_", text_search: bool = False
    ):
        """Create the store.

        Args:
            pool: Pool of the store DB user.
            prefix: Prefix of the index table names.
            text_search: Create and use the optional Oracle Text index.
        """
        self.pool = pool
        self.index_table, self.examples_table = store_table_names(prefix)
        self.text_search_enabled = text_search

    # ---------------------------------------------------------------- setup
    def init_store(self) -> None:
        """Create the index tables, and the Oracle Text index if enabled (idempotent)."""
        create_index_table = f"""
            CREATE TABLE {self.index_table} (
              schema_owner VARCHAR2(128) NOT NULL,
              table_name   VARCHAR2(128) NOT NULL,
              ddl          CLOB NOT NULL,
              summary      CLOB,
              search_text  CLOB,
              fk_json      CLOB CONSTRAINT {self.index_table}_FKJ CHECK (fk_json IS JSON),
              fingerprint  VARCHAR2(64) NOT NULL,
              embedding    VECTOR NOT NULL,
              updated_at   TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL,
              CONSTRAINT {self.index_table}_PK PRIMARY KEY (schema_owner, table_name))"""
        create_examples_table = f"""
            CREATE TABLE {self.examples_table} (
              id           NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
              schema_owner VARCHAR2(128) NOT NULL,
              question     VARCHAR2(4000) NOT NULL,
              sql_text     CLOB NOT NULL,
              embedding    VECTOR NOT NULL,
              created_at   TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL)"""
        create_text_index = (
            f"CREATE INDEX {self.index_table}_TXT ON {self.index_table}(search_text) "
            "INDEXTYPE IS CTXSYS.CONTEXT PARAMETERS ('SYNC (ON COMMIT)')"
        )

        with self.pool.acquire() as conn, conn.cursor() as cur:
            _create_if_missing(cur, create_index_table)
            _create_if_missing(cur, create_examples_table)
            if not self.text_search_enabled:
                return
            try:
                _create_if_missing(cur, create_text_index)
            except oracledb.DatabaseError as e:
                log.warning(
                    "Oracle Text index not created (%s). Keyword search disabled: "
                    "grant CTXAPP to the store user, or set [retrieval] text_search = false.",
                    e,
                )
                self.text_search_enabled = False

    def index_status(self, owner: str) -> dict:
        """Count what is indexed for a schema, for the settings page of the agent.

        Args:
            owner: Schema owner.

        Returns:
            {"tables": n, "examples": n, "last_indexed": the newest update or None}.
        """
        tables_sql = (
            f"SELECT COUNT(*), MAX(updated_at) FROM {self.index_table} WHERE schema_owner = :o"
        )
        examples_sql = f"SELECT COUNT(*) FROM {self.examples_table} WHERE schema_owner = :o"
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(tables_sql, o=owner)
            tables, last_indexed = cur.fetchone()
            cur.execute(examples_sql, o=owner)
            (examples,) = cur.fetchone()
        return {"tables": tables, "examples": examples, "last_indexed": last_indexed}

    # ---------------------------------------------------------------- write
    def get_fingerprints(self, owner: str) -> dict[str, str]:
        """Return table name -> fingerprint for the indexed tables of a schema.

        Args:
            owner: Schema owner.

        Returns:
            The fingerprints.
        """
        sql = f"SELECT table_name, fingerprint FROM {self.index_table} WHERE schema_owner = :o"
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(sql, o=owner)
            return dict(cur.fetchall())

    def upsert(self, owner: str, table: TableInfo, summary: str, embedding: list[float]) -> None:
        """Insert or replace one table in the index.

        Args:
            owner: Schema owner.
            table: The table.
            summary: Its summary.
            embedding: The embedding of the summary.
        """
        sql = f"""
            MERGE INTO {self.index_table} d
            USING (SELECT :owner AS o, :name AS n FROM dual) s
               ON (d.schema_owner = s.o AND d.table_name = s.n)
             WHEN MATCHED THEN UPDATE SET
                  ddl = :ddl, summary = :summary, search_text = :st, fk_json = :fk,
                  fingerprint = :fp, embedding = :emb, updated_at = SYSTIMESTAMP
             WHEN NOT MATCHED THEN INSERT
                  (schema_owner, table_name, ddl, summary, search_text, fk_json,
                   fingerprint, embedding)
                  VALUES (:owner, :name, :ddl, :summary, :st, :fk, :fp, :emb)"""
        foreign_keys = json.dumps([fk.to_dict() for fk in table.foreign_keys])
        with self.pool.acquire() as conn, conn.cursor() as cur:
            # bind long texts as CLOB (a plain str bind is limited to 32K)
            cur.setinputsizes(
                ddl=oracledb.DB_TYPE_CLOB,
                summary=oracledb.DB_TYPE_CLOB,
                st=oracledb.DB_TYPE_CLOB,
                fk=oracledb.DB_TYPE_CLOB,
            )
            cur.execute(
                sql,
                owner=owner,
                name=table.name,
                ddl=table.prompt_ddl(),
                summary=summary,
                st=table.search_text(summary),
                fk=foreign_keys,
                fp=table.fingerprint(),
                emb=to_vector(embedding),
            )
            conn.commit()

    def delete(self, owner: str, names: list[str]) -> None:
        """Remove tables from the index.

        Args:
            owner: Schema owner.
            names: Table names.
        """
        if not names:
            return
        sql = f"DELETE FROM {self.index_table} WHERE schema_owner = :1 AND table_name = :2"
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.executemany(sql, [(owner, name) for name in names])
            conn.commit()

    # ---------------------------------------------------------------- read
    def vector_search(self, owner: str, embedding: list[float], k: int) -> list[tuple[str, float]]:
        """Find the tables whose summary is closest to the question embedding.

        Args:
            owner: Schema owner.
            embedding: The question embedding.
            k: Number of tables.

        Returns:
            (table name, cosine similarity), best first.
        """
        sql = f"""
            SELECT table_name, VECTOR_DISTANCE(embedding, :v, COSINE) AS dist
              FROM {self.index_table} WHERE schema_owner = :o
             ORDER BY dist FETCH FIRST :k ROWS ONLY"""
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(sql, v=to_vector(embedding), o=owner, k=k)
            return [(name, 1.0 - distance) for name, distance in cur]

    def text_search(self, owner: str, question: str, k: int) -> list[tuple[str, float]]:
        """Find tables with Oracle Text (only if enabled).

        Args:
            owner: Schema owner.
            question: The user question.
            k: Number of tables.

        Returns:
            (table name, Oracle Text score), best first; [] if disabled or on error.
        """
        query = text_query(question)
        if not self.text_search_enabled or query is None:
            return []
        sql = f"""
            SELECT table_name, SCORE(1) FROM {self.index_table}
             WHERE schema_owner = :o AND CONTAINS(search_text, :q, 1) > 0
             ORDER BY SCORE(1) DESC FETCH FIRST :k ROWS ONLY"""
        try:
            with self.pool.acquire() as conn, conn.cursor() as cur:
                cur.execute(sql, o=owner, q=query, k=k)
                return [(name, float(score)) for name, score in cur]
        except oracledb.DatabaseError as e:
            log.warning("Keyword search failed, using vector search only: %s", e)
            return []

    def similarities(
        self, owner: str, embedding: list[float], names: list[str]
    ) -> dict[str, float]:
        """Compute the similarity of the question to some indexed tables.

        Used to rank the tables referenced by the candidates, which the search may have
        ranked beyond k_search.

        Args:
            owner: Schema owner.
            embedding: The question embedding.
            names: Table names.

        Returns:
            Table name -> cosine similarity (names not in the index are missing).
        """
        if not names:
            return {}
        binds, placeholders = _name_binds(names)
        sql = f"""
            SELECT table_name, VECTOR_DISTANCE(embedding, :v, COSINE) FROM {self.index_table}
             WHERE schema_owner = :o AND table_name IN ({placeholders})"""
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(sql, v=to_vector(embedding), o=owner, **binds)
            return {name: 1.0 - distance for name, distance in cur}

    def get_tables(self, owner: str, names: list[str]) -> dict[str, IndexedTable]:
        """Load indexed tables by name.

        Args:
            owner: Schema owner.
            names: Table names.

        Returns:
            Table name -> IndexedTable (names not in the index are missing).
        """
        if not names:
            return {}
        binds, placeholders = _name_binds(names)
        sql = f"""
            SELECT table_name, ddl, summary, fk_json FROM {self.index_table}
             WHERE schema_owner = :o AND table_name IN ({placeholders})"""
        tables = {}
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(sql, o=owner, **binds)
            for name, ddl, summary, fk_json in cur:
                tables[name] = IndexedTable(
                    name=name,
                    ddl=ddl,
                    summary=summary or "",
                    foreign_keys=_parse_foreign_keys(fk_json),
                )
        return tables

    def get_foreign_keys(self, owner: str) -> list[ForeignKey]:
        """Load all the relations stored in the index.

        Args:
            owner: Schema owner.

        Returns:
            The relations of all indexed tables.
        """
        sql = f"SELECT fk_json FROM {self.index_table} WHERE schema_owner = :o"
        foreign_keys = []
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(sql, o=owner)
            for (fk_json,) in cur:
                foreign_keys.extend(_parse_foreign_keys(fk_json))
        return foreign_keys

    # ---------------------------------------------------------------- few-shot examples
    def add_example(self, owner: str, question: str, sql: str, embedding: list[float]) -> None:
        """Store a few-shot example.

        Args:
            owner: Schema owner.
            question: The question.
            sql: The correct SQL.
            embedding: The question embedding.
        """
        insert = f"""
            INSERT INTO {self.examples_table} (schema_owner, question, sql_text, embedding)
            VALUES (:o, :q, :s, :v)"""
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.setinputsizes(s=oracledb.DB_TYPE_CLOB)
            cur.execute(insert, o=owner, q=question, s=sql, v=to_vector(embedding))
            conn.commit()

    def search_examples(self, owner: str, embedding: list[float], k: int) -> list[Example]:
        """Find the examples whose question is closest to the question embedding.

        Args:
            owner: Schema owner.
            embedding: The question embedding.
            k: Number of examples.

        Returns:
            The examples, closest first; [] if the table is missing or on error.
        """
        sql = f"""
            SELECT question, sql_text FROM {self.examples_table} WHERE schema_owner = :o
             ORDER BY VECTOR_DISTANCE(embedding, :v, COSINE) FETCH FIRST :k ROWS ONLY"""
        try:
            with self.pool.acquire() as conn, conn.cursor() as cur:
                cur.execute(sql, o=owner, v=to_vector(embedding), k=k)
                return [Example(question, sql_text) for question, sql_text in cur]
        except oracledb.DatabaseError as e:
            log.warning("Few-shot examples not available: %s", e)
            return []


def _name_binds(names: list[str]) -> tuple[dict[str, str], str]:
    """Build the bind variables of an IN list of table names.

    Args:
        names: Table names.

    Returns:
        (bind name -> table name, the placeholders to put in IN (...)).
    """
    binds = {f"n{i}": name for i, name in enumerate(names)}
    placeholders = ", ".join(f":{bind}" for bind in binds)
    return binds, placeholders


def _create_if_missing(cur: oracledb.Cursor, ddl: str) -> None:
    """Run a CREATE statement, ignoring "name is already used by an existing object".

    Args:
        cur: An open cursor.
        ddl: The CREATE statement.

    Raises:
        oracledb.DatabaseError: For any other error.
    """
    try:
        cur.execute(ddl)
    except oracledb.DatabaseError as e:
        (error,) = e.args
        if error.code != ORA_NAME_ALREADY_USED:
            raise


def _parse_foreign_keys(fk_json: str | list | None) -> list[ForeignKey]:
    """Parse the fk_json column.

    The column has an IS JSON constraint, so on 23ai and later python-oracledb returns it already
    decoded (a list); a plain string is still accepted.

    Args:
        fk_json: JSON list of relations (text or decoded), or None.

    Returns:
        The relations.
    """
    items = json.loads(fk_json) if isinstance(fk_json, str) else fk_json
    return [ForeignKey.from_dict(item) for item in items or []]
