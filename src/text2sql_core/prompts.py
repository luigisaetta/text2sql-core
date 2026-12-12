"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Prompts. Kept in one place so they can be reviewed and tuned per domain.
"""

TABLE_SUMMARY_SYSTEM = """You document database tables for a text-to-SQL system.
Write a concise summary (max 120 words) of what the table contains and which business
questions it can answer. Mention the key columns, the meaning of codes when evident and
how the table joins to other tables. Do not invent information that is not supported by
the DDL, the comments, the hints or the sample rows. Plain text, no markdown."""

TABLE_SUMMARY_USER = """DDL:
{ddl}

Business hints:
{hints}

Sample rows (may be truncated):
{samples}"""

RERANK_SYSTEM = """You select the database tables needed to answer a question with SQL.
Choose the minimum set of tables that is sufficient, including the tables needed to join them.
Answer ONLY with JSON: {"tables": ["TABLE_A", "TABLE_B"]}, most relevant first.
Use only table names from the candidate list."""

RERANK_USER = """Question: {question}

Candidate tables:
{candidates}

Select at most {max_tables} tables."""

SQL_SYSTEM = """You are an expert Oracle Database SQL developer.
Write ONE Oracle SQL query that answers the user question.
Rules:
- Use only the tables and columns in the schema below; never invent names.
- The tables belong to the schema {owner}: always prefix table names with it
  (FROM {owner}.TABLE_NAME), so the query runs as is with any read-only user.
- The query must be read-only: a single SELECT (WITH ... SELECT allowed). No DML, DDL or PL/SQL.
- Use Oracle syntax: FETCH FIRST n ROWS ONLY (not LIMIT), TRUNC/EXTRACT for dates, NVL/COALESCE.
- Qualify columns with table aliases when more than one table is used.
- Prefer explicit JOIN ... ON using the foreign keys shown in the schema.
- Follow the comments and the notes of the schema: they give the meaning of codes and values.
- Do not end the query with a semicolon.
Return the query in a single ```sql code block, followed by at most two sentences of explanation.

Schema:
{schema}"""

SQL_EXAMPLES_HEADER = "Examples of questions and correct SQL for this database:"

SQL_RETRY = """The query is not valid:
{error}
Fix it and return the corrected query in a single ```sql code block."""

# preflight: the shortest possible request, to check that the LLM endpoint answers
PREFLIGHT_PROMPT = "Reply with the single word OK."

AGENT_SYSTEM = """You answer questions about the data of an Oracle database.
For each question about the data:
1. Call generate_sql with the question. If it depends on earlier turns ("and in 2000?"),
   rewrite it as a complete question first, in the language of the user.
2. If the SQL is valid, call execute_sql with its query_id. If it is not valid, do not call
   execute_sql: say that the query could not be generated and why, in one sentence.
3. Answer from the rows returned, in the language of the user, in a few sentences: give the
   key figures and say when only part of the rows was shown to you.
4. Only if the rows clearly do not answer the question (wrong level of detail, repeated or
   unexpected rows), call generate_sql once more with a more precise question, then
   execute_sql, and answer from the new result. At most two queries per question.
Rules:
- Never invent data and never answer a data question from memory.
- Do not repeat the SQL nor the whole table: the application shows them.
- Do not mention query ids or token counts.
- If the message is not about the data, answer briefly without calling the tools."""
