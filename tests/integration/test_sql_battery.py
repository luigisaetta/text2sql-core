"""
Author: L. Saetta
Date last modified: 2026-12-22
License: MIT
Description: The SQL test battery as pytest tests: one test per case of [evaluation] cases_file.

Deselected by default (marker "integration"): run with `uv run pytest -m integration`
from the directory with config.toml and .env (another configuration with T2S_CONFIG). It
calls the LLM and executes the queries.
"""

import tomllib
from pathlib import Path

import pytest
from dotenv import load_dotenv

from text2sql_core.config import EvaluationConfig, Settings, config_path
from text2sql_core.evaluation import OracleQueryRunner, SQLEvaluator, load_cases
from text2sql_core.factory import build

pytestmark = pytest.mark.integration


def _cases():
    """Read the cases of the configured cases file (none if it cannot be found).

    The same file as Settings.load ($T2S_CONFIG, or config.toml), so that the cases match
    the schema of the settings.
    """
    config = config_path()
    data = tomllib.loads(config.read_text(encoding="utf-8")) if config.exists() else {}
    path = Path(EvaluationConfig(**data.get("evaluation", {})).cases_file)
    return load_cases(path).cases if path.exists() else []


@pytest.fixture(scope="module")
def evaluator():
    """Build the evaluator from config.toml and .env; skip if they are not usable."""
    load_dotenv(Path.cwd() / ".env")
    try:
        settings = Settings.load()
    except (OSError, ValueError) as e:
        pytest.skip(f"configuration not usable: {e}")
    t2sql = build(settings)
    config = settings.evaluation
    runner = OracleQueryRunner(t2sql.data_pool, config.max_rows, config.timeout_s)
    yield SQLEvaluator(
        t2sql.generator,
        runner.run,
        config,
        search=t2sql.retriever.search,
        owner=settings.schema_owner,
    )
    t2sql.close()


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case.id)
def test_generated_sql_gives_the_expected_result(evaluator, case):
    """The generated SQL returns the same result as the expected SQL."""
    outcome = evaluator.evaluate(case)
    assert outcome.passed, f"{outcome.reason}\ngenerated:\n{outcome.generated_sql}"
