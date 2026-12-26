"""The schemas refuse values that would be a significant mistake (SHOP-086). Needs Helm."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import render


class RefusedValues(unittest.TestCase):
    def refused(self, chart: str, expected: str, *args: str) -> None:
        run = render.template(chart, *render.LOCAL[chart], *args)
        self.assertNotEqual(run.returncode, 0, f"accepted: {args}")
        self.assertIn(expected, run.stderr)

    def test_the_application_has_no_usable_defaults(self) -> None:
        run = render.template("eshop-app")
        self.assertNotEqual(run.returncode, 0)
        for path in ("/publicOrigin", "/image/tag", "/image/registry", "/network/podCidr"):
            self.assertIn(path, run.stderr)

    def test_mutable_and_unclear_image_tags(self) -> None:
        for tag in ("latest", "main", "v0.2.0", "0123456", "0123456789AB", "", "0123456789ab@sha256"):
            self.refused("eshop-app", "/image/tag", "--set-string", f"image.tag={tag}")
        # A commit of digits only must stay text (`--set-string`); as a number it could change its form.
        without_tag = render.LOCAL["eshop-app"][:2]
        run = render.template("eshop-app", *without_tag, "--set", "image.tag=123456789012")
        self.assertIn("got number, want string", run.stderr)
        self.refused("eshop-app", "/image/pullPolicy", "--set", "image.pullPolicy=Always")
        for image in ("eshop-local/redis:latest", "eshop-local/redis", "eshop-local/redis:8"):
            self.refused("eshop-data", "/images/redis", "--set-string", f"images.redis={image}")

    def test_secrets_and_other_unknown_values(self) -> None:
        for chart, value in (("eshop-app", "secrets.POSTGRES_PASSWORD=x"), ("eshop-app", "backend.env.AI_KEY_SALT=x"),
                             ("eshop-app", "hosts.password=x"), ("eshop-data", "postgres.password=x"),
                             ("eshop-data", "global.redisPassword=x")):  # fmt: skip
            self.refused(chart, "schema", "--set-string", value)
        self.refused("eshop-app", "/publicOrigin", "--set", "publicOrigin=http://user:word@127.0.0.1:30080")

    def test_security_settings_and_replicas_are_not_values(self) -> None:
        for value in ("replicas=2", "backend.replicas=2", "podSecurityContext.runAsUser=0", "networkPolicy.enabled=false",
                      "frontend.service.externalTrafficPolicy=Cluster"):  # fmt: skip
            self.refused("eshop-app", "additional properties", "--set", value)

    def test_missing_or_senseless_limits(self) -> None:
        for value in ("limits=null", "limits.memory=null", "requests.cpu=null", "limits.memory=", "limits.memory=64Gi"):
            self.refused("eshop-app", "/resources/backend", "--set", f"resources.backend.{value}")
            self.refused("eshop-data", "/resources/postgres", "--set", f"resources.postgres.{value}")

    def test_addresses(self) -> None:
        for cidr in ("0.0.0.0/0", "10.0.0.0/8", "10.244.0.0", "*"):  # the backend would trust everybody
            self.refused("eshop-app", "/network/podCidr", "--set", f"network.podCidr={cidr}")
        for origin in ("*", "http://127.0.0.1:30080/shop", "ftp://shop.example.test"):
            self.refused("eshop-app", "/publicOrigin", "--set", f"publicOrigin={origin}")
        for name in ("staging", "production"):
            self.refused("eshop-app", "/publicOrigin", "--set", f"environment={name}")  # over plain HTTP
        self.refused("eshop-app", "/frontend/service", "--set", "frontend.service.nodePort=null")
        self.refused("eshop-app", "/frontend/service", "--set", "frontend.service.type=LoadBalancer")
        self.refused("eshop-app", "/frontend/service", "--set", "frontend.service.type=ClusterIP")


if __name__ == "__main__":
    unittest.main()
