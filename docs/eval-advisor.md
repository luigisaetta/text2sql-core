# Eval advisor

An agent that reads the reports of `t2sql eval --report` and suggests the **actions to
improve the results, in order of priority**. It is built with the
[Locus SDK](https://locusagents.ai/), like the SQL agent, and lives in
[`agent/eval_advisor/`](../agent/eval_advisor). It is an application on top of the
library, not part of it.

```bash
scripts/eval_advisor.sh                                   # all the reports in eval-reports/
scripts/eval_advisor.sh eval-reports --last 2 --lang it --hints examples/hints_tpcds_biz.json
```

Run it from the repository root, after `t2sql index`: like `t2sql`, it reads `config.toml`
and `.env` from there. The script runs `PYTHONPATH=agent uv run python -m eval_advisor`.

| Option | Meaning |
|---|---|
| `directory` | where the JSON reports are (default `eval-reports`); other JSON files are skipped |
| `--last N` | read only the newest N reports (by creation time) |
| `--lang en\|it` | language of the output (default `en`) |
| `--hints FILE` | the hints file of the index, so that the proposals edit the current hints |
| `--out FILE` | the detailed report (default `<directory>/advice-<time>.md`) |
| `--config FILE` | another `config.toml` |

## What it does

1. **Banner**, then one line per run: battery, accuracy and the cases passed without a
   needed table.
2. **Digest**, without an LLM ([`reports.py`](../agent/eval_advisor/reports.py)): the runs,
   the settings that change between them, the cases with a problem in some run and the
   needed tables missing from the prompt. Each problem case has a kind: `retrieval` (a
   needed table was missing when it failed), `lucky pass` (it passed without a needed
   table), `flaky` (it failed in some runs with all the needed tables) or `generation`
   (it always failed with all of them). The cases still failing in the newest run of each
   battery come first. The same case id in two batteries (e.g. English and Italian) is one
   case.
3. **Analysis** by the agent LLM, shown step by step: it activates the
   **`eval-diagnosis` skill**, then uses the tools to look deeper.
4. **Summary** on screen (overview, then each action with its cost, cases and effect) and
   a **detailed report** in Markdown: for each action the evidence, the cause, a
   ready-to-apply proposal (the hint JSON, the `config.toml` lines, the new wording of a
   case in every battery) and the command to check it; then the ideas considered and
   rejected, the runs, the problem cases and the missing tables.

The analysis is advice: the agent changes nothing. Apply a proposal, then measure it with
the command it gives.

## The skill

[`skills/eval-diagnosis/SKILL.md`](../agent/eval_advisor/skills/eval-diagnosis/SKILL.md)
holds what was learned improving the retrieval on large schemas: the pipeline and its
settings, the meaning of the report fields, the known causes of failure with their signals
and fixes (cheapest first), the lessons of the TPC-DS work, how to rank the actions and
how to write a proposal. The agent loads it on demand (a Locus skill: the catalog is in
the system prompt, the instructions are read when the agent activates it). Edit this file
to teach the advisor something new.

The system prompt is `ADVISOR_SYSTEM` in `src/text2sql_core/prompts.py`. The agent hands
in its answer with the tool `submit_advice`, whose arguments are the `Advice` model of
[`advice.py`](../agent/eval_advisor/advice.py): invalid arguments come back to the model
as errors to fix. A tool call is reliable on every model, while a final message in JSON
is not (the model may end the run in prose).

## Tools

All of them only read ([`tools.py`](../agent/eval_advisor/tools.py)):

| Tool | Reads |
|---|---|
| `case_details` | one case in every run: question, expected and generated SQL, ranks, tables in the prompt |
| `search_ranks` | the vector search of the index for a question: the rank and similarity of the named tables, the first `k_search` hits and the cut-offs (`candidates`, `max_expanded`, `max_tables`) |
| `describe_tables` | summary, columns, referenced tables and referrers, from the index |
| `table_hints` | the current hints of tables, from `--hints` |

The advisor opens only the pool of the index (store) DB user: it never reads the data,
never generates or executes SQL, and calls the embedding model only to embed the questions
in `search_ranks`. The agent LLM is the `[agent]` model (or the `[llm]` one), on OCI
Generative AI, like the SQL agent.

What is sent to the agent LLM: the digest (case ids, outcomes, reasons, missing tables),
and what it asks with the tools: questions, expected and generated SQL, table summaries
and DDL, hints. The reports may contain the questions and the queries of a real schema:
use the advisor with the same care as the reports.

Tests (no DB, no LLM: a model double and fakes): `uv run pytest tests/test_eval_advisor.py`.
