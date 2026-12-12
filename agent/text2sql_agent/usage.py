"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Send the token usage of every agent model call to the stream, for the UI.

The done event of AgentServer does not carry the usage: this hook emits it as a custom
event named "model_usage" after each model call. The event goes only to the stream,
never to the model.
"""

from __future__ import annotations

from typing import Any

from locus.core.events import CustomEvent
from locus.hooks import AfterModelCallEvent, HookProvider
from locus.hooks.provider import HookPriority

USAGE_EVENT = "model_usage"


def usage_fields(usage: Any) -> dict[str, int]:
    """Read input, output and reasoning tokens from the usage of a model response.

    Args:
        usage: The usage of the response: a dict or an object, with the Chat
            Completions names (prompt_tokens) or the Responses names (input_tokens).

    Returns:
        input_tokens, output_tokens and reasoning_tokens; 0 when not reported.
    """
    if usage is None:
        return {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}
    data = usage if isinstance(usage, dict) else getattr(usage, "__dict__", {})
    details = data.get("output_tokens_details") or data.get("completion_tokens_details") or {}
    if not isinstance(details, dict):
        details = getattr(details, "__dict__", {})
    return {
        "input_tokens": int(data.get("input_tokens") or data.get("prompt_tokens") or 0),
        "output_tokens": int(data.get("output_tokens") or data.get("completion_tokens") or 0),
        "reasoning_tokens": int(
            data.get("reasoning_tokens") or details.get("reasoning_tokens") or 0
        ),
    }


class UsageHook(HookProvider):
    """Emit a model_usage custom event after every call of the agent model."""

    @property
    def priority(self) -> int:
        """Run with the observability hooks.

        Returns:
            The Locus priority of observability hooks.
        """
        return HookPriority.OBSERVABILITY_DEFAULT

    async def on_after_model_call(self, event: AfterModelCallEvent) -> None:
        """Emit the tokens of the call that just ended.

        Args:
            event: The hook event, with the model response.
        """
        usage = getattr(event.response, "usage", None)
        event.emit(CustomEvent(name=USAGE_EVENT, data=usage_fields(usage)))
