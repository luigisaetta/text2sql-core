"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests for the command line error handling (no DB, no LLM).
"""

from types import SimpleNamespace

import oracledb

from text2sql_core import cli
from text2sql_core.cli import main
from text2sql_core.config import ENV_VARIABLES


def test_missing_config_file(tmp_path, capsys):
    """A missing configuration file gives exit code 2 and a clear message."""
    assert main(["--config", str(tmp_path / "missing.toml"), "schema", "x"]) == 2
    assert "Configuration error" in capsys.readouterr().err


def test_incomplete_config(tmp_path, capsys, monkeypatch):
    """Missing required settings are listed, without a traceback."""
    config = tmp_path / "config.toml"
    config.write_text("[retrieval]\nmax_tables = 4\n", encoding="utf-8")
    for name in ("T2S_DATA_DB_USER", "T2S_DATA_DB_PASSWORD", "T2S_DATA_DB_DSN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)  # no .env picked up from the project
    assert main(["--config", str(config), "schema", "x"]) == 2
    error = capsys.readouterr().err
    assert "T2S_DATA_DB_USER" in error and "T2S_DATA_DB_PASSWORD" in error


def test_preflight_offline_reports_every_problem(tmp_path, capsys, monkeypatch):
    """The preflight runs before loading the settings and lists each problem."""
    config = tmp_path / "config.toml"
    config.write_text('[provider]\nname = "openai"\n[llm]\nmodel = "m"\n', encoding="utf-8")
    for name in ENV_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    assert main(["--config", str(config), "preflight", "--offline"]) == 1
    output = capsys.readouterr().out
    assert "✔ [llm] model: m" in output
    assert "✘ [embeddings] model: missing" in output
    assert "✘ T2S_DATA_DB_USER: missing" in output


def test_runtime_error_is_one_message_without_traceback(tmp_path, capsys, monkeypatch):
    """A database error while running a command gives exit code 3 and a hint, no traceback."""
    config = tmp_path / "config.toml"
    config.write_text(
        '[provider]\nname = "openai"\nauth = "api_key"\n'
        '[llm]\nmodel = "m"\n[embeddings]\nmodel = "e"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    for name, value in (
        ("T2S_DATA_DB_USER", "reader"),
        ("T2S_DATA_DB_PASSWORD", "secret"),
        ("T2S_DATA_DB_DSN", "db_high"),
        ("T2S_API_KEY", "key"),
    ):
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("T2S_STORE_DB_USER", raising=False)

    def failing_build(settings):
        """Fail as a wrong password does."""
        detail = SimpleNamespace(full_code="ORA-01017", message="ORA-01017: invalid credential")
        raise oracledb.DatabaseError(detail)

    monkeypatch.setattr(cli, "build", failing_build)
    assert main(["--config", str(config), "init-store"]) == 3
    error = capsys.readouterr().err
    assert "Database error: ORA-01017: invalid credential" in error
    assert "hint: wrong user or password" in error
    assert "Traceback" not in error and "-v" in error


def test_eval_report_option():
    """--report alone asks for the default name; with a value it is the file."""
    parser = cli.build_parser()
    assert parser.parse_args(["eval"]).report is None
    assert parser.parse_args(["eval", "--report"]).report == ""
    assert parser.parse_args(["eval", "--report", "run.json"]).report == "run.json"
