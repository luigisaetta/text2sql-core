"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: The advisor agent: Locus Agent with the eval-diagnosis skill and a typed answer.

The agent hands in its answer with the submit_advice tool, whose arguments are the Advice
schema: tool calls are reliable on every model, while a final message in JSON is not (the
model may close the run in prose). The console summary and the Markdown report are
written from the same Advice.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from locus import Agent
from locus.tools import tool
from pydantic import BaseModel, Field, ValidationError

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


class AdviceBox:
    """Keeps the advice handed in with submit_advice."""

    def __init__(self):
        """Start empty."""
        self.advice: Advice | None = None


def submit_tool(box: AdviceBox) -> Any:
    """Create the tool with which the agent hands in its answer.

    Args:
        box: Where the valid advice is kept.

    Returns:
        The Locus tool submit_advice.
    """

    @tool
    def submit_advice(overview: str, actions: list[Action], rejected: list[str]) -> str:
        """Hand in the final answer: call it once, at the end of the analysis.

        Args:
            overview: The state of the runs in 2-4 sentences.
            actions: The actions, priority 1 first, each with all its fields.
            rejected: Ideas considered and not recommended, each with the reason.

        Returns:
            "saved", or the errors to fix before calling it again.
        """
        try:
            box.advice = Advice.model_validate(
                {"overview": overview, "actions": actions, "rejected": rejected}
            )
        except ValidationError as error:
            return f"not saved, fix these errors and call submit_advice again:\n{error}"
        return "saved: now reply with one short sentence"

    return submit_advice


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
    model: Any,
    tools: list,
    lang: str,
    box: AdviceBox,
    on_event: Callable[[Any], None] | None = None,
) -> Agent:
    """Create the advisor agent.

    Args:
        model: The Locus model (tests pass a double).
        tools: The tools of tools.build_tools.
        lang: "en" or "it", the language of the answer.
        box: Receives the advice handed in with submit_advice.
        on_event: Called with every Locus event, to show the progress.

    Returns:
        The agent, with the eval-diagnosis skill and the submit_advice tool.
    """
    return Agent(
        model=model,
        tools=[*tools, submit_tool(box)],
        system_prompt=system_prompt(lang),
        skills=[SKILLS_DIR],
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


def advise(
    agent: Agent, box: AdviceBox, digest: Digest, hints_file: str | None = None
) -> tuple[Advice, Any]:
    """Run the analysis.

    Args:
        agent: The agent of build_agent.
        box: The box given to build_agent.
        digest: The digest of the reports.
        hints_file: The hints file of the index, or None.

    Returns:
        The advice and the Locus result (metrics: iterations, tool calls, tokens).

    Raises:
        RuntimeError: If the agent stops without handing in a valid advice.
    """
    result = agent.run_sync(task_prompt(digest, hints_file))
    if box.advice is None:
        reason = result.error or result.stop_reason
        raise RuntimeError(f"the advisor stopped without calling submit_advice ({reason})")
    return box.advice, result
