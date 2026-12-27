"""The charts can't render something else in a cluster than in these checks. `helm template` has no cluster: `lookup` finds
nothing there, objects in crds/ are left out, and `.Capabilities` or `.Release.Revision` have other values. So the
templates may use only what is listed here, and every condition is rendered both ways by tests/charts."""

from __future__ import annotations

import re
from pathlib import Path

FUNCTIONS = {"and", "base", "define", "dict", "end", "eq", "fail", "fromYaml", "gt", "hasPrefix", "hasSuffix", "if", "include",
             "index", "int64", "list", "mul", "nindent", "not", "printf", "quote", "range", "regexFind", "required", "set",
             "sha256sum", "toYaml", "true", "with"}  # fmt: skip
OBJECTS = {"Chart.Name", "Release.Name", "Release.Service", "Files.Get", "Files.Glob"}  # besides .Values
CONDITIONS = {
    ".Values.features.notifications", ".Values.frontend.service.nodePort", ".Values.media.storageClassName",
    ".Values.postgres.storage.storageClassName", 'eq .Values.frontend.service.type "NodePort"',
    ".fsGroup", "gt $size.requests $size.limits", 'hasSuffix "Gi" $text', 'and (eq $kind "cpu") (not (hasSuffix "m" $text))',
}  # fmt: skip
FILES = {"Chart.yaml", "values.yaml", "values-local.yaml", "values.schema.json", "templates", "files"}
CHART = {"apiVersion", "name", "description", "type", "version", "kubeVersion"}  # no dependencies
COMMENT = re.compile(r"\{\{-?\s*/\*.*?\*/\s*-?\}\}", re.S)
ACTION = re.compile(r"\{\{-?(.*?)-?\}\}", re.S)
TEXT = re.compile(r'"(?:[^"\\]|\\.)*"|`[^`]*`')
HIDDEN = re.compile(r"Capabilities|Release|Subcharts|Template|Files|Chart")  # as text: `index . "Release"`


def template_problems(text: str) -> list[str]:
    found = []
    for action in ACTION.findall(COMMENT.sub("", text)):
        code = TEXT.sub('""', action)
        names = re.findall(r"(?<![\w.$])[A-Za-z_]\w*", code)
        found += [f"function {name}" for name in names if name not in FUNCTIONS]
        objects = re.findall(r"\.([A-Z]\w*(?:\.\w+)?)", code)
        found += [f"object .{name}" for name in objects if name.split(".")[0] != "Values" and name not in OBJECTS]
        if any(HIDDEN.search(string) for string in TEXT.findall(action)):
            found.append("object named in a text")
        condition = re.match(r"\s*(?:else\s+)?(?:if|with)\s+(.*?)\s*$", action, re.S)
        if condition and condition[1] not in CONDITIONS:
            found.append(f"condition {condition[1]}")
    return found


def problems(chart: Path) -> list[str]:
    found = [f"{chart.name}/{path.name}: not allowed in a chart" for path in sorted(chart.iterdir()) if path.name not in FILES]
    keys = set(re.findall(r"^(\w+):", (chart / "Chart.yaml").read_text(encoding="utf-8"), re.M))
    found += [f"{chart.name}/Chart.yaml: {key} is not allowed" for key in sorted(keys - CHART)]
    for path in sorted((chart / "templates").rglob("*")):
        if path.is_file():
            found += [f"{chart.name}/{path.name}: {text}" for text in template_problems(path.read_text(encoding="utf-8"))]
    return found
