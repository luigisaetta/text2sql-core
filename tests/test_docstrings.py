"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Checks the Google-style docstring rules of AGENTS.md on all Python files.

- src/, examples/ and agent/: every class and function has a docstring; functions document their
  arguments in "Args:" and their result in "Returns:". Protocol stubs and dunder methods
  other than __init__ only need the summary line.
- tests/: every class and function has at least a one-line docstring.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LIBRARY_FILES = sorted(
    p
    for d in ("src", "examples", "agent", "benchmarks", "mcp_server")
    for p in (ROOT / d).rglob("*.py")
)
TEST_FILES = sorted((ROOT / "tests").rglob("*.py"))


def _definitions(path: Path):
    """Yield (qualified name, node, parent class or None) for every class and function.

    Args:
        path: A Python file.

    Yields:
        The definitions found in the file.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))

    def walk(node, prefix, parent):
        """Recurse into classes and functions, tracking the enclosing class."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                name = f"{prefix}{child.name}"
                yield name, child, parent
                child_parent = child if isinstance(child, ast.ClassDef) else None
                yield from walk(child, name + ".", child_parent)

    yield from walk(tree, "", None)


def _argument_names(func: ast.FunctionDef) -> list[str]:
    """Return the documented argument names (self/cls excluded).

    Args:
        func: A function definition.

    Returns:
        The argument names.
    """
    args = func.args.posonlyargs + func.args.args + func.args.kwonlyargs
    names = [a.arg for a in args if a.arg not in ("self", "cls")]
    if func.args.vararg:
        names.append(func.args.vararg.arg)
    if func.args.kwarg:
        names.append(func.args.kwarg.arg)
    return names


def _is_protocol(cls: ast.ClassDef | None) -> bool:
    """Tell whether a class is a typing.Protocol.

    Args:
        cls: A class definition, or None.

    Returns:
        True for Protocol classes.
    """
    if cls is None:
        return False
    return any(getattr(base, "id", None) == "Protocol" for base in cls.bases)


def _returns_value(func: ast.FunctionDef) -> bool:
    """Tell whether the function is annotated to return something other than None.

    Args:
        func: A function definition.

    Returns:
        True if a "Returns:" (or "Yields:") section is expected.
    """
    if func.name == "__init__" or func.returns is None:
        return False
    return not (isinstance(func.returns, ast.Constant) and func.returns.value is None)


def _library_problems(path: Path) -> list[str]:
    """Check a library file against the full Google-style rules.

    Args:
        path: A Python file under src/ or examples/.

    Returns:
        One message per problem.
    """
    problems = []
    for name, node, parent in _definitions(path):
        doc = ast.get_docstring(node)
        if not doc:
            problems.append(f"{name}: missing docstring")
            continue
        if isinstance(node, ast.ClassDef):
            continue
        summary_only = _is_protocol(parent) or (
            node.name.startswith("__") and node.name != "__init__"
        )
        if summary_only:
            continue
        if _argument_names(node) and "Args:" not in doc:
            problems.append(f"{name}: missing 'Args:' section")
        for arg in _argument_names(node):
            if "Args:" in doc and f"{arg}:" not in doc:
                problems.append(f"{name}: argument '{arg}' not documented")
        if _returns_value(node) and "Returns:" not in doc and "Yields:" not in doc:
            problems.append(f"{name}: missing 'Returns:' section")
    return problems


@pytest.mark.parametrize("path", LIBRARY_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_library_docstrings(path):
    """Library and example code follows the Google-style docstring rules."""
    assert _library_problems(path) == []


@pytest.mark.parametrize("path", TEST_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_test_docstrings(path):
    """Every class and function in the tests has at least a summary line."""
    missing = [name for name, node, _ in _definitions(path) if not ast.get_docstring(node)]
    assert missing == []
