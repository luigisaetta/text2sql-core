"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests for the command line error handling (no DB, no LLM).
"""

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
