"""Provider-specific code stays inside the provider's own module (FR-017).

Reads the source of every module under `app/` and fails if a provider's library, or a
provider's module, is imported from anywhere it should not be.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import List, Tuple

APP_DIR = Path(__file__).resolve().parent.parent / "app"

# Top-level packages that belong to one provider, and the only module that may import them.
PROVIDER_LIBRARIES = {
    "google": {"gdrive_service", "gemini_service"},
    "googleapiclient": {"gdrive_service"},
    "google_auth_oauthlib": {"gdrive_service"},
    "google_auth_httplib2": {"gdrive_service"},
    "httplib2": {"gdrive_service"},
}

# Provider modules, and the only module that may import them.
PROVIDER_MODULES = {"gdrive_service", "gemini_service"}
SELECTION_MODULE = "providers"


def _imports(path: Path) -> List[Tuple[int, str]]:
    """Every imported module name in a file, including imports inside functions.

    Relative imports of a sibling module are reported as the bare module name.
    """
    found: List[Tuple[int, str]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.module:
                    found.append((node.lineno, node.module))
                else:  # `from . import x`
                    found.extend((node.lineno, alias.name) for alias in node.names)
            elif node.module:
                found.append((node.lineno, node.module))
                if node.module == "app":
                    found.extend((node.lineno, alias.name) for alias in node.names)
    return found


def _violations() -> List[str]:
    problems: List[str] = []
    for path in sorted(APP_DIR.glob("*.py")):
        module = path.stem
        for lineno, name in _imports(path):
            parts = name.split(".")
            top = parts[0]
            sibling = parts[1] if top == "app" and len(parts) > 1 else top
            allowed = PROVIDER_LIBRARIES.get(top)
            if allowed is not None and module not in allowed:
                problems.append(f"app/{path.name}:{lineno} imports the provider library '{name}'")
            if sibling in PROVIDER_MODULES and module not in {SELECTION_MODULE, sibling}:
                problems.append(f"app/{path.name}:{lineno} imports the provider module '{sibling}'")
    return problems


def test_provider_code_is_imported_only_where_allowed():
    assert _violations() == []


def test_the_check_sees_every_module_and_catches_a_break(tmp_path, monkeypatch):
    """The check is not passing because it looks at nothing."""
    names = {p.stem for p in APP_DIR.glob("*.py")}
    assert {"main", "processor", "watcher", "providers", "gdrive_service", "gemini_service"} <= names

    bad = tmp_path / "processor.py"
    bad.write_text(
        "from .gdrive_service import GoogleDriveStorage\n"
        "def f():\n"
        "    from googleapiclient.discovery import build\n"
        "    from google import genai\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("test_provider_boundaries.APP_DIR", tmp_path)

    problems = _violations()

    assert len(problems) == 3
    assert any("provider module 'gdrive_service'" in p for p in problems)
    assert any("'googleapiclient.discovery'" in p for p in problems)
    assert any("provider library 'google'" in p for p in problems)
