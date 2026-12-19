"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: The advisor agent: Locus Agent with the eval-diagnosis skill and a typed answer.

The answer is parsed into Advice (Locus output_schema), so the console summary and the
Markdown report are written from the same data.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from locus import Agent
from pydantic import BaseModel, Field

from text2sql_core.prompts import ADVISOR_SYSTEM

from .reports import Digest, digest_text

SKILLS_DIR = Path(__file__).resolve().parent / "skills"
LANGUAGES = {"en": "English", "it": "Italian"}
# enough for the skill, a few tools per problem case and the answer
MAX_ITERATIONS = 40


class Action(BaseModel):
    """One suggested action, with its evidence and a ready-to-apply proposal."""

    priority: int = Field(description="1 = do it first")
    title: str = Field(description="What to do, in a few words")
    area: str = Field(
        description="One of: cases, hints, retrieval settings, retrieval code, generation, "
        "indexing, evaluation, model"
    )
    cases: list[str] = Field(description="Ids of the cases it fixes")
    tables: list[str] = Field(description="Tables involved")
    evidence: str = Field(description="What the reports and the index show")
    cause: str = Field(description="Why the cases fail")
    proposal: str = Field(
        description="The change, ready to apply (hint JSON, config.toml lines, new wording), "
        "in Markdown: lists with '-', JSON, TOML and commands in fenced code blocks"
    )
    check: str = Field(
        description="The commands to measure the effect, in a fenced bash code block, "
        "with the cases file paths as in the digest"
    )
    expected_effect: str = Field(description="What should improve, and the token impact")
    cost: str = Field(description="low, medium or high")


class Advice(BaseModel):
    """The answer of the advisor."""

    overview: str = Field(description="The state of the runs in 2-4 sentences")
    actions: list[Action] = Field(description="The actions, priority 1 first")
    rejected: list[str] = Field(description="Ideas considered and not recommended, with why")


class PromptedJSONModel:
    """Wrap a Locus model so that the answer is checked against the schema by prompt only.

    When the answer does not match Advice, Locus asks the model to repair it and passes
    response_format. The OCI Responses provider of Locus 6.9 sends it at the top level of
    the request, which the API refuses (400: it wants text.format). Without the parameter
    Locus repairs the answer with the schema in the prompt, which works on every model.
    """

    supports_structured_output = False

    def __init__(self, model: Any):
        """Wrap a model.

        Args:
            model: The Locus model.
        """
        self._model = model

    async def complete(self, *args: Any, **kwargs: Any) -> Any:
        """Call the wrapped model without response_format.

        Args:
            *args: Positional arguments of the model call.
            **kwargs: Keyword arguments of the model call; response_format is dropped.

        Returns:
            The response of the wrapped model.
        """
        kwargs.pop("response_format", None)
        return await self._model.complete(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        """Give every other attribute of the wrapped model (stream, model id, config).

        Args:
            name: The attribute name.

        Returns:
            The attribute of the wrapped model.
        """
        return getattr(self._model, name)


def system_prompt(lang: str) -> str:
    """Return the system prompt of the advisor for a language.

    Args:
        lang: "en" or "it".

    Returns:
        ADVISOR_SYSTEM with the language name.

    Raises:
        ValueError: If the language is not supported.
    """
    if lang not in LANGUAGES:
        raise ValueError(f"unsupported language {lang!r}: use one of {', '.join(LANGUAGES)}")
    return ADVISOR_SYSTEM.format(language=LANGUAGES[lang])


def build_agent(
    model: Any, tools: list, lang: str, on_event: Callable[[Any], None] | None = None
) -> Agent:
    """Create the advisor agent.

    Args:
        model: The Locus model (tests pass a double).
        tools: The tools of tools.build_tools.
        lang: "en" or "it", the language of the answer.
        on_event: Called with every Locus event, to show the progress.

    Returns:
        The agent, with the eval-diagnosis skill and Advice as output schema.
    """
    return Agent(
        model=PromptedJSONModel(model),
        tools=tools,
        system_prompt=system_prompt(lang),
        skills=[SKILLS_DIR],
        output_schema=Advice,
        max_iterations=MAX_ITERATIONS,
        callback_handler=on_event,
        reflexion=False,
        grounding=False,
    )


def task_prompt(digest: Digest, hints_file: str | None = None) -> str:
    """Write the request of one analysis, with the digest of the reports.

    Args:
        digest: The digest of the reports.
        hints_file: The hints file of the index (--hints), named in the commands.

    Returns:
        The user message of the agent.
    """
    hints = f"Hints file of the index: {hints_file}" if hints_file else "Hints file: not given"
    return (
        "Analyse these t2sql eval runs and give the actions to improve them, "
        f"in order of priority.\n{hints}\n\n" + digest_text(digest)
    )


def advise(agent: Agent, digest: Digest, hints_file: str | None = None) -> tuple[Advice, Any]:
    """Run the analysis.

    Args:
        agent: The agent of build_agent.
        digest: The digest of the reports.
        hints_file: The hints file of the index, or None.

    Returns:
        The advice and the Locus result (metrics: iterations, tool calls, tokens).

    Raises:
        RuntimeError: If the agent stops without a valid answer.
    """
    result = agent.run_sync(task_prompt(digest, hints_file))
    parsed = getattr(result, "parsed", None)
    if parsed is None:
        reason = result.parse_error or result.error or result.stop_reason
        raise RuntimeError(f"the advisor gave no valid answer ({reason})")
    return parsed, result
