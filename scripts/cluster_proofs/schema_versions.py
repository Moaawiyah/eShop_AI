"""What the proofs need to know about the migrations of the backend, read from the files, so that a new one breaks no proof."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from .core import REPO

VERSIONS = REPO / "backend" / "migrations" / "versions"


@dataclass(frozen=True)
class Migration:
    revision: str
    before: str | None  # the revision that it follows
    creates_table_first: bool  # so it fails at once, with "already exists", when it runs a second time


def _read(path: Path) -> Migration:
    names: dict[str, str | None] = {}
    first = ""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Constant):
            value = node.value.value
            names |= {name.id: value if isinstance(value, str) else None for name in targets if isinstance(name, ast.Name)}
        if isinstance(node, ast.FunctionDef) and node.name == "upgrade":
            body = node.body[1:] if ast.get_docstring(node) else node.body
            first = ast.unparse(body[0]) if body else ""  # the first migration does nothing
    return Migration(names["revision"] or "", names["down_revision"], first.startswith("op.create_table("))


def migrations(folder: Path = VERSIONS) -> list[Migration]:
    """Oldest first, in the order in which Alembic runs them."""
    files = list(map(_read, folder.glob("[0-9]*.py")))
    following = {found.before: found for found in files}
    chain: list[Migration] = []
    while found := following.pop(chain[-1].revision if chain else None, None):
        chain.append(found)
    if len(chain) != len(files) or not chain:
        raise RuntimeError(f"the migrations are not one chain; left over: {sorted({m.revision for m in files} - {m.revision for m in chain})}")
    return chain


def before_the_last_table(folder: Path = VERSIONS) -> str:
    """The revision before the newest migration that starts with a new table. A later one may succeed twice, a grant for example."""
    found = [migration.before for migration in migrations(folder) if migration.creates_table_first and migration.before]
    if not found:
        raise RuntimeError("no migration starts with a new table")
    return found[-1]
