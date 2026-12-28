# Possible improvements

Ideas to evaluate, not yet planned. Each one should be measured with the
[SQL test battery](sql-test-battery.md) before and after.

**Source.** The ideas come from a comparison with Pinterest's Text-to-SQL in Querybook, as
summarized by GetDot in
[an article on its blog](https://www.getdot.ai/blog/pinterest-text-to-sql-querybook)
(a third-party write-up of Pinterest's original post of April 2024). The figures quoted below
come from that summary: check them against Pinterest's original post before reusing them.

## What text2sql-core already does

- A summary of each table, stored as a vector, then a vector search followed by an LLM
  rerank (Pinterest's second version).
- Documentation as the main lever: in the summary, Pinterest's search hit rate goes from
  about 40% without the table documentation to about 90% with it. Here the same role is
  played by the database comments and the hints.
- Validation of the SQL (read-only check, `EXPLAIN PLAN`, retries with the error), which
  Pinterest does not have.
- A test battery that measures the table search too, the kind of benchmark Pinterest says
  is missing.

## 1. Find tables through similar past queries

Pinterest embeds, for each table, both what it contains and how it is usually queried
(from historical queries). Here the few-shot examples go only into the prompt of the
generation.

**Idea:** add to the candidates the tables used by the few-shot examples most similar to the
question, found in their SQL with sqlglot (already a dependency).

- Little code, no change to the index.
- Helps exactly where the vector search misses a table that similar questions needed.
- Bounded like `expand_references`: at most a few tables added, and the rerank still decides.

## 2. Values of low-cardinality columns

**Done:** `[index] column_values` (off by default), see
[Values of the code columns](advanced-configuration.md#values-of-the-code-columns). The
notes below are the original idea.

Pinterest puts the possible values of frequently filtered columns in the prompt, which
removed a class of filter errors (`'WEB'` instead of `'web'`). It is the most common error
seen on SH, solved today by hand with the hints.

**Idea:** at indexing time, for columns with few distinct values (e.g. at most 20, from
`ALL_TAB_COL_STATISTICS.NUM_DISTINCT`), read the distinct values and write them in the notes
under the DDL.

- Probably the largest gain in accuracy.
- **Conflicts with a current rule** (AGENTS.md, Security): real data is never stored in the
  index nor put in SQL prompts. It would have to be opt-in, like `--samples`, with a column
  filter (include/exclude), a length cap on the values, and the rule updated by agreement.

## 3. Feedback from the agent UI

Pinterest has no feedback loop and names it as a gap.

**Idea:** a "correct answer" button in the agent UI that saves the question and its SQL as a
candidate few-shot example. A person reviews the candidates before loading them with
`t2sql load-examples`, so wrong examples do not enter the store.

- The accuracy grows with use.
- Needs a place to keep the candidates (a file or a table) and a review step.

## 4. Priority for the most used tables

Pinterest favors frequently used, well documented tables over rarely accessed ones.

**Idea:** a priority per table (e.g. a field in the hints file, or usage statistics) used to
boost the ranking of the search.

- Useful only on large schemas (hundreds of tables).
- Usage statistics need more privileges on the database. A field in the hints is the
  simpler start.

## Not adopted

- **User confirms the tables before the generation** (Pinterest's second version): in a
  conversational agent it adds a step; the user can already ask to use other tables.
