-- Example setup, to be adapted by a DBA. Run as ADMIN.
-- Two users, two different responsibilities:
--   T2S_READER : read-only on the data schema. Used for introspection and EXPLAIN PLAN.
--                The application that EXECUTES generated SQL should use a user like this one.
--   T2S_STORE  : owns the index tables (vectors, summaries, few-shot examples).

-- read-only user on the data schema
CREATE USER t2s_reader IDENTIFIED BY "<choose-a-strong-password>";
GRANT CREATE SESSION TO t2s_reader;
-- grant SELECT only on the tables/views that may be queried, e.g.:
-- GRANT READ ON sales.customers TO t2s_reader;
-- or, on 23ai and later, on the whole schema:
-- GRANT READ ANY TABLE ON SCHEMA sales TO t2s_reader;

-- index owner
CREATE USER t2s_store IDENTIFIED BY "<choose-a-strong-password>"
  QUOTA 1G ON data;
-- CREATE SEQUENCE: the examples table has an IDENTITY column
GRANT CREATE SESSION, CREATE TABLE, CREATE SEQUENCE TO t2s_store;
-- only if [retrieval] text_search = true in config.toml (optional Oracle Text keyword search)
-- GRANT CTXAPP TO t2s_store;
