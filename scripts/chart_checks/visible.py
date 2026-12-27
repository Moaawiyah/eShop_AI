"""A change of the cluster's content is visible in its pull request: nothing hides the diff of deployment/ and of the
pictures, and nothing in them looks like something else (SHOP-086)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .render import REPO

FOLDERS = ("deployment", "tests/charts/pictures")
# Hide the diff, collapse it on GitHub, or make Git show another content than the file has.
HIDING = ("diff", "binary", "linguist-generated", "linguist-vendored", "filter", "working-tree-encoding", "ident")
LONGEST = 200  # today 165; prose is wrapped by every viewer
LONGER = {"deployment/helm/eshop-app/values.schema.json": 385}  # one regular expression, which JSON cannot break
UNUSUAL = re.compile(r"[^\n -~]")


def git(root: Path, *args: str, stdin: str = "") -> str:
    return subprocess.run(["git", *args], cwd=root, input=stdin, capture_output=True, text=True, check=True).stdout


def problems(root: Path = REPO) -> list[str]:
    files = sorted(set(git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *FOLDERS).split("\0")) - {""})
    if not files:
        return ["no files found"]
    # Reads every .gitattributes, also those in subfolders.
    fields = git(root, "check-attr", "-z", "--stdin", *HIDING, stdin="\0".join(files) + "\0").split("\0")
    found = [f"{name}: Git attribute {attribute} is {value}" for name, attribute, value in zip(*[iter(fields)] * 3, strict=False)
             if value != "unspecified"]  # fmt: skip
    for name in files:
        path = root / name
        if path.name == ".gitattributes":
            found.append(f"{name}: attributes belong into the file at the top")
        if path.is_symlink() or not path.is_file():  # links: sources.py; deleted, but not yet committed
            continue
        text = path.read_bytes().decode("latin-1")
        if unusual := UNUSUAL.search(text):
            found.append(f"{name}: character {unusual[0]!r} in line {text.count(chr(10), 0, unusual.start()) + 1}")
        if path.suffix != ".md" and (longest := max(map(len, text.split("\n")))) > LONGER.get(name, LONGEST):
            found.append(f"{name}: a line of {longest} characters")
    return found
