"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Use text2sql-core from an application (the application decides whether/how to execute).

Run it from the directory with config.toml and .env, after t2sql init-store and t2sql index.
"""

from text2sql_core import Text2SQL

question = "Total amount sold by customer country in 2001"

# reads .env (DB connections, secrets) and config.toml; the pools are closed at the end
with Text2SQL.from_config() as t2sql:
    # 1) only the relevant schema (e.g. to feed your own agent / LLM)
    for ctx in t2sql.retrieve(question):
        print(ctx.name, ctx.reason)

    # 2) validated SQL (never executed by the library)
    result = t2sql.generate(question, extra_instructions="Show the country name, not its id.")
    print(result.valid, result.attempts, result.tables)
    print(result.sql)
    print(result.usage)  # LLM tokens of the request
