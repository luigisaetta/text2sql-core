"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: SQL test battery: compare the result of the generated SQL with the expected one.

The same question can be answered by different queries, so the two queries are not compared
as text: both are executed (read-only user, read-only check, row limit, timeout) and their
results are compared. Column names, column order and extra columns in the generated result
do not matter; row order matters only for the cases marked "ordered".
This is the only place where generated SQL is executed.

The retrieval is measured too, without affecting the outcome: the tables of the expected
SQL are the needed ones; the battery reports where they rank in the search (before the
rerank) and whether they reached the prompt of the generation.

A run can be saved as a JSON report (t2sql eval --report): settings, summary and every case,
to compare runs. No connection details or secrets are written.
"""

from __future__ import annotations

import datetime
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import oracledb
import sqlglot
from sqlglot import exp

from . import __version__
from .config import EvaluationConfig, Settings, safe_identifier
from .generator import SQLGenerator
from .indexer import Progress, format_duration
from .models import TokenUsage
from .sql_guard import check_read_only

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SQLCase:
    """One test of the battery: a question and a query that answers it correctly."""

    id: str
    question: str
    sql: str
    # True when the question asks for a ranking, so the row order is part of the answer
    ordered: bool = False


@dataclass(frozen=True)
class CaseFile:
    """The content of a cases file: the schema it is written for and its cases."""

    schema_owner: str
    cases: list[SQLCase]


@dataclass(frozen=True)
class QueryResult:
    """Columns and rows returned by a query."""

    columns: list[str]
    rows: list[tuple]


@dataclass(frozen=True)
class RetrievalCheck:
    """Where the tables needed by a case (those of its expected SQL) were found."""

    needed: list[str]
    # 1-based position in the search ranking, None if not among the hits
    ranks: dict[str, int | None]
    # needed tables that reached the prompt of the generation
    in_prompt: list[str]
    # number of tables returned by the search
    hits: int

    @property
    def worst_rank(self) -> int | None:
        """The worst position of a needed table found by the search.

        Returns:
            The position, or None if no needed table was found.
        """
        found = [rank for rank in self.ranks.values() if rank is not None]
        return max(found, default=None)

    @property
    def not_found(self) -> list[str]:
        """Needed tables that the search did not return.

        Returns:
            The table names.
        """
        return [name for name in self.needed if self.ranks.get(name) is None]

    @property
    def missing(self) -> list[str]:
        """Needed tables that did not reach the prompt of the generation.

        Returns:
            The table names.
        """
        return [name for name in self.needed if name not in self.in_prompt]

    def describe(self, passed: bool) -> str:
        """Describe the check in a few words, for the progress line.

        It says where each needed table is in the search hits (#1 = most similar) and how
        many reached the prompt. A passed case can do without a needed table: with another
        correct query (a date range instead of a join with the calendar), or with a shortcut
        that holds only for this data (a date computed from a surrogate key). The line names
        it, so that the answer can be checked.

        Args:
            passed: Whether the case passed.

        Returns:
            e.g. "search: SALES #1, TIMES #4 of 9 hits · prompt 1/2 (passed without TIMES)".
        """
        positions = []
        for name in self.needed:
            rank = self.ranks.get(name)
            positions.append(f"{name} #{rank}" if rank else f"{name} not found")
        text = f"search: {', '.join(positions)} of {self.hits} hits"
        text += f" · prompt {len(self.in_prompt)}/{len(self.needed)}"
        if self.missing:
            names = ", ".join(self.missing)
            text += f" (passed without {names})" if passed else f" (missing {names})"
        return text


@dataclass
class CaseOutcome:
    """The outcome of one case."""

    case: SQLCase
    passed: bool
    reason: str
    generated_sql: str | None = None
    elapsed_s: float = 0.0
    retrieval: RetrievalCheck | None = None
    # LLM tokens used to generate the SQL of the case (rerank and attempts)
    usage: TokenUsage = field(default_factory=TokenUsage)
    # generation attempts (0: not generated) and the tables given to the LLM
    attempts: int = 0
    prompt_tables: list[str] = field(default_factory=list)


@dataclass
class EvaluationReport:
    """The outcomes of a run of the battery."""

    outcomes: list[CaseOutcome] = field(default_factory=list)
    elapsed_s: float = 0.0

    @property
    def usage(self) -> TokenUsage:
        """LLM tokens of all the cases.

        Returns:
            The total usage.
        """
        total = TokenUsage()
        for outcome in self.outcomes:
            total.add(outcome.usage)
        return total

    @property
    def passed(self) -> int:
        """Number of cases passed.

        Returns:
            The count.
        """
        return sum(1 for outcome in self.outcomes if outcome.passed)

    def __str__(self) -> str:
        """Summarize the run on one line.

        Returns:
            Passed cases, total and percentage.
        """
        total = len(self.outcomes)
        percent = round(100 * self.passed / total) if total else 0
        return f"passed {self.passed}/{total} ({percent}%)"


def load_cases(path: str | Path) -> CaseFile:
    """Load a cases file.

    File format:
        {"schema_owner": "SH",
         "cases": [{"id": "...", "question": "...", "sql": "...", "ordered": false}]}

    Args:
        path: The JSON file.

    Returns:
        The schema owner and the cases.

    Raises:
        ValueError: If a case misses a field or two cases have the same id.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = []
    for number, item in enumerate(data.get("cases", []), start=1):
        missing = [key for key in ("id", "question", "sql") if not item.get(key)]
        if missing:
            raise ValueError(f"case {number} of {path}: missing {', '.join(missing)}")
        cases.append(SQLCase(item["id"], item["question"], item["sql"], item.get("ordered", False)))
    ids = Counter(case.id for case in cases)
    duplicated = sorted(case_id for case_id, count in ids.items() if count > 1)
    if duplicated:
        raise ValueError(f"{path}: duplicated case ids {', '.join(duplicated)}")
    return CaseFile(safe_identifier(data.get("schema_owner", "")), cases)


class OracleQueryRunner:
    """Execute a read-only query on the data DB, with a row limit and a timeout."""

    def __init__(self, pool: oracledb.ConnectionPool, max_rows: int, timeout_s: int):
        """Create the runner.

        Args:
            pool: Pool of the read-only data DB user.
            max_rows: Queries returning more rows than this fail.
            timeout_s: Maximum time of a query, in seconds.
        """
        self.pool = pool
        self.max_rows = max_rows
        self.timeout_s = timeout_s

    def run(self, sql: str) -> QueryResult:
        """Execute the query and fetch its rows.

        Args:
            sql: The query; it must pass the read-only check.

        Returns:
            Columns and rows.

        Raises:
            UnsafeSQLError: If the SQL is not a single read-only query.
            ValueError: If the query returns more than max_rows rows.
            oracledb.DatabaseError: If the query fails or takes too long.
        """
        check_read_only(sql)
        with self.pool.acquire() as conn:
            conn.call_timeout = self.timeout_s * 1000
            with conn.cursor() as cur:
                cur.execute(sql)
                columns = [description[0] for description in cur.description]
                rows = cur.fetchmany(self.max_rows + 1)
            conn.rollback()
        if len(rows) > self.max_rows:
            raise ValueError(f"more than {self.max_rows} rows (raise [evaluation] max_rows)")
        return QueryResult(columns, rows)


def tables_in_sql(sql: str, owner: str) -> list[str]:
    """List the tables of a schema that a query reads.

    Tables of other schemas, the names of WITH subqueries and DUAL are left out.

    Args:
        sql: The query.
        owner: The schema owner; unqualified tables are taken as its tables.

    Returns:
        Table names in upper case, sorted; empty if sqlglot cannot parse the query.
    """
    try:
        statement = sqlglot.parse_one(sql, read="oracle")
    except sqlglot.errors.ParseError:
        return []
    subqueries = {cte.alias.upper() for cte in statement.find_all(exp.CTE)}
    names = set()
    for table in statement.find_all(exp.Table):
        name = table.name.upper()
        schema = table.db.upper()
        # DUAL is a dummy table of every Oracle database, never one of the schema
        if name and name != "DUAL" and name not in subqueries and schema in ("", owner.upper()):
            names.add(name)
    return sorted(names)


def check_retrieval(
    needed: list[str], ranking: list[tuple[str, float]], prompt_tables: list[str]
) -> RetrievalCheck:
    """Compare the needed tables with the search ranking and with the prompt tables.

    Args:
        needed: Tables of the expected SQL.
        ranking: (table, score) of the search, best first.
        prompt_tables: Tables given to the generation.

    Returns:
        The check.
    """
    positions = {name: position for position, (name, _) in enumerate(ranking, start=1)}
    ranks = {name: positions.get(name) for name in needed}
    in_prompt = [name for name in needed if name in prompt_tables]
    return RetrievalCheck(needed, ranks, in_prompt, len(ranking))


def normalize_value(value: object, decimals: int) -> object:
    """Make equal values compare equal, whatever query produced them.

    Numbers are rounded (a SUM or an AVG can differ in the last digits), strings lose
    the trailing blanks of CHAR columns, and a date at midnight equals the same DATE.

    Args:
        value: A value from a row.
        decimals: Decimal places kept for numbers.

    Returns:
        The normalized value.
    """
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float, Decimal)):
        return round(float(value), decimals)
    if isinstance(value, str):
        return value.rstrip()
    if isinstance(value, datetime.datetime) and value.time() == datetime.time(0):
        return value.date()
    return value


def compare_results(
    expected: QueryResult, actual: QueryResult, ordered: bool, decimals: int
) -> str | None:
    """Compare the result of the generated query with the expected one.

    Each expected column must match a different column of the generated result with the
    same values (names and position do not matter, extra columns are allowed); then the
    rows, reduced to those columns, must be the same (in the same order if ordered).

    Args:
        expected: Result of the expected query.
        actual: Result of the generated query.
        ordered: Compare the row order too.
        decimals: Decimal places kept for numbers.

    Returns:
        None if the results match, otherwise the reason why not.
    """
    if len(actual.rows) != len(expected.rows):
        return f"expected {_rows(len(expected.rows))}, got {len(actual.rows)}"
    if not expected.rows:
        return None  # both empty
    expected_rows = _normalize_rows(expected.rows, decimals)
    actual_rows = _normalize_rows(actual.rows, decimals)

    mapping, unmatched = _match_columns(expected_rows, actual_rows)
    if unmatched is not None:
        name = expected.columns[unmatched]
        return f"no column of the generated result has the values of {name}"
    projected = [tuple(row[index] for index in mapping) for row in actual_rows]
    if ordered:
        if projected != expected_rows:
            return "same rows, but in a different order"
    elif Counter(projected) != Counter(expected_rows):
        return "the columns have the same values, but they are combined in different rows"
    return None


def _normalize_rows(rows: list[tuple], decimals: int) -> list[tuple]:
    """Normalize every value of the rows.

    Args:
        rows: The rows.
        decimals: Decimal places kept for numbers.

    Returns:
        The normalized rows.
    """
    return [tuple(normalize_value(value, decimals) for value in row) for row in rows]


def _match_columns(
    expected_rows: list[tuple], actual_rows: list[tuple]
) -> tuple[list[int], int | None]:
    """Find, for each expected column, a column of the generated result with the same values.

    Args:
        expected_rows: Normalized expected rows (at least one).
        actual_rows: Normalized generated rows, as many as the expected ones.

    Returns:
        The index of the matching generated column for each expected column, and the
        index of the first expected column without a match (None if all match).
    """
    n_actual = len(actual_rows[0])
    actual_values = [Counter(row[i] for row in actual_rows) for i in range(n_actual)]
    mapping: list[int] = []
    for column in range(len(expected_rows[0])):
        values = Counter(row[column] for row in expected_rows)
        match = next(
            (i for i in range(n_actual) if i not in mapping and actual_values[i] == values),
            None,
        )
        if match is None:
            return mapping, column
        mapping.append(match)
    return mapping, None


class SQLEvaluator:
    """Run the battery: generate the SQL of each case and compare the two results."""

    def __init__(
        self,
        generator: SQLGenerator,
        run_query: Callable[[str], QueryResult],
        config: EvaluationConfig,
        search: Callable[[str], list[tuple[str, float]]] | None = None,
        owner: str = "",
    ):
        """Create the evaluator.

        Args:
            generator: Generates the SQL of a question.
            run_query: Executes a read-only query (e.g. OracleQueryRunner.run).
            config: Comparison settings.
            search: The search step of the retriever (SchemaRetriever.search), to measure
                the retrieval; None skips it.
            owner: Schema owner, to find the needed tables in the expected SQL.
        """
        self.generator = generator
        self.run_query = run_query
        self.config = config
        self.search = search
        self.owner = owner

    def evaluate(self, case: SQLCase) -> CaseOutcome:
        """Evaluate one case.

        Args:
            case: The case.

        Returns:
            Whether the generated SQL gives the expected result, and why not.
        """
        start = time.perf_counter()
        try:
            expected = self.run_query(case.sql)
        except Exception as e:  # a broken case must not stop the battery
            return CaseOutcome(case, False, f"the expected SQL fails: {_first_line(e)}")

        result = self.generator.generate(case.question)
        outcome = CaseOutcome(
            case,
            False,
            "",
            result.sql,
            usage=result.usage,
            attempts=result.attempts,
            prompt_tables=result.tables,
        )
        if not result.valid:
            outcome.reason = f"no valid SQL after {result.attempts} attempts: {result.error}"
        else:
            try:
                actual = self.run_query(result.sql)
                difference = compare_results(expected, actual, case.ordered, self.config.decimals)
                outcome.passed = difference is None
                outcome.reason = difference or f"same result ({_rows(len(expected.rows))})"
            except Exception as e:
                outcome.reason = f"the generated SQL fails: {_first_line(e)}"
        outcome.retrieval = self._check_retrieval(case, result.tables)
        outcome.elapsed_s = time.perf_counter() - start
        return outcome

    def _check_retrieval(self, case: SQLCase, prompt_tables: list[str]) -> RetrievalCheck | None:
        """Measure the retrieval of a case; it never changes the outcome.

        Args:
            case: The case.
            prompt_tables: Tables given to the generation.

        Returns:
            The check, or None without a search or if the needed tables are unknown.
        """
        if self.search is None:
            return None
        needed = tables_in_sql(case.sql, self.owner)
        if not needed:
            return None
        try:
            ranking = self.search(case.question)
        except Exception as e:  # the metric is optional: keep the outcome
            log.warning("Search failed for %s: %s", case.id, _first_line(e))
            return None
        return check_retrieval(needed, ranking, prompt_tables)

    def run(self, cases: list[SQLCase], progress: Progress | None = None) -> EvaluationReport:
        """Evaluate all the cases, one progress line each.

        Args:
            cases: The cases.
            progress: Receives a line for each case; None is silent.

        Returns:
            The report.
        """
        start = time.perf_counter()
        report = EvaluationReport()
        width = min(30, max((len(case.id) for case in cases), default=0))
        for position, case in enumerate(cases, start=1):
            outcome = self.evaluate(case)
            report.outcomes.append(outcome)
            if progress:
                symbol = "✔" if outcome.passed else "✘"
                counter = f"[{position}/{len(cases)}]".ljust(len(f"[{len(cases)}/{len(cases)}]"))
                retrieval = ""
                if outcome.retrieval:
                    retrieval = " · " + outcome.retrieval.describe(outcome.passed)
                details = format_duration(outcome.elapsed_s)
                if outcome.usage.calls:
                    details += f", {outcome.usage.total_tokens / 1000:.1f}k tokens"
                progress(
                    f"{counter} {case.id:<{width}} {symbol} {outcome.reason}{retrieval} ({details})"
                )
        report.elapsed_s = time.perf_counter() - start
        return report


REPORTS_DIR = Path("eval-reports")


def report_as_dict(
    report: EvaluationReport, settings: Settings, cases_file: Path, only: str | None
) -> dict:
    """Describe a run as plain data, to be saved as JSON.

    Only models and tuning parameters are written: no DB connections, no OCI compartment,
    no secrets.

    Args:
        report: The outcomes of the run.
        settings: The settings of the run.
        cases_file: The cases file.
        only: The id filter, or None.

    Returns:
        created, version, cases_file, only, schema_owner, settings, summary and cases.
    """
    return {
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "version": __version__,
        "cases_file": str(cases_file),
        "only": only,
        "schema_owner": settings.schema_owner,
        "settings": _settings_as_dict(settings),
        "summary": _summary_as_dict(report),
        "cases": [_outcome_as_dict(outcome) for outcome in report.outcomes],
    }


def _settings_as_dict(settings: Settings) -> dict:
    """Keep the settings that change the results: provider, models, index, tuning.

    The index settings are those of config.toml at the time of the run: they describe
    the index only if it was built with the same configuration.

    Args:
        settings: The settings.

    Returns:
        provider, llm, embeddings, index, retrieval, generation and evaluation.
    """
    provider = settings.provider
    return {
        "provider": {"name": provider.name, "auth": provider.auth, "region": provider.region},
        "llm": asdict(settings.llm),
        "embeddings": asdict(settings.embeddings),
        "index": {
            "views": settings.index_views,
            "column_values": settings.column_values,
            "max_values": settings.max_values,
            "values_exclude": settings.values_exclude,
        },
        "retrieval": asdict(settings.retrieval),
        "generation": asdict(settings.generation),
        "evaluation": asdict(settings.evaluation),
    }


def passed_without_needed(report: EvaluationReport) -> list[str]:
    """Find the passed cases whose prompt lacked a table of the expected SQL.

    The answer may be another correct query, or a shortcut that holds only for this data:
    such cases make the accuracy look better than the retrieval is.

    Args:
        report: The outcomes of the run.

    Returns:
        The case ids, in the order of the run.
    """
    return [
        outcome.case.id
        for outcome in report.outcomes
        if outcome.passed and outcome.retrieval and outcome.retrieval.missing
    ]


def _summary_as_dict(report: EvaluationReport) -> dict:
    """Totals of the run, as in the summary box.

    Args:
        report: The outcomes of the run.

    Returns:
        cases, passed, failed, accuracy, time, tokens, retrieval totals, the ids of the cases
        passed without a needed table and the failed ids.
    """
    total = len(report.outcomes)
    checks = [outcome.retrieval for outcome in report.outcomes if outcome.retrieval]
    return {
        "cases": total,
        "passed": report.passed,
        "failed": total - report.passed,
        "accuracy_pct": round(100 * report.passed / total, 1) if total else 0.0,
        "elapsed_s": round(report.elapsed_s, 1),
        "usage": asdict(report.usage),
        "needed_tables": sum(len(check.needed) for check in checks),
        "needed_in_prompt": sum(len(check.in_prompt) for check in checks),
        "needed_not_in_search": sum(len(check.not_found) for check in checks),
        "passed_without_needed_ids": passed_without_needed(report),
        "failed_ids": [outcome.case.id for outcome in report.outcomes if not outcome.passed],
    }


def _outcome_as_dict(outcome: CaseOutcome) -> dict:
    """Describe one case of the run.

    Args:
        outcome: The outcome of the case.

    Returns:
        The case, its outcome, the generated SQL, tokens and retrieval.
    """
    retrieval = None
    if outcome.retrieval:
        check = outcome.retrieval
        retrieval = {
            "needed": check.needed,
            "ranks": check.ranks,
            "in_prompt": check.in_prompt,
            "hits": check.hits,
        }
    return {
        "id": outcome.case.id,
        "question": outcome.case.question,
        "passed": outcome.passed,
        "reason": outcome.reason,
        "expected_sql": outcome.case.sql,
        "generated_sql": outcome.generated_sql,
        "attempts": outcome.attempts,
        "prompt_tables": outcome.prompt_tables,
        "elapsed_s": round(outcome.elapsed_s, 1),
        "usage": asdict(outcome.usage),
        "retrieval": retrieval,
    }


def default_report_path(settings: Settings, cases_file: Path) -> Path:
    """Name a report after the time, the LLM and the cases file.

    Args:
        settings: The settings (the LLM model).
        cases_file: The cases file.

    Returns:
        e.g. eval-reports/20261212-153000-openai.gpt-6.1-sol-sql_cases_sh_ita.json
    """
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    model = re.sub(r"[^A-Za-z0-9._-]", "-", settings.llm.model)
    return REPORTS_DIR / f"{stamp}-{model}-{cases_file.stem}.json"


def write_report(path: Path, data: dict) -> None:
    """Write a report as JSON, creating its directory.

    Args:
        path: The file.
        data: The report (see report_as_dict).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False, default=str)
    path.write_text(text + "\n", encoding="utf-8")


def _rows(count: int) -> str:
    """Say a number of rows in English.

    Args:
        count: The number of rows.

    Returns:
        "1 row" or "<count> rows".
    """
    return "1 row" if count == 1 else f"{count} rows"


def _first_line(error: Exception) -> str:
    """Keep the first line of an error message (Oracle adds a help link below).

    Args:
        error: The error.

    Returns:
        The first line.
    """
    text = str(error).strip()
    return text.splitlines()[0] if text else type(error).__name__
