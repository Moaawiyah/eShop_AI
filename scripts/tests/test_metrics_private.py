"""The search for private content in the metrics (SHOP-089, docs/SECURITY.md 16.1, condition 6). The identifiers of the shop are made here
by the shop's own functions, taken out of its source, so that a new form of an identifier fails instead of being missed."""

from __future__ import annotations

import ast
import base64
import contextlib
import hashlib
import io
import secrets
import stat
import string
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitoring import metrics_private
from monitoring.contract import REPO

MODULES = REPO / "backend" / "app" / "modules"
TRIES = 20_000


def from_source(path: Path, name: str) -> Callable[..., str]:
    """One function of the backend with the constants of its file, without the packages of the backend."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    wanted = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name == name) or (isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant))]
    space: dict[str, Any] = {"secrets": secrets, "hashlib": hashlib, "base64": base64}
    exec(compile(ast.Module(wanted, []), str(path), "exec"), space)
    return space[name]  # type: ignore[no-any-return]


def missed(make: Callable[[], str]) -> int:
    return sum(not metrics_private.unusual(f'eshop_x{{a="{make()}"}} 1') for _ in range(TRIES))


def text(length: int, letters: str) -> str:
    return "".join(secrets.choice(letters) for _ in range(length))


class SearchTests(unittest.TestCase):
    def test_every_identifier_of_the_shop_is_found(self) -> None:
        order = from_source(MODULES / "orders" / "domain.py", "new_order_number")
        tracking = from_source(MODULES / "orders" / "domain.py", "simulated_tracking_number")
        recovery = from_source(MODULES / "auth" / "mfa_crypto.py", "new_recovery_code")
        self.assertIn('reference=f"SIM-{digest[:12].upper()}"', (MODULES / "payments" / "simulator.py").read_text(encoding="utf-8"))
        worker = 'worker_id=f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"'
        self.assertIn(worker, (REPO / "backend" / "app" / "worker.py").read_text(encoding="utf-8"))
        kinds: dict[str, Callable[[], str]] = {
            "order number": order, "in a path": lambda: f"/api/v1/orders/{order()}", "small letters": lambda: order().lower(),
            "tracking number": lambda: tracking(order()), "payment reference": lambda: f"SIM-{secrets.token_hex(6).upper()}",
            "recovery code": recovery, "worker name": lambda: f"worker-{secrets.randbelow(99) + 1}-{secrets.token_hex(3)}",
            "short hash of a log": lambda: secrets.token_hex(6), "turn": lambda: secrets.token_hex(12),
        }  # fmt: skip
        for kind, make in kinds.items():
            with self.subTest(kind):
                self.assertEqual(missed(make), 0)

    def test_tokens_without_a_known_form(self) -> None:
        """The few that look like a word are the limit that docs/SECURITY.md 16.1 names."""
        small = string.ascii_lowercase
        limits: dict[str, tuple[Callable[[], str], float]] = {
            "24 small letters and digits": (lambda: text(24, small + string.digits), 0), "24 small letters": (lambda: text(24, small), 0),
            "8 bytes, hexadecimal": (lambda: secrets.token_hex(8), 0), "8 bytes, base32": (lambda: text(13, string.ascii_uppercase + "234567"), 0),
            "16 bytes, base64": (lambda: secrets.token_urlsafe(16), 0.001), "8 bytes, base64": (lambda: secrets.token_urlsafe(8), 0.01),
        }  # fmt: skip
        for kind, (make, share) in limits.items():
            with self.subTest(kind):
                self.assertLessEqual(missed(make), share * TRIES)

    def test_each_planted_example_is_found(self) -> None:
        for kind, value in metrics_private.PLANTED.items():
            self.assertEqual(metrics_private.unusual(f'x{{a="{value}"}} 1'), [value], kind)


class SavedAnswerTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "answers"

    def search(self, *files: Path) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            return metrics_private.main([str(file) for file in files]), shown.getvalue()

    def test_an_answer_is_saved_for_the_owner_only_and_can_be_searched_again(self) -> None:
        file = metrics_private.save(self.folder, "api", 'eshop_x{a="GET"} 1\n', ["a-password-of-20"])
        assert file
        self.assertEqual((stat.S_IMODE(file.stat().st_mode), stat.S_IMODE(self.folder.stat().st_mode)), (0o600, 0o700))
        self.assertEqual(self.search(file)[0], 0)
        for bad in ('eshop_x{a="ES-0123456789"} 1\n', "quokka", ""):
            file.write_text(bad, encoding="utf-8")
            code, shown = self.search(file)
            self.assertEqual(code, 1, bad)
            self.assertNotIn("ES-0123456789", shown)
        self.assertEqual(self.search()[0], 1)

    def test_an_answer_with_a_secret_is_not_saved_and_an_old_one_is_removed(self) -> None:
        old = metrics_private.save(self.folder, "api", "clean", ["a-password-of-20"])
        assert old
        for text, known in (("with a-password-of-20", ["a-password-of-20"]), ("clean", []), ("", ["a-password-of-20"])):
            old.write_text("old", encoding="utf-8")
            self.assertIsNone(metrics_private.save(self.folder, "api", text, known))
            self.assertFalse(old.exists())


if __name__ == "__main__":
    unittest.main()
