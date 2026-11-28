"""The repository carries only the program: local AI-assistant and editor files are never committed.

Runs locally and in CI, so a private file that slipped past .gitignore (git add -f) fails the build.
The program must also never depend on those local files."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = re.compile(r"^(\.ia-memory(/|$)|CLAUDE\.md$|CLAUDE\.local\.md$|AGENTS\.md$|\.ai(/|$)|\.claude(/|$)|\.codex(/|$)"
                     r"|\.agents(/|$)|docs/ai(/|$)|graphify-out(/|$)|\.mcp\.json$|\.graphifyignore$|awesome-design-md-main/)")


def _tracked() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [p for p in out.stdout.decode("utf-8").split("\0") if p]


def test_no_private_ai_files_are_tracked():
    assert [p for p in _tracked() if PRIVATE.search(p)] == []


def test_gitignore_keeps_the_private_paths_out():
    rules = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for rule in ("/.ia-memory/", "/CLAUDE.md", "/AGENTS.md", "/.ai", "/.claude", "/.codex", "/.agents", "/docs/ai",
                 "/graphify-out", "/.mcp.json"):
        assert rule in rules, rule
    assert not [r for r in rules if r.startswith("!") and PRIVATE.search(r[1:].lstrip("/"))], "no rule re-includes them"


def test_the_program_never_needs_the_private_repository():
    hits = [str(p.relative_to(ROOT)) for folder in ("toonix", "client", "store", "packaging")
            for p in (ROOT / folder).rglob("*") if p.is_file() and p.suffix in {".py", ".js", ".mjs", ".html", ".css", ".json",
                                                                              ".spec", ".iss", ".sh", ".bat"}
            and ".ia-memory" in p.read_text(encoding="utf-8", errors="ignore")]
    assert hits == []
