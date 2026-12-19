"""Contract-sync tests — prevent code/doc drift on public surface area.

v0.2.0 retrospective finding #2 ('contract drift tax') identified doc/code
mismatches as a dominant source of review churn. This file guards five
surfaces:

  1. ``mcp/server.py`` ``__all__`` <-> ``register_tools()`` actual registrations
  2. ``__all__`` (ec_* subset) <-> README ``### Available Tools`` section
     (bidirectional: catches both missing rows and stale rows)
  3. ``hooks/decision_hooks`` fallback filename constants <-> README
  4. ``db/schema.SCHEMA_VERSION`` <-> ``CHANGELOG.md`` (paragraph-scoped)
  5. ``db/schema.SCHEMA_VERSION`` <-> current-schema mentions in the project manual

REPLACES ``tests/test_mcp_registration.py``, whose hardcoded expected set
silently drifted — its registration loop omitted ``tools.decision_candidates``
AND its expected set omitted the 4 candidate tools, passing via symmetric
drift. The parity test below is strictly stronger.

IMPLICIT CONTRACT NOTE: the parity test assumes tools register via the
``mcp.tool()(fn)`` pattern with ``registered_name == fn.__name__``. The
``_FakeMCPServer.tool()`` honors an optional ``name=`` kwarg override (matching
real ``MCPServer.tool()``'s signature) but does NOT capture ``mcp.add_tool()``
calls. If a future registration uses either of those escape hatches, update
the fake and/or the AST extractor at that time.
"""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
README = REPO_ROOT / "README.md"
CHANGELOG = REPO_ROOT / "CHANGELOG.md"
MANUAL = REPO_ROOT / "docs" / "entirecontext-project-manual.md"
SERVER_PY = REPO_ROOT / "src" / "entirecontext" / "mcp" / "server.py"


class _FakeMCPServer:
    """Minimal MCPServer stand-in that captures tool-registration names.

    Honors the ``name=`` kwarg override like real ``MCPServer.tool()`` does,
    so a future ``mcp.tool(name="ec_alias")(fn)`` registration would be
    captured under the alias, not ``fn.__name__``.
    """

    def __init__(self) -> None:
        self.registered: list[str] = []

    def tool(self, *args, **kwargs):
        def decorator(fn):
            name = kwargs.get("name") or fn.__name__
            self.registered.append(name)
            return fn

        return decorator


def _extract_server_module_names() -> list[str]:
    """Return the module names in ``server.py``'s ``for module in (...)`` loop.

    Source-of-truth extraction: rather than hardcoding the tuple in this
    test (which would silently drift if ``server.py`` changes), parse the
    real file and walk for the ``For`` node whose body contains a
    ``register_tools`` call.

    If ``server.py`` is refactored so the module iterable is no longer an
    inline tuple literal (e.g., extracted into ``MODULES = (...)`` and the
    loop becomes ``for mod in MODULES:``), this extractor raises
    ``AssertionError`` with an explicit fix-forward message. Fail-loud is
    correct — the tradeoff is that this test needs updating at the same
    time as any such refactor, which is exactly the drift we're guarding
    against.
    """
    tree = ast.parse(SERVER_PY.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.For):
            continue
        if not isinstance(node.iter, ast.Tuple):
            continue
        body_calls_register_tools = any(
            isinstance(stmt, ast.Call) and isinstance(stmt.func, ast.Attribute) and stmt.func.attr == "register_tools"
            for stmt in ast.walk(node)
        )
        if not body_calls_register_tools:
            continue
        return [elt.id for elt in node.iter.elts if isinstance(elt, ast.Name)]
    raise AssertionError(
        "Could not locate a `for module in (...): module.register_tools(...)` loop "
        "in src/entirecontext/mcp/server.py. If the registration path was refactored, "
        "update _extract_server_module_names() and the docstring contract note."
    )


def _collect_registered_tools() -> set[str]:
    """Drive each tool module's ``register_tools()`` against a ``_FakeMCPServer``.

    The module tuple is pulled from ``server.py`` via AST, NOT hardcoded
    here, so the test follows the real registration path.
    """
    fake = _FakeMCPServer()
    for name in _extract_server_module_names():
        mod = importlib.import_module(f"entirecontext.mcp.tools.{name}")
        mod.register_tools(fake)
    return set(fake.registered)


def _ec_tools_in_all() -> set[str]:
    from entirecontext.mcp import server

    return {name for name in server.__all__ if name.startswith("ec_")}


def test_mcp_export_matches_registration() -> None:
    """``server.__all__`` (ec_* subset) must equal what ``register_tools()`` registers."""
    exported = _ec_tools_in_all()
    registered = _collect_registered_tools()
    missing_from_all = registered - exported
    missing_from_registration = exported - registered
    messages: list[str] = []
    if missing_from_all:
        messages.append(f"Tools registered but NOT in __all__: {sorted(missing_from_all)}")
    if missing_from_registration:
        messages.append(f"Tools in __all__ but NOT registered by any module: {sorted(missing_from_registration)}")
    assert not messages, "MCP __all__ <-> register_tools drift:\n  " + "\n  ".join(messages)


_AVAILABLE_TOOLS_PATTERN = re.compile(r"### Available Tools\n(.*?)(?=\n## |\n### |\Z)", re.DOTALL)
_EC_TOOL_BACKTICKED = re.compile(r"`(ec_\w+)`")


def test_mcp_tools_enumerated_in_readme() -> None:
    """Bidirectional: every ``__all__`` ec_* tool is in README, and every
    ec_* mentioned in the README section is in ``__all__`` (catches stale
    rows, not just missing ones)."""
    exported = _ec_tools_in_all()
    readme_text = README.read_text(encoding="utf-8")
    match = _AVAILABLE_TOOLS_PATTERN.search(readme_text)
    assert match, "README is missing the `### Available Tools` section"
    section = match.group(1)
    mentioned = set(_EC_TOOL_BACKTICKED.findall(section))
    missing_from_readme = exported - mentioned
    stale_in_readme = mentioned - exported
    messages: list[str] = []
    if missing_from_readme:
        messages.append(
            f"Tools in __all__ but missing from README `### Available Tools`: {sorted(missing_from_readme)}"
        )
    if stale_in_readme:
        messages.append(
            f"Tools in README `### Available Tools` but not in __all__ (stale docs): {sorted(stale_in_readme)}"
        )
    assert not messages, "\n".join(messages)


def test_fallback_filenames_match_readme() -> None:
    """Decision-hook fallback filename constants must be documented in README.

    Guards the PR #56 regression class where a constant was renamed in code
    but the README kept the old name.
    """
    from entirecontext.hooks.decision_hooks import (
        _POST_TOOL_FALLBACK_BASE,
        _SESSION_START_FALLBACK_NAME,
    )

    readme_text = README.read_text(encoding="utf-8")
    missing = [name for name in (_SESSION_START_FALLBACK_NAME, _POST_TOOL_FALLBACK_BASE) if name not in readme_text]
    assert not missing, f"Hook fallback filename constants missing from README: {missing}"


def test_schema_version_in_changelog() -> None:
    """CHANGELOG must mention the current ``SCHEMA_VERSION`` (``vNN``) inside
    a paragraph that also mentions 'schema' — guards against raw substring
    false-positives (``--v13-flag``, ``1v13``) while staying forgiving about
    exact phrasing."""
    from entirecontext.db.schema import SCHEMA_VERSION

    text = CHANGELOG.read_text(encoding="utf-8")
    version_tag = f"v{SCHEMA_VERSION}"
    paragraphs = re.split(r"\n\s*\n", text)
    tag_pattern = re.compile(rf"\b{re.escape(version_tag)}\b")
    schema_pattern = re.compile(r"\bschema\b", re.IGNORECASE)
    matching = [p for p in paragraphs if tag_pattern.search(p) and schema_pattern.search(p)]
    assert matching, (
        f"CHANGELOG has no paragraph containing both 'schema' and {version_tag!r} "
        f"as a whole word. Add a CHANGELOG entry describing the schema bump to v{SCHEMA_VERSION}."
    )


# Current-schema phrasings: "schema version is **22**", "schema version: 22", "Schema v22".
# Emphasis, "is", and the colon are optional so a reworded mention is still checked.
# Word gaps may hold one newline (hard-wrapped Markdown) but not a blank line.
# Migration references ("migrations/v022.py", "migration v15") do not match.
_GAP = r"(?:[ \t]+\n?[ \t]*|\n[ \t]*)"
_MANUAL_SCHEMA_MENTION = re.compile(
    rf"\bschema(?:{_GAP}version)?(?:{_GAP}is)?(?:{_GAP}|[ \t]*:{_GAP}?)[*_]*v?(\d+)(?!\d)", re.IGNORECASE
)


def _manual_schema_mentions(text: str) -> list[tuple[int, int]]:
    """Return ``(line_number, version)`` for each current-schema mention in ``text``;
    the line is the one that holds the version number."""
    return [
        (text.count("\n", 0, match.start(1)) + 1, int(match.group(1)))
        for match in _MANUAL_SCHEMA_MENTION.finditer(text)
    ]


def test_schema_version_in_manual() -> None:
    """Every current-schema mention in the project manual must equal ``SCHEMA_VERSION``.

    The manual's data-model row said "Schema v14" across schema v15-v22
    until the v0.19.0 release; no test read the manual."""
    from entirecontext.db.schema import SCHEMA_VERSION

    mentions = _manual_schema_mentions(MANUAL.read_text(encoding="utf-8"))
    assert mentions, f"{MANUAL.name} has no current-schema mention; update the pattern if the wording changed."
    stale = [f"line {lineno}: schema {version}" for lineno, version in mentions if version != SCHEMA_VERSION]
    assert not stale, f"{MANUAL.name} names a schema other than v{SCHEMA_VERSION}:\n  " + "\n  ".join(stale)


def test_manual_schema_mentions_skip_migration_references() -> None:
    text = (
        "Schema v14 row.\nThe local schema version is **9**.\nThe local schema version is 14.\n"
        "schema version: _15_\nThe local schema\nversion is **16**.\n"
        "### Schema\n\n17 tables.\nSee `db/migrations/v022.py` and migration v15."
    )
    assert _manual_schema_mentions(text) == [(1, 14), (2, 9), (3, 14), (4, 15), (6, 16)]


TAGLINE = "Git-anchored decision memory for coding agents"


# Each surface marks its description line with a fixed pattern, so the check
# survives lines added above it. Group 1 is the description itself, without the
# surface's own wrapper (bold, quotes, brand prefix, a trailing period), and is
# compared exactly so text added before or after the tagline also fails.
_TAGLINE_MARKERS: dict[str, tuple[Path, str]] = {
    "README.md": (README, r"^\*\*(.+?)\.?\*\*$"),
    "pyproject.toml": (REPO_ROOT / "pyproject.toml", r'^description = "(.+)"$'),
    # CLAUDE.md's first paragraph continues with the stack ("Python 3.12+, ...").
    "CLAUDE.md": (REPO_ROOT / "CLAUDE.md", r"^(?!#)([^.\s][^.]*)\. "),
    "src/entirecontext/__init__.py": (
        REPO_ROOT / "src" / "entirecontext" / "__init__.py",
        r'^"""EntireContext — (.+?)\.?"""$',
    ),
    "src/entirecontext/cli/__init__.py": (
        REPO_ROOT / "src" / "entirecontext" / "cli" / "__init__.py",
        r'typer\.Typer\(name="ec", help="EntireContext — (.+)"\)$',
    ),
}


def _tagline_values() -> dict[str, str]:
    """The description in the first line of each surface that matches its marker."""
    values: dict[str, str] = {}
    for name, (path, marker) in _TAGLINE_MARKERS.items():
        found = [m for line in path.read_text(encoding="utf-8").splitlines() if (m := re.search(marker, line))]
        assert found, f"{name}: no line matches the description marker {marker!r}"
        values[name] = found[0].group(1)
    return values


def test_product_description_matches_readme() -> None:
    """README, PyPI summary, CLAUDE.md, package docstring and ``ec --help`` use one tagline.

    Until ROADMAP row 476 the PyPI summary and ``ec --help`` still said
    "time-travel searchable agent memory" after README moved to decision memory."""
    stale = [f"{name}: {value!r}" for name, value in _tagline_values().items() if value != TAGLINE]
    assert not stale, f"These descriptions are not exactly {TAGLINE!r}:\n  " + "\n  ".join(stale)
