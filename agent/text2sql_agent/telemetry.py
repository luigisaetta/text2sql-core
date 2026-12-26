"""
Author: L. Saetta
Date last modified: 2026-12-26
License: MIT
Description: Traces and metrics of the agent to OCI APM, without the content of the requests.

With [agent.telemetry] enabled, the TelemetryHook of Locus turns each request into an
OpenTelemetry trace (a span per model call and per tool call, with the tool names, the
times and the tokens) and the OCI APM exporter of Locus sends it to the domain named by
OCI_APM_DATA_UPLOAD_ENDPOINT, with OCI_APM_PRIVATE_DATA_KEY (both in .env).

Privacy: only names, times, token counts and error types leave the server. The hook
records no tool arguments, tool results or messages; on top of that, every span goes
through without_content() before the export, which drops the content attributes and the
error messages (a database error can quote a part of the SQL).
"""

from __future__ import annotations

import logging
import os
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Status

from text2sql_core.config import TelemetryConfig

logger = logging.getLogger(__name__)

ENDPOINT_VARIABLE = "OCI_APM_DATA_UPLOAD_ENDPOINT"
KEY_VARIABLE = "OCI_APM_PRIVATE_DATA_KEY"

# attributes that can carry a question, a SQL, a result or an answer
CONTENT_ATTRIBUTES = {
    "gen_ai.input.messages",
    "gen_ai.output.messages",
    "gen_ai.system_instructions",
    "gen_ai.tool.call.arguments",
    "gen_ai.tool.call.result",
    "locus.error",
    "locus.result_preview",
}
CONTENT_PREFIXES = ("locus.tool.arg.",)


def is_content(key: str) -> bool:
    """Tell whether a span attribute can carry the content of a request.

    Args:
        key: The attribute name.

    Returns:
        True for the messages, the tool arguments and results and the error texts.
    """
    return key in CONTENT_ATTRIBUTES or key.startswith(CONTENT_PREFIXES)


def without_content(span: ReadableSpan) -> ReadableSpan:
    """Return a copy of a finished span without the content of the request.

    Kept: the name, the times, the parent, the status code and the other attributes
    (tool names, models, tokens, error types). Dropped: the content attributes, the
    description of the status (an error message) and the attributes of the events
    (e.g. an exception message).

    Args:
        span: A finished span.

    Returns:
        The span to export.
    """
    attributes = {
        key: value for key, value in (span.attributes or {}).items() if not is_content(key)
    }
    events = [Event(event.name, timestamp=event.timestamp) for event in span.events]
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=attributes,
        events=events,
        links=span.links,
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class ContentFreeExporter(SpanExporter):
    """A span exporter that sends the spans of another one without their content."""

    def __init__(self, exporter: SpanExporter):
        """Wrap an exporter.

        Args:
            exporter: The exporter that sends the spans, e.g. to OCI APM.
        """
        self.exporter = exporter

    def export(self, spans) -> SpanExportResult:
        """Export the spans without their content.

        Args:
            spans: The finished spans.

        Returns:
            The result of the wrapped exporter.
        """
        return self.exporter.export([without_content(span) for span in spans])

    def shutdown(self) -> None:
        """Shut the wrapped exporter down."""
        self.exporter.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        """Send what the wrapped exporter still holds.

        Args:
            timeout_millis: The longest wait.

        Returns:
            Whether the flush finished in time.
        """
        return self.exporter.force_flush(timeout_millis)


def telemetry_unavailable(config: TelemetryConfig) -> str | None:
    """Say why the telemetry is off, if it is.

    Args:
        config: The [agent.telemetry] settings.

    Returns:
        The reason, or None when the telemetry can start.
    """
    if not config.enabled:
        return "off in config.toml ([agent.telemetry] enabled = false)"
    missing = [name for name in (ENDPOINT_VARIABLE, KEY_VARIABLE) if not os.environ.get(name)]
    if missing:
        return f"set {' and '.join(missing)} in .env"
    return None


def install_providers(
    config: TelemetryConfig, span_exporter: SpanExporter, metric_reader: Any
) -> TracerProvider:
    """Set the global OpenTelemetry providers: spans without content, and the metrics.

    Args:
        config: The [agent.telemetry] settings (the service name).
        span_exporter: Where the spans go, e.g. the OCI APM span exporter.
        metric_reader: The reader that exports the metrics.

    Returns:
        The tracer provider, to flush it or shut it down.
    """
    resource = Resource.create({"service.name": config.service_name})
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(ContentFreeExporter(span_exporter)))
    trace.set_tracer_provider(tracer_provider)
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[metric_reader]))
    return tracer_provider


def telemetry_hook(config: TelemetryConfig) -> Any:
    """Create the Locus hook that records each request as a trace, without its content.

    Args:
        config: The [agent.telemetry] settings.

    Returns:
        The TelemetryHook, to add to the hooks of the agent.
    """
    from locus.hooks.builtin.telemetry import TelemetryHook  # noqa: PLC0415

    return TelemetryHook(
        service_name=config.service_name,
        agent_name="text2sql-agent",
        record_arguments=False,
        record_results=False,
        record_messages=False,
    )


def start_telemetry(config: TelemetryConfig) -> tuple[Any, str | None]:
    """Start the export to OCI APM when the telemetry is enabled and configured.

    A missing or wrong setting does not stop the agent: the telemetry stays off and the
    reason is logged and shown in the Settings page.

    Args:
        config: The [agent.telemetry] settings.

    Returns:
        The TelemetryHook, or None and the reason why the telemetry is off.
    """
    reason = telemetry_unavailable(config)
    if reason is None:
        from locus.observability.exporters import oci_apm  # noqa: PLC0415

        try:
            apm = oci_apm(os.environ[ENDPOINT_VARIABLE], os.environ[KEY_VARIABLE])
        except ValueError as error:
            reason = f"{ENDPOINT_VARIABLE}: {error}"
        else:
            install_providers(config, apm.span_exporter(), apm.metric_reader())
            logger.info("telemetry on: traces to OCI APM as %s", config.service_name)
            return telemetry_hook(config), None
    if config.enabled:
        logger.warning("telemetry is off: %s", reason)
    return None, reason
