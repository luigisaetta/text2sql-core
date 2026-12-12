"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Use text2sql-core from an application (the application decides whether/how to execute).
"""

from dataclasses import replace

from dotenv import load_dotenv

from text2sql_core.config import Settings
from text2sql_core.factory import build

load_dotenv()  # secrets only
settings = Settings.load("config.toml")
# settings can be adjusted in code, e.g. fewer tables for this application
settings = replace(settings, retrieval=replace(settings.retrieval, max_tables=5))

components = build(settings)
try:
    question = "Total amount sold by customer country in 2001"

    # 1) only the relevant schema (e.g. to feed your own agent / LLM)
    for ctx in components.retriever.retrieve(question):
        print(ctx.name, ctx.reason)

    # 2) validated SQL (never executed by the library)
    result = components.generator.generate(
        question, extra_instructions="Show the country name, not its id."
    )
    print(result.valid, result.attempts, result.tables)
    print(result.sql)
    print(result.usage)  # LLM tokens of the request
finally:
    components.close()
