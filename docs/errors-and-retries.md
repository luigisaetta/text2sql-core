# Errors and retries

This page explains what happens when something goes wrong during a request:
the SQL generation and its correction loop, the conversation it keeps, and the errors of the
database, the models and the configuration. The SQL is never executed, except by the
test battery (`t2sql eval`).

## 1. The correction loop of the SQL generation

`Text2SQL.generate(question)` (or `SQLGenerator.generate`) works in two steps:

1. **Schema retrieval:** the question embedding, the vector search and, when enabled, the
   LLM rerank select the relevant tables. If no table is found, the LLM is not called and
   the result has `valid=False`, `attempts=0` and `error="No relevant tables found"`.
2. **Generation and validation**, repeated up to `[generation] max_attempts` times (default 3):

```
attempt 1:  LLM answer ──> extract the SQL ──> check_read_only ──> EXPLAIN PLAN
               │                  │                  │                  │
               │              no SQL found       not read-only       ORA-xxxxx
               │                  └──────────────────┴──────────────────┘
               │                                     │
               │                          error message sent back
               ▼                                     ▼
          all checks pass               attempt 2 (same conversation + the error)
          -> valid=True                              ...
                                         after max_attempts -> valid=False
```

### What triggers a retry

An attempt fails, and the next one starts, in three cases:

| Check | Fails when | Error sent back to the LLM |
|---|---|---|
| `extract_sql` | The answer has no ```` ```sql ```` block and does not start like a query | `No SQL query found in the answer` |
| `check_read_only` | Not a single `SELECT` / `WITH` query: DML, DDL, PL/SQL, `FOR UPDATE`, more statements | e.g. `Forbidden keyword: DELETE`, `Multiple statements are not allowed` |
| `EXPLAIN PLAN` | Oracle cannot compile the query: unknown table or column, wrong syntax, wrong `GROUP BY`, missing grant | The Oracle message, e.g. `ORA-00904: "S"."AMOUNT": invalid identifier` |

`EXPLAIN PLAN` compiles the query and builds its plan, but does **not** execute it; the row it
writes to `PLAN_TABLE` is rolled back. It runs with the data DB user, so it also proves that
this user can see every table of the query.

### What does NOT trigger a retry

- **A valid query with a wrong meaning.** If the query compiles, it is accepted, even if it
  filters the wrong year or sums the wrong column. Only the test battery finds these errors
  (section 4).
- **Errors of the model or of the database connection.** They are raised as exceptions
  (section 3), not handled by the loop.

### The result

`GenerationResult` describes the outcome:

| Field | Valid SQL | No valid SQL after `max_attempts` |
|---|---|---|
| `valid` | `True` | `False` |
| `sql` | the valid query | the query of the last attempt (or `None` if it had no SQL) |
| `attempts` | the attempt that succeeded (1 = first try) | `max_attempts` |
| `error` | `None` | the error of the last attempt |
| `tables` | the tables given to the LLM | the same |
| `elapsed_s`, `usage` | time and LLM tokens of the whole request, retries included | the same |

`attempts` counts only the generation calls: the rerank call is not an attempt, but its
tokens are in `usage` (e.g. `attempts=1` with "2 LLM calls" = rerank + one generation).

An application should always check `result.valid` before using `result.sql`.

## 2. Who keeps the conversation

The conversation of the retries is kept **by the library, in memory, only for the duration of
the `generate()` call**:

- `SQLGenerator` starts a local list of messages: the system prompt (rules, schema, examples,
  `extra_instructions`) and the question.
- When an attempt fails, it appends the LLM answer and the `SQL_RETRY` prompt with the error
  (see `prompts.py`). The model sees its own query and why it was rejected, and fixes it
  instead of starting again.
- Each attempt sends the whole list to `client.responses.create`: the system prompt as
  `instructions`, the other messages as `input`.
- **Nothing is kept on the provider:** the requests use `store=False` and no
  `previous_response_id`, so every call is complete and independent.

Consequences:

- **No memory between questions.** When `generate()` returns, the list is gone: every question
  starts from zero. A chat that needs the previous turns must keep them in the application,
  e.g. passing the useful context in `extra_instructions`.
- **Safe with concurrent requests.** Each call has its own list, so requests sharing the same
  `Text2SQL` do not mix (the token meter is per request too).
- **Each retry costs more than the previous one:** it resends the prompt and the schema plus
  all the previous answers and errors. The input tokens grow at each attempt, and
  `result.usage` includes all of them.
- **Nothing is stored about the retries:** neither the store nor the provider. The failed
  attempts are only logged, at INFO level: `Attempt 1 failed: ORA-00904: ...`
  (visible with `t2sql -v`).

## 3. Errors of the models, the database and the configuration

### Network retries of the SDK

The OpenAI SDK, used for both providers, retries a request by itself (by default 2 times,
with exponential backoff) on connection errors, timeouts and HTTP 408, 409, 429 and 5xx.
These retries are invisible to the library and to `attempts`. The timeout of a request is
600 seconds (connection: 5 seconds), because reasoning models can take minutes.

If the SDK gives up, the error is raised to the caller (`openai.APIError` and subclasses).

### What each part does with an error

| Where | Error | What happens |
|---|---|---|
| Rerank (retrieval) | The LLM call fails, or the answer is not usable JSON | Logged as a warning; the tables of the vector search are used instead (reason `retrieval` instead of `rerank`). The request continues. |
| Embedding of the question | Model error | Raised to the caller |
| Generation | Model error (after the SDK retries) | Raised to the caller; the attempts done so far are lost |
| `EXPLAIN PLAN` | Oracle error on the query (`DatabaseError`) | Sent back to the LLM: it is a retry (section 1) |
| `EXPLAIN PLAN` | Connection error (pool, network) | Raised to the caller |
| Indexing (`index()`) | One table fails (dictionary, LLM summary, embedding) | Logged; the table goes in `IndexReport.failed` and the run continues with the other tables. Run `index` again: only the failed or changed tables are processed. |

### The command line

`t2sql` prints one line and a hint instead of a traceback (`errors.py`). The traceback is
printed only with `-v`.

```
Database error: ORA-01017: invalid credential or not authorized; logon denied
  hint: wrong user or password in .env, or the account is locked: run `t2sql preflight`
  (run with -v to see the full traceback)
```

- `Database error: ...` for Oracle and python-oracledb errors, with a hint for the known
  codes (ORA-01017, ORA-01031, ORA-00942, ORA-12506, DPY-6005, ...).
- `Model error: ...` for the LLM and embedding endpoint, with a hint for timeouts, connection
  errors and HTTP 400, 401, 403, 404 and 429.
- `OCI error: ...` for the OCI SDK (e.g. `~/.oci/config` or the profile).
- `Configuration error: ...` for a missing or invalid `config.toml` or `.env` setting.

A new known error gets its hint in `errors.py` (`ORACLE_HINTS`, `HTTP_HINTS`), not a `try`
in the command.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | The generated SQL is not valid (`t2sql sql`), a preflight check failed, an eval case failed |
| 2 | Configuration missing or invalid |
| 3 | Error of the database or of a model |
| 130 | Interrupted (Ctrl-C) |

`t2sql sql` prints the SQL on stdout; when it is not valid it adds
`-- NOT VALID: <last error>` on stderr, and exits with 1. `--json` prints the whole
`GenerationResult`, with `attempts` and `error`.

## 4. Errors in the test battery

`t2sql eval` is the only place where generated SQL is executed (read-only data user, after
`check_read_only`, with `[evaluation] max_rows` and `timeout_s`). Each case can fail for a
different reason, shown in its line:

| Reason | Meaning |
|---|---|
| `the expected SQL fails: ...` | The query of the cases file is broken: the case fails and the LLM is not called |
| `no valid SQL after N attempts: ...` | The correction loop did not produce a valid query |
| `the generated SQL fails: ...` | The query compiled but failed at execution (e.g. timeout, too many rows) |
| a difference (row count, columns, values) | The query runs but gives another result: a wrong meaning |

`EXPLAIN PLAN` cannot catch a wrong value: `STATUS = 'APPROVED'` compiles when the data
says `'Approved'`, and returns no rows. Such errors never reach the correction loop; the
values of the code columns in the index prevent them
([values of the code columns](advanced-configuration.md#values-of-the-code-columns)).

One failed case never stops the battery. The retrieval check (search positions of the
needed tables) is optional: if its search fails, it is skipped and the outcome of the case is
kept.

## 5. Tuning

- `[generation] max_attempts` (default 3): more attempts fix more queries, but every attempt
  is a longer and more expensive request. With 1, there is no correction loop.
- Few-shot examples (`t2sql load-examples`) and table hints reduce the failed attempts more
  than raising `max_attempts`.
- Look at the failed attempts with `t2sql -v sql "..."`: the log shows each error.
