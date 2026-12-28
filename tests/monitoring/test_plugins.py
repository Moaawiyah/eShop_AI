"""Grafana starts a process of its own for each data source that its image brings, which took most of its memory (SHOP-089).
Only the one for Prometheus is used. A new image with more of them fails here."""

from __future__ import annotations

import configparser
import json
import subprocess
import unittest

import support
from monitoring import manifests


class PluginTests(unittest.TestCase):
    def test_only_the_data_source_of_the_dashboards_starts(self) -> None:
        settings = configparser.ConfigParser(interpolation=None)
        settings.read(manifests.FOLDER / "grafana" / "grafana.ini", encoding="utf-8")
        off = settings.get("plugins", "disable_plugins", fallback="").split(",")
        run = subprocess.run(["docker", "run", "--rm", "--network=none", "--read-only", "--cap-drop=ALL", "--memory=64m", "--entrypoint=sh",
                              support.pins()["GRAFANA_IMAGE"], "-c", "cat /usr/share/grafana/data/plugins-bundled/*/plugin.json | tr -d '\\n'"],
                             capture_output=True, text=True, check=True, timeout=300)  # fmt: skip
        decoder, text, found = json.JSONDecoder(), run.stdout, []
        while text := text.lstrip():
            plugin, end = decoder.raw_decode(text)
            found.append(plugin["id"])
            text = text[end:]
        self.assertIn("prometheus", found)
        self.assertEqual(sorted(off), sorted(set(found) - {"prometheus"}))


if __name__ == "__main__":
    unittest.main()
