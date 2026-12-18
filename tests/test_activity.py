"""
Author: L. Saetta
Date last modified: 2026-12-18
License: MIT
Description: Tests of the activity of the agent: the requests recorded in memory and GET /activity.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from locus.testing import FunctionModel
from text2sql_agent.activity import ActivityLog, result_as_dict
from text2sql_agent.server import API_KEY_VARIABLE, create_app

from text2sql_core.config import AgentConfig, agent_config

from .test_agent import ROWS, FakeText2SQL, rewriting_agent, scripted_agent, stream_events


def activity_of(model, monkeypatch, agent=None):
    """Run one turn of a scripted agent and return the requests of GET /activity."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    app = create_app(FakeText2SQL(ROWS, agent=agent), FunctionModel(model))
    with TestClient(app) as client:
        stream_events(client, "Sales by country?")
        return client.get("/activity").json()


def test_a_request_records_its_query_and_tokens(monkeypatch):
    """One turn gives one request with the question, the query, the rows and the tokens."""
    body = activity_of(scripted_agent, monkeypatch)
    assert body["enabled"] is True
    [request] = body["requests"]
    assert request["question"] == "Sales by country?"
    assert request["status"] == "done"
    assert request["answer"] == "Spain sold the most."
    assert request["thread_id"].endswith("t1")
    assert request["agent_tokens"]["calls"] == 3  # generate, execute, answer
    [query] = request["queries"]
    assert query["question"] == "Sales by country"  # as the agent wrote it
    assert query["executed"] is True
    assert query["row_count"] == 3
    assert "rows" not in query  # never the rows of the result
    assert request["sql_tokens"] == {
        "calls": 2,
        "input_tokens": 1000,
        "output_tokens": 200,
        "reasoning_tokens": 50,
    }
    assert request["requeried"] is False
    assert request["corrected"] is False
    assert request["no_tools"] is False


def test_a_second_query_marks_the_request_as_requeried(monkeypatch):
    """When the agent generates the query again, the request has both and is requeried."""
    [request] = activity_of(rewriting_agent, monkeypatch)["requests"]
    assert [query["question"] for query in request["queries"]] == [
        "Sales by country, take 0",
        "Sales by country, take 2",
    ]
    assert all(query["executed"] for query in request["queries"])
    assert request["requeried"] is True
    assert request["sql_tokens"]["input_tokens"] == 2000


def test_activity_can_be_turned_off(monkeypatch):
    """With activity_size = 0 nothing is recorded and /info says so."""
    off = AgentConfig(model_chars=30, activity_size=0)
    assert activity_of(scripted_agent, monkeypatch, agent=off) == {
        "enabled": False,
        "requests": [],
    }
    app = create_app(FakeText2SQL(ROWS, agent=off), FunctionModel(scripted_agent))
    with TestClient(app) as client:
        assert client.get("/info").json()["activity"] is False


def test_activity_needs_the_key(monkeypatch):
    """With LOCUS_SERVER_API_KEY set, /activity needs the bearer key."""
    monkeypatch.setenv(API_KEY_VARIABLE, "secret-for-tests")
    app = create_app(FakeText2SQL(ROWS), FunctionModel(scripted_agent))
    with TestClient(app) as client:
        assert client.get("/activity").status_code == 401
        headers = {"Authorization": "Bearer secret-for-tests"}
        assert client.get("/activity", headers=headers).status_code == 200


def test_the_log_drops_the_oldest_requests():
    """Beyond max_requests the oldest request is dropped; the newest comes first."""
    log = ActivityLog(max_requests=2)
    for run_id in ("a", "b", "c"):
        log.start(run_id, f"question {run_id}")
    assert [request["id"] for request in log.requests()] == ["c", "b"]


def test_a_corrected_query_and_a_failed_execution_are_recorded():
    """attempts > 1 marks the request as corrected; a failed execute_sql keeps its error."""
    log = ActivityLog()
    log.start("r", "Sales?")
    generated = {"query_id": "q1", "valid": True, "sql": "SELECT 1", "attempts": 2}
    log.add_tool_call("r", "generate_sql", {"question": "Sales"}, json.dumps(generated), None)
    log.add_tool_call("r", "execute_sql", {"query_id": "q1"}, None, "ORA-01013: timeout")
    log.finish("r", False, "")
    [request] = log.requests()
    assert request["corrected"] is True
    assert request["status"] == "error"
    assert request["queries"][0]["executed"] is False
    assert request["queries"][0]["execute_error"] == "ORA-01013: timeout"
    assert request["tool_errors"] == ["execute_sql: ORA-01013: timeout"]


def test_events_of_an_unknown_run_are_ignored():
    """A tool call of a run that was dropped (or never started) changes nothing."""
    log = ActivityLog()
    log.add_tool_call("missing", "describe_tables", {}, {}, None)
    log.finish("missing", True, "answer")
    assert log.requests() == []


def test_result_as_dict_reads_a_dict_or_its_json():
    """A tool result is read whether it comes as a dict or as JSON text."""
    assert result_as_dict({"a": 1}) == {"a": 1}
    assert result_as_dict('{"a": 1}') == {"a": 1}
    assert result_as_dict("not json") == {}
    assert result_as_dict("[1, 2]") == {}
    assert result_as_dict(None) == {}


def test_negative_activity_size_is_rejected():
    """[agent] activity_size must be 0 or more."""
    assert agent_config({"activity_size": 0}).activity_size == 0
    with pytest.raises(ValueError, match="activity_size"):
        agent_config({"activity_size": -1})
    assert replace(AgentConfig(), activity_size=10).activity_size == 10
