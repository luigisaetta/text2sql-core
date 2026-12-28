# SQL agent and web UI

A conversational agent for the data of the schema: it **describes the tables**, **generates
the SQL** with text2sql-core, **executes it** with the read-only user, **draws charts** of the
results and **answers** from the rows, or answers directly when no tool is needed. It is built with the
[Locus SDK](https://locusagents.ai/) (`Agent` + `AgentServer`) and has a Next.js web UI in
[`ui/`](../ui). It is an application on top of the library, not part of it. Questions can
also be asked by voice, transcribed on the Mac by a local model: an **experimental** feature,
**macOS on Apple Silicon only** and off by default (see
[Voice questions](#voice-questions-experimental-macos-only)).

```bash
scripts/start_agent_ui.sh          # agent server on 127.0.0.1:8000, UI on http://127.0.0.1:3000
scripts/start_agent_ui.sh prod     # same, with a production build of the UI
```

Run it after `t2sql index` (the index must exist), from the repository root: like `t2sql`,
it reads `config.toml` and `.env` from there. Ctrl+C stops both processes.

## How it works

```
browser ──► Next.js (ui/)  /api/stream, /api/info, /api/queries/[id], /api/transcribe   (adds the bearer key)
              │
              ▼
           AgentServer (agent/, Locus)  POST /stream, GET /info, GET /queries/{id}, POST /transcribe
              │
              ├─ agent LLM (OCI Generative AI, Responses API)
              ├─ tool describe_tables ──► schema index (all tables, a topic, or named tables)
              ├─ tool generate_sql ──► Text2SQL.generate  (retrieval, rerank, generation, EXPLAIN PLAN)
              ├─ tool execute_sql  ──► read-only data DB user (check_read_only, row limit, timeout)
              └─ tool make_chart   ──► checks a chart of an executed query (the UI draws it)
```

For each message the agent LLM chooses what is needed:

- **no tool** for greetings, general explanations, or comments and calculations on rows
  already returned in the conversation ("what share of the total is each channel?");
- **`describe_tables`** when the user asks which data there is or what a table contains:
  without arguments it lists all the indexed tables with their summary; with a `topic` it
  describes the tables the schema retrieval of text2sql-core finds for it; with `tables`
  (comma-separated names) it describes those. Only the index is read, never the data (with
  `[index] column_values` the DDL of the index includes the values of the code columns, so
  the agent can say which statuses or types there are);
- **`generate_sql`, then `execute_sql`** when the answer needs data: the question is first
  rewritten as a complete one if it is a follow-up ("and in 2000?"; the conversation of each
  thread stays in memory, in the Locus `MemoryCheckpointer`, which keeps only the last 2
  checkpoints of a thread: each holds the whole conversation; it is lost at restart), `execute_sql` gets the `query_id` that `generate_sql` returned,
  and the answer comes from the rows of the result that fit in `model_chars` (all of them
  for a result of normal size).

- **`make_chart`** when the user asks for a chart: see *Charts* below.

If the rows clearly do not answer the question (for example a tie that repeats rows for
every month), the agent may write one more query; at most three queries per message. The
conversation shows the rows of the last query, the earlier ones collapsed.

| File | Role |
|---|---|
| `text2sql_agent/server.py` | builds the agent and the `AgentServer`; adds `GET /info`, `GET /queries/{id}`, `GET /activity`, `POST /feedback`, `POST /transcribe` and the `GET /admin/...` routes of the console |
| `text2sql_agent/activity.py` | a hook that records each request in memory, for the console |
| `text2sql_agent/history.py` | the requests saved in the store DB, for the console |
| `text2sql_agent/signals.py` | the signals of a problem in a request and its problem score |
| `text2sql_agent/admin.py` | the figures of the console: source of the requests, signals, overview, tables |
| `text2sql_agent/settings_view.py` | the configuration in use, for the Settings page (never a secret) |
| `text2sql_agent/telemetry.py` | traces to OCI APM, without the content of the requests |
| `text2sql_agent/voice.py` | voice questions (experimental, macOS only): checks the recording and transcribes it with the local speech model |
| `text2sql_agent/tools.py` | the four tools |
| `text2sql_agent/charts.py` | the checks of a chart request against the rows of a query |
| `text2sql_agent/results.py` | read-only execution, JSON values, the bounded cache of the queries |
| `text2sql_agent/model.py` | the Locus model from `[provider]` and `[agent]` |
| `text2sql_agent/usage.py` | a hook that streams the tokens of each agent model call |
| `../ui/` | the web UI (Next.js, App Router, Tailwind) |
| `../scripts/start_agent_ui.sh` | starts both |

The agent prompt is `AGENT_SYSTEM` in `src/text2sql_core/prompts.py`, with the other prompts.

## Charts

`make_chart(query_id, chart, x, y, series, title)` names an executed query and its columns;
**the LLM never sends the data**. The UI draws the chart from all the rows of the query
(`GET /queries/{id}`, up to `max_rows`), so the figures on the chart are those of the
database. The query may be one of an earlier turn: "chart these data" draws the rows the
agent already has, with no new query.

| Chart | Used for (the agent chooses when the user does not say) |
|---|---|
| `line` | time on the x axis; one line per series |
| `area` | time, one series |
| `bar` | categories compared by a measure, parts of a whole (horizontal with many or long names) |
| `stacked_bar` | parts of a whole over time or for several wholes |
| `scatter` | two measures against each other |
| `donut` | only when the user asks for a pie or a donut: one row per part of one whole |

`series` names a column whose values become the series (e.g. the channel of rows by channel
and quarter); without it, every column of `y` is a series. The checks in `charts.py` reject,
with a message the LLM reads and acts on: unknown or non numeric columns, a `series` with
two `y` columns, repeated points (a dimension the chart ignores), more than 8 series (3 for
`scatter`) and more than 50 bars. A `donut` takes one measure, no series and at most 6
rows, all positive; the agent never picks it by itself, because bars on one baseline
compare the parts more exactly than angles. Its shares are written beside the slices.

The chart has a fixed palette of 8 colors (a series keeps its color), one y axis, a tooltip,
a legend for two or more series and a table view. The chart can be exported as a PNG image
with its title and legend: **Copy** puts it on the clipboard, to paste into slides or
documents, and **PNG** downloads it. In dark mode the chart uses darker steps of the same
eight colors, checked on the dark background, and the image is dark too.

**Drill-down:** a click on a bar, a donut slice or a point of a line or area chart shows a
bar under the chart with a follow-up question on the clicked value, for example *Drill
down into CHANNEL_NAME = Shop of "2001 Sales by Channel": break this value down by the
most useful dimension.* **Ask** sends it, **Edit** puts it in the question box to change it
first (e.g. to name the dimension). The question is written in Italian or in English, the
language the UI guesses from the question of the turn (from common words, ignoring column
names), so that the answer stays in the language of the conversation; other languages get
the English text. The agent picks the dimension and answers as for any other question;
scatter points are not clickable.

## Voice questions (experimental, macOS only)

A question can be asked by voice. This feature is **experimental** and works **only on
macOS with Apple Silicon** (M1 or later). The speech is transcribed on the Mac itself, with
no audio sent to any service, by
[Cohere Transcribe 2.0 nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano)
(0.45B parameters, Apache 2.0, 14 languages including Italian), running on the GPU through
[mlx-audio](https://github.com/Blaizzy/mlx-audio).

How it works:

1. The microphone button beside the question box records the question: click to start,
   click to stop (it stops by itself after `max_seconds`).
2. The browser converts the recording to a mono WAV at 16 kHz, the format the model reads,
   so the server needs no audio converter.
3. The UI posts it to `POST /transcribe` on the agent server, which transcribes it.
4. The text goes into the question box, to check and edit before sending: a wrong word
   never becomes a query by itself.

Setup, once, from the repository root:

```bash
uv sync --group voice    # mlx-audio and its dependencies (uv group voice, macOS arm64 only)
```

then set `enabled = true` in `[agent.voice]` of `config.toml` and start the agent with
`scripts/start_agent_ui.sh`. The start script keeps the voice group installed
(`uv sync --inexact`); a plain `uv sync` removes it again.

- At the first start the model (about 0.9 GB) is downloaded from Hugging Face, in the
  background: the agent answers at once, and the first voice question waits for the model.
  Later starts read it from the Hugging Face cache (`~/.cache/huggingface`).
  The model is public: no Hugging Face account is needed. If the download fails because a
  saved Hugging Face token has expired, run `hf auth logout` (or `hf auth login`).
- The microphone appears only when the agent server can transcribe: `enabled = true`, macOS
  on Apple Silicon and the voice group installed. Otherwise the server logs why at start.
- The browser allows the microphone only on secure pages, such as `localhost` and
  `127.0.0.1`, and asks for the permission at the first recording.

Versions, tested models and languages:
[docs/voice-cohere-transcribe.md](../docs/voice-cohere-transcribe.md).

`[agent.voice]` settings:

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `false` | voice questions on or off |
| `model` | `CohereLabs/cohere-transcribe-2.0-nano` | speech-to-text model, from Hugging Face (the larger `CohereLabs/cohere-transcribe-2.0` is more accurate and slower) |
| `language` | `it` | language of the questions; `auto` lets the model choose, but a fixed language is more reliable on short questions |
| `max_seconds` | 30 | longest recording accepted |

## The stream

The UI calls `POST /stream` with `{"prompt", "thread_id"}` and reads server-sent events
(`data: {json}` frames, then `data: [DONE]`):

The UI shows the progress and the SQL in the **activity panel** on the left, and the
conversation (answers and result tables) in the centre.

| Event | When | Shown as |
|---|---|---|
| `tool_start` / `tool_complete` `describe_tables` | the agent reads the schema index | "Looking at the schema", then the tables described |
| `tool_start` `generate_sql` | the SQL generation starts | "Generating the SQL", with the question as the agent rewrote it; a second one starts a new query |
| `tool_complete` `generate_sql` | SQL ready (or not valid) | the SQL, the tables, attempts, time, the tokens of text2sql-core |
| `tool_start` `execute_sql` | the query starts | "Running the query" |
| `tool_complete` `execute_sql` | rows fetched | number of rows; the UI reads all of them from `GET /queries/{id}` |
| `tool_start` / `tool_complete` `make_chart` | the chart is checked | "Preparing the chart", then type and columns; the UI reads the rows and draws it |
| `custom` `model_usage` | after every call of the agent LLM | the agent tokens |
| `done` | the answer is ready | the answer (Markdown: paragraphs, headings, lists, tables, bold, code) |
| `error` | the run failed | an error box |

Token streaming of the answer is off (`stream_tokens=False`): in Locus 6.9 the streamed OCI
Responses calls do not report their usage, and the token count matters more here. The steps
are streamed anyway, because they are events of the run.

## Dark mode

The moon button at the top of the side panel (and of the console) switches the UI to
dark mode; the sun button switches it back. The choice is kept in the browser
(`localStorage`); without a choice the UI follows the mode of the system. The dark colors
are in `ui/src/app/globals.css`: the Tailwind palette the UI uses is reversed there, so the
components need no change to follow the mode; the SQL blocks stay dark in both modes.

## Tokens

Every turn shows two counts, and the activity panel their sum for the session:

- **text2sql**: the LLM calls of text2sql-core (rerank and generation attempts), with the
  reasoning tokens, in the `usage` of the `describe_tables` and `generate_sql` results;
- **Agent**: the calls of the agent LLM (one before each tool and one for the answer), from
  the `model_usage` events.

## Console

The **console** of the UI (`/admin`, linked as **Console** in the side panel, opens in a
new tab) has a side menu with two groups:

- **Monitoring**
  - **Overview**: requests, problems, thumbs up and down, tokens and time; the requests by
    day, the problems stacked on the others; how many requests show each signal (a link
    opens them);
  - **Requests**: every request, the newest first, or only the problems (score 2 or
    more), the worst first; a filter by signal and a search in the questions. Each row
    shows the time, the question with what happened as badges (its signals, running,
    chart, schema, no tools), the queries, the tokens, the seconds and the problem score;
    it opens on its signals, queries (SQL, tables, best search score, attempts, rows),
    tokens, feedback and answer;
  - **Tables**: for each table, the requests that had it in the prompt, how often the SQL
    used it, and how often it was in a problem request. A table often in problems is a
    candidate for a hint or a better summary.
- **Configuration**
  - **Settings**: the configuration in use, read-only (see [Settings page](#settings-page)).

**Where the requests come from.** The agent server records every request in memory (a
Locus hook, `activity.py`), up to `activity_size`. With `enabled = true` in
`[agent.admin]` it also **saves each finished request in the store DB**. The monitoring
pages use one source, shown next to the title of each page:

| `[agent.admin] enabled` | Source | Period | After a restart |
|---|---|---|---|
| `true` | **Store DB**, plus the requests still running (only in memory) | 1, 7 or 30 days, at most `retention_days` | kept |
| `false` | **Memory only**, with a notice | 1, 7 or 30 days, since the start of the server | lost |

The figures are the same in both cases: they are computed when a page is read, from the
records of the requests (`admin.py`). With `activity_size = 0` and the DB off nothing is
recorded, and the pages say so.

Under each answer the user can give a **thumbs up or down**; the thumbs down asks for an
optional note. The feedback is kept with the request, in memory and, when saved, in the
store DB.

### Signals

A request has no expected SQL, so nothing says for sure that its answer is wrong: the
**signals** are clues, and the problem score is the sum of their weights.

| Signal | Weight | When |
|---|---|---|
| thumbs down | 5 | the user gave a thumbs down |
| run error | 5 | the agent run ended with an error |
| invalid SQL | 4 | no valid SQL after all the attempts |
| execute error | 4 | a query failed or timed out in execution |
| tool error | 3 | another tool call failed (e.g. a chart) |
| no rows | 2 | a query returned no rows |
| requeried | 2 | the agent generated more than one query |
| low similarity | 2 | the best table of a query has a search similarity below `low_similarity` (not with `text_search`) |
| corrected | 1 | the SQL was corrected after an `EXPLAIN PLAN` error |
| unused tables | 1 | some tables of the prompt are not named in the SQL |

A no rows or a weak search hints at the **retrieval** (the right tables did not reach the
prompt); corrections, invalid SQL and a thumbs down with the right tables in the prompt
hint at the **generation**. A no rows with the right tables is often a filter on a value
written differently from the data (`'APPROVED'` for `'Approved'`): turn on
`[index] column_values` (see
[values of the code columns](../docs/advanced-configuration.md#values-of-the-code-columns)). To measure a case for sure, add it to a test battery with its
expected SQL (see [docs/sql-test-battery.md](../docs/sql-test-battery.md)).

The requests are saved in the table `<table_prefix>ACTIVITY` of the schema of the index
(the store user), created at the first start with `[agent.admin] enabled`: one row per
request, with its record as JSON (question, queries, SQL, tables, tokens, answer, never
the rows of the results) and the feedback. The writes run in one background thread: the
answer never waits for the database, and a failed write is logged, not raised. Requests
older than `retention_days` are deleted once a day.

### Settings page

The **Settings** page of the console (`/admin/settings`) shows, read-only, the configuration in use: the version, the
schema, the state of the index (tables and few-shot examples in the store, last update),
the models, and every section of `config.toml` used by the library and the agent, with
what a change needs besides a restart (e.g. `t2sql index --force`). It is always on. The values are read at the start of the agent
server: to change one, edit `config.toml` and restart. The DB connections, the
compartment and the secrets of `.env` are never shown.

## Telemetry (OCI APM)

With `enabled = true` in `[agent.telemetry]`, each request becomes an **OpenTelemetry
trace** in OCI Application Performance Monitoring: an `invoke_agent` span for the
request, a `chat` span for each call of the agent LLM and an `execute_tool` span for each
tool (`describe_tables`, `generate_sql`, `execute_sql`, `make_chart`), with the times,
the tokens and the error types as attributes. The `TelemetryHook` of Locus records the
spans and the OCI APM exporter of Locus sends them (`locus-sdk[telemetry]`, in the
`agent` group). Only the traces are exported, not the OpenTelemetry metrics: OCI APM
answers 404 to the metrics path of the Locus exporter.

To turn it on:

1. in the OCI console, open the APM domain and copy its **Data upload endpoint** and one
   of its **private** data keys (the public keys are for browsers);
2. put them in `.env`: `OCI_APM_DATA_UPLOAD_ENDPOINT` and `OCI_APM_PRIVATE_DATA_KEY`;
3. set `enabled = true` in `[agent.telemetry]` of `config.toml` and restart the agent.

The Settings page of the console shows whether it is running. A missing variable or a
wrong endpoint does not stop the agent: the telemetry stays off and the log says why.

**What leaves the server**: the names of the spans and of the tools, the models, the
times, the token counts and the error types. **Never sent**: the questions, the SQL, the
rows, the answers and the error messages. The hook records no tool arguments, results or
messages, and every span goes through a filter before the export (`telemetry.py`,
`without_content`) that drops those attributes and the error texts, since a database
error can quote a part of the SQL.

## Settings

Section `[agent]` of `config.toml` (the library ignores it; `[agent.voice]` is described in [Voice questions](#voice-questions-experimental-macos-only)):

| Key | Default | Meaning |
|---|---|---|
| `model` | `""` | LLM of the agent; empty = the `[llm]` model. Same provider and region |
| `max_rows` | 500 | rows fetched for the UI; the others are not read and the table says it |
| `model_chars` | 20000 | characters of rows of a result that the agent LLM reads (about 5000 tokens); the rows that do not fit are only in the UI, and the agent says it saw part of the result. Increase it if it says so on results it should read in full |
| `timeout_s` | 60 | maximum time of a query |
| `max_iterations` | 8 | model turns of the agent for one message (one per tool call, plus the answer) |
| `activity_size` | 500 | requests kept in memory for the console (and the feedback); 0 = off |

Section `[agent.admin]`:

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `false` | save the requests in the store DB, so that the console keeps them across restarts; needs `activity_size` above 0 |
| `retention_days` | 30 | saved requests older than this are deleted |
| `low_similarity` | 0.3 | below this best search similarity (cosine) a query gets the low similarity signal; ignored with `[retrieval] text_search` |

Section `[agent.telemetry]` (see [Telemetry](#telemetry-oci-apm)):

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `false` | export the traces to OCI APM; needs `OCI_APM_DATA_UPLOAD_ENDPOINT` and `OCI_APM_PRIVATE_DATA_KEY` in `.env` |
| `service_name` | `"text2sql-agent"` | the service of the traces in APM |

Environment, set by the start script: `AGENT_PORT` (8000), `UI_PORT` (3000),
`LOCUS_SERVER_API_KEY` (a new random key at each start, unless already set) and
`AGENT_URL` (where the UI finds the agent server).

Only **OCI Generative AI** is supported for the agent LLM (`OCIResponsesModel`, stateless:
`store=False`), with `user_principal`, `resource_principal` or `instance_principal`.

## Security

- The agent LLM **never sends SQL to execute**: `generate_sql` stores the validated query
  under a random id, `execute_sql` runs only a stored query. A made-up id is an error the
  model reads.
- Execution: read-only data DB user, `check_read_only`, at most `max_rows` rows,
  `timeout_s`, then a rollback. The limits of the library apply (see the README,
  *Security*): row-level security belongs in the database.
- Both servers listen on **127.0.0.1** only. Every route of the agent server but `/health`
  needs the bearer key; the key stays on the Next.js server, never in the browser.
- Questions, the SQL, the rows of each result (up to `model_chars`) and the described
  tables (summary and DDL) are sent to the agent LLM.
- The records of the requests (questions, SQL, answers; never the rows of the results) stay in
  the memory of the agent server, behind the bearer key, and are lost when it stops. The
  questions may contain personal data: set `activity_size = 0` where they must not be kept.
- With `[agent.admin] enabled`, the same records and the feedback are **saved in the store DB**
  (table `<table_prefix>ACTIVITY`), for at most `retention_days`. All values are bound.
  The console has **no login** of its own: like the rest of the UI it relies on the bearer
  key between the servers and on listening on 127.0.0.1. Before running the UI on a shared
  server, protect `/admin` and `/api/admin` in the deployment (reverse proxy, IAM).
- Voice questions (experimental): the recording goes only from the browser to the agent
  server on the same Mac, behind the bearer key. It is checked (a mono WAV at 16 kHz, at
  most `max_seconds`), transcribed by the local model and not kept: the temporary file is
  deleted at once. Only the text, once sent by the user, reaches the agent LLM.
- Telemetry (off by default): only names, times, tokens and error types go to OCI APM,
  never the questions, the SQL, the rows, the answers or the error messages. The APM
  private data key stays in `.env` and is never shown in the Settings page.

## MCP server

The tools of this agent, except `make_chart`, are also published to any MCP client by the
MCP server in [mcp_server/](../mcp_server/README.md): same `build_tools`, same checks, stdio
only, without the agent LLM. Changing a tool here changes it there too.

## Eval advisor

A second Locus agent in `eval_advisor/` reads the reports of `t2sql eval` and suggests the
actions to improve them: see [docs/eval-advisor.md](../docs/eval-advisor.md).

## Run the parts alone

```bash
uv run uvicorn --factory text2sql_agent.server:create_app --app-dir agent --port 8000
```

```bash
npm --prefix ui run dev
```

Without `LOCUS_SERVER_API_KEY` the agent server accepts calls without a key (local use
only). Tests (no DB, no LLM: a model double and fakes): `uv run pytest tests/test_agent.py`.
