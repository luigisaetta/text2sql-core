"""
Author: L. Saetta
Date last modified: 2026-12-22
License: MIT
Description: Public API of text2sql-core.

Schema indexing, vector-based schema retrieval and validated SQL generation
for Oracle Database (23ai or later).
"""

from .config import RetrievalConfig, Settings
from .factory import Text2SQL, build
from .generator import SQLGenerator
from .indexer import IndexReport, SchemaIndexer, load_hints, load_relations
from .introspection import SchemaReader
from .models import GenerationResult, TableContext, TableInfo, render_schema
from .retriever import SchemaRetriever
from .sql_guard import SQLValidator, UnsafeSQLError, check_read_only
from .store import OracleSchemaStore, SchemaStore

__all__ = [
    "GenerationResult",
    "IndexReport",
    "OracleSchemaStore",
    "RetrievalConfig",
    "SQLGenerator",
    "SQLValidator",
    "SchemaIndexer",
    "SchemaReader",
    "SchemaRetriever",
    "SchemaStore",
    "Settings",
    "TableContext",
    "TableInfo",
    "Text2SQL",
    "UnsafeSQLError",
    "build",
    "check_read_only",
    "load_hints",
    "load_relations",
    "render_schema",
]

__version__ = "1.0.0"
