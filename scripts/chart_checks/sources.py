"""The charts can't render something else in a cluster than in these checks. `helm template` has no cluster: `lookup` finds
nothing there, objects in crds/ are left out, and `.Capabilities` or `.Release.Revision` have other values. So the
templates are read the way Go reads them, and may contain only simple insertions and the actions listed here."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from . import render

SIMPLE = {"base", "define", "dict", "end", "include", "list", "nindent", "quote", "required", "sha256sum"}  # decide nothing
OBJECTS = {"Chart.Name", "Release.Name", "Release.Service", "Files.Get", "Files.Glob"}  # besides .Values
# Everything that decides, repeats, calculates or takes the whole context apart, word for word.
LISTED = {
    # Conditions on values: tests/charts renders both sides of each.
    "if .Values.features.notifications", "if .Values.tracing.enabled", 'if eq .Values.frontend.service.type "NodePort"', "with .Values.frontend.service.nodePort",
    "with .Values.media.storageClassName", "with .Values.postgres.storage.storageClassName",
    'hasPrefix "https://" .Values.publicOrigin | quote',
    # Names of images.
    'printf "%s/backend:%s" .Values.image.registry .Values.image.tag | quote',
    'printf "%s/frontend:%s" .Values.image.registry .Values.image.tag | quote',
    # Inside named templates and loops.
    "if .fsGroup", ".", ". | quote", "range .", "range $name , $value := fromYaml .", "range $connections",
    'range $path , $_ := .Files.Glob "files/postgres/sql/*.sql"',
    # eshop.resources: no request above its limit.
    'range $kind := list "cpu" "memory"', 'range $side := list "requests" "limits"', "$text := index $resources $side $kind",
    '$number := regexFind "^[0-9]+" $text | int64', 'if hasSuffix "Gi" $text', "$number = mul $number 1024",
    'if and ( eq $kind "cpu" ) ( not ( hasSuffix "m" $text ) )', "$number = mul $number 1000", "$_ := set $size $side $number",
    "if gt $size.requests $size.limits", 'fail ( printf "%s: %s request above its limit" $component $kind )', "toYaml $resources",
}  # fmt: skip
PARTS = {"Chart.yaml", "values.yaml", "values.schema.json", "templates", "files"}
LINKS = {  # the only links: one copy of each shared file. Helm follows links also into folders, which would not be read here.
    "templates/_pod.tpl": "../../shared/_pod.tpl", "templates/_network.tpl": "../../shared/_network.tpl",
    "files/postgres": "../../../docker/postgres", "files/redis": "../../../docker/redis",
}  # fmt: skip
CHART = {"apiVersion", "name", "description", "type", "version", "kubeVersion"}  # no dependencies
COMMENT = re.compile(r"(?:-\s)?/\*(?:(?!\*/).)*\*/(?:\s-)?\}\}", re.S)  # ends at the first `*/`, as in Go
END = re.compile(r"(?:\s-)?\}\}")
TOKEN = re.compile(r"""
    (?P<space>\s+) | (?P<text>"[^"\\\n]*") | (?P<number>\d+(?![\w.])) | (?P<name>[A-Za-z_]\w*)
    | (?P<path>(?:\$\w*)?(?:\.[A-Za-z_]\w*)+ | \$\w* | \.) | (?P<sign>:=|[=|(),])""", re.X)  # fmt: skip
Token = tuple[str, str]


class Unreadable(ValueError):
    """Something that this reader doesn't know: refused, because Go might read it differently."""


def actions(text: str) -> Iterator[list[Token]]:
    """The content of every `{{ }}` as Go's own reader splits it. A `}}` or `/*` in a string is part of the string."""
    position = 0
    while (start := text.find("{{", position)) >= 0:
        position = start + 2
        if comment := COMMENT.match(text, position):
            position = comment.end()
            continue
        if re.match(r"-\s", text[position : position + 2]):
            position += 1
        tokens: list[Token] = []
        while not (end := END.match(text, position)):
            token = TOKEN.match(text, position)
            if token is None:
                raise Unreadable(text[start : start + 60])
            if token.lastgroup != "space":
                tokens.append((str(token.lastgroup), token[0]))
            position = token.end()
        position = end.end()
        yield tokens


def action_problems(tokens: list[Token]) -> list[str]:
    code = " ".join(value for _, value in tokens)
    found = [f"text {value} looks like a part of the template language" for kind, value in tokens
             if kind == "text" and re.search(r"\{\{|\}\}|/\*|\*/", value) and code not in LISTED]  # fmt: skip
    for path in (value for kind, value in tokens if kind == "path"):
        capital = re.search(r"\.([A-Z]\w*(?:\.\w+)*)", path)  # objects of Helm have capital letters, our own keys don't
        if capital and not capital[1].startswith("Values.") and capital[1] not in OBJECTS:
            found.append(f"object {path}")
    if code in LISTED:
        return found
    for index, (kind, value) in enumerate(tokens):
        before = [token for _, token in tokens[max(0, index - 2) : index]]
        if kind == "name" and value not in SIMPLE and value != "true":
            found.append(f"`{code}` uses {value} and is not listed")
        elif value in (".", "$") and before[:1] != ["include"] and before != ["dict", '"root"']:
            found.append(f"`{code}` takes the whole context and is not listed")
    return found


def template_problems(text: str) -> list[str]:
    try:
        return [problem for tokens in actions(text) for problem in action_problems(tokens)]
    except Unreadable as error:
        return [f"can't be read: {error}"]


def link_problems(chart: Path) -> list[str]:
    found = []
    for path in [chart, *sorted(chart.rglob("*"))]:
        if not path.is_symlink():
            continue
        name, target = path.relative_to(chart).as_posix(), os.readlink(path)
        direct = path.resolve() == Path(os.path.normpath(path.parent.resolve() / target))  # not a link to another link
        if LINKS.get(name) != target or not direct or any(inside.is_symlink() for inside in path.rglob("*")):
            found.append(f"{chart.name}/{name}: link to {target} is not allowed")
    return found


def problems(chart: Path, values: Iterable[str] = ()) -> list[str]:
    """`values`: the names of the value files that are really used with this chart."""
    allowed = PARTS | set(values)
    found = [f"{chart.name}/{path.name}: not allowed in a chart" for path in sorted(chart.iterdir()) if path.name not in allowed]
    found += link_problems(chart)
    (about,) = render.parse("---\n# Source: x\n" + (chart / "Chart.yaml").read_text(encoding="utf-8"))  # read by Helm itself
    found += [f"{chart.name}/Chart.yaml: {key} is not allowed" for key in sorted(about.keys() - CHART)]
    for path in sorted((chart / "templates").rglob("*")):
        if path.is_file():
            found += [f"{chart.name}/{path.name}: {text}" for text in template_problems(path.read_text(encoding="utf-8"))]
    return found
