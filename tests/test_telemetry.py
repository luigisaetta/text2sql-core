"""
Author: L. Saetta
Date last modified: 2026-12-26
License: MIT
Description: Tests of the telemetry of the agent: settings, start and no content in the spans.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from locus.hooks.builtin.telemetry import TelemetryHook
from locus.testing import FunctionModel
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode
from text2sql_agent.server import API_KEY_VARIABLE, create_app
from text2sql_agent.telemetry import (
    ENDPOINT_VARIABLE,
    KEY_VARIABLE,
    install_providers,
    start_telemetry,
    telemetry_hook,
    telemetry_unavailable,
    without_content,
)

from text2sql_core.config import TelemetryConfig, agent_config

from .test_agent import ROWS, SQL, FakeText2SQL, scripted_agent, stream_events

ON = TelemetryConfig(enabled=True)


def test_telemetry_settings_are_read_and_checked():
    """[agent.telemetry] is off by default; an empty service name is refused."""
    assert agent_config({}).telemetry == TelemetryConfig(False, "text2sql-agent")
    read = agent_config({"telemetry": {"enabled": True, "service_name": "sales-agent"}})
    assert read.telemetry == TelemetryConfig(True, "sales-agent")
    with pytest.raises(ValueError, match="service_name"):
        agent_config({"telemetry": {"service_name": " "}})


def test_telemetry_says_why_it_is_off(monkeypatch):
    """Off in config.toml, or a missing APM variable: the reason names what to set."""
    monkeypatch.delenv(ENDPOINT_VARIABLE, raising=False)
    monkeypatch.delenv(KEY_VARIABLE, raising=False)
    assert "enabled = false" in telemetry_unavailable(TelemetryConfig())
    assert telemetry_unavailable(ON) == f"set {ENDPOINT_VARIABLE} and {KEY_VARIABLE} in .env"
    monkeypatch.setenv(ENDPOINT_VARIABLE, "https://example.apm-agt.eu-frankfurt-1.oci")
    assert telemetry_unavailable(ON) == f"set {KEY_VARIABLE} in .env"
    monkeypatch.setenv(KEY_VARIABLE, "key")
    assert telemetry_unavailable(ON) is None


def test_a_wrong_setting_leaves_the_agent_running(monkeypatch):
    """A missing key or a bad endpoint turns the telemetry off, with a reason, no error."""
    monkeypatch.delenv(KEY_VARIABLE, raising=False)
    assert start_telemetry(ON)[0] is None
    monkeypatch.setenv(ENDPOINT_VARIABLE, "http://not-https")
    monkeypatch.setenv(KEY_VARIABLE, "key")
    hook, reason = start_telemetry(ON)
    assert hook is None
    assert reason.startswith(ENDPOINT_VARIABLE)
    assert "http://not-https" in reason


def test_the_default_hook_records_no_content():
    """The hook of the agent records no tool arguments, results or messages."""
    hook = telemetry_hook(ON)
    assert isinstance(hook, TelemetryHook)
    assert not (hook._record_arguments or hook._record_results or hook._record_messages)


def test_a_span_loses_its_content_and_keeps_names_times_and_tokens():
    """Content attributes, error messages and event attributes are dropped."""
    span = ReadableSpan(
        name="execute_tool execute_sql",
        attributes={
            "gen_ai.tool.name": "execute_sql",
            "gen_ai.usage.input_tokens": 120,
            "gen_ai.tool.call.arguments": '{"query_id": "q1"}',
            "gen_ai.tool.call.result": "Spain 30",
            "gen_ai.input.messages": "Sales by country?",
            "locus.tool.arg.question": "Sales by country",
            "error.type": "DatabaseError",
        },
        events=[Event("exception", {"exception.message": "ORA-00942 near SELECT ..."})],
        status=Status(StatusCode.ERROR, "ORA-00942 near SELECT country"),
        start_time=1,
        end_time=2,
    )
    clean = without_content(span)
    assert dict(clean.attributes) == {
        "gen_ai.tool.name": "execute_sql",
        "gen_ai.usage.input_tokens": 120,
        "error.type": "DatabaseError",
    }
    assert clean.status.status_code == StatusCode.ERROR
    assert clean.status.description is None
    assert [(event.name, dict(event.attributes or {})) for event in clean.events] == [
        ("exception", {})
    ]
    assert (clean.name, clean.start_time, clean.end_time) == (span.name, 1, 2)


def exported_text(spans) -> str:
    """Return everything a span exporter would send, as one text."""
    parts = []
    for span in spans:
        parts.append(span.name)
        parts.append(json.dumps(dict(span.attributes or {}), default=str))
        parts.append(span.status.description or "")
        for event in span.events:
            parts.append(json.dumps(dict(event.attributes or {}), default=str))
    return "\n".join(parts)


def test_the_traces_of_a_request_carry_no_question_sql_or_answer(monkeypatch):
    """A whole request, even with a hook that records everything, exports no content."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    exporter = InMemorySpanExporter()
    tracer_provider = install_providers(ON, exporter, InMemoryMetricReader())
    hooks = {
        "default": telemetry_hook(ON),
        "records everything": TelemetryHook(
            record_arguments=True, record_results=True, record_messages=True
        ),
    }
    for hook in hooks.values():
        exporter.clear()
        app = create_app(FakeText2SQL(ROWS), FunctionModel(scripted_agent), None, None, hook)
        with TestClient(app) as client:
            stream_events(client, "Sales by country?")
        tracer_provider.force_flush()
        spans = exporter.get_finished_spans()
        names = [span.name for span in spans]
        assert "execute_tool generate_sql" in names
        assert "execute_tool execute_sql" in names
        text = exported_text(spans)
        for content in ("Sales by country", SQL, "Spain sold the most", "Italy"):
            assert content not in text
