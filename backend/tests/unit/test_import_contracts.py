"""The import-linter contracts enforce ARCHITECTURE 3.3 and cannot be weakened unnoticed.

The allow-table is read from the "Calls modules" column of ARCHITECTURE 3.3. Every ordered pair
of modules that the table does not allow must be forbidden at package level by a contract, and
every contract is pinned: a change to `[tool.importlinter]` must also change `PINNED` below, so
that a removed or weakened rule shows up twice in review.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

BACKEND = Path(__file__).resolve().parents[2]
ARCHITECTURE = BACKEND.parent / "docs" / "ARCHITECTURE.md"
MODULES = sorted(p.parent.name for p in (BACKEND / "app" / "modules").glob("*/__init__.py"))
Contract = dict[str, Any]


def allow_table() -> dict[str, set[str]]:
    """Module -> the modules it may call."""
    text = ARCHITECTURE.read_text()
    section = text.split("### 3.3 Domain Modules")[1].split("### 3.4")[0]
    table: dict[str, set[str]] = {}
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split(" | ")]
        if line.startswith("|") and len(cells) == 4 and cells[0].islower():
            calls = re.sub(r"\(.*?\)", "", cells[3])
            table[cells[0]] = {name.strip() for name in calls.split(",") if name.strip()}
    return table


def config() -> dict[str, Any]:
    with (BACKEND / "pyproject.toml").open("rb") as handle:
        section: dict[str, Any] = tomllib.load(handle)["tool"]["importlinter"]
    return section


def disallowed_pairs() -> list[tuple[str, str]]:
    table = allow_table()
    return [(a, b) for a, b in itertools.permutations(MODULES, 2) if b not in table[a]]


def covers(contract: Contract, source: str, target: str) -> bool:
    """A whole-package ban without exceptions; anything narrower does not count."""
    return (
        contract["type"] == "forbidden"
        and not contract.get("ignore_imports")
        and f"app.modules.{source}" in contract["source_modules"]
        and f"app.modules.{target}" in contract["forbidden_modules"]
    )


def uncovered(contracts: list[Contract]) -> list[tuple[str, str]]:
    return [p for p in disallowed_pairs() if not any(covers(c, *p) for c in contracts)]


def digest(contract: Contract) -> str:
    return hashlib.sha256(json.dumps(contract, sort_keys=True).encode()).hexdigest()[:12]


def test_the_allow_table_names_every_module() -> None:
    table = allow_table()
    assert sorted(table) == MODULES
    assert set().union(*table.values()) <= set(MODULES)


def test_every_disallowed_module_pair_has_a_package_level_contract() -> None:
    assert len(disallowed_pairs()) > 50  # the table was really parsed
    assert uncovered(config()["contracts"]) == []


@pytest.mark.parametrize("module", MODULES)
def test_the_pair_check_notices_a_missing_or_excepted_contract(module: str) -> None:
    contracts = config()["contracts"]
    removed = [c for c in contracts if c.get("source_modules") != [f"app.modules.{module}"]]
    assert any(source == module for source, _ in uncovered(removed))
    excepted = copy.deepcopy(contracts)
    for contract in excepted:
        if contract.get("source_modules") == [f"app.modules.{module}"]:
            contract["ignore_imports"] = [f"app.modules.{module}.** -> app.modules.**"]
    assert any(source == module for source, _ in uncovered(excepted))


def test_no_contract_was_removed_or_changed() -> None:
    """Deliberate change? Explain it in the pull request and copy the new digest to `PINNED`."""
    section = config()
    contracts = section.pop("contracts")
    assert section == {"root_package": "app", "include_external_packages": True}
    assert len({c["name"] for c in contracts}) == len(contracts)
    assert {c["name"]: digest(c) for c in contracts} == PINNED


# One disallowed import per module (two for some), in the spellings that occur in the code.
# Nine of them were accepted by lint-imports before the pair contracts existed.
PLANTED = [
    ("auth", "catalog", "from app.modules.catalog.service import CatalogService"),
    ("users", "payments", "import app.modules.payments"),
    ("catalog", "users", "from app.modules.users import UsersService"),
    ("imports", "cart", "from app.modules import cart"),
    ("inventory", "auth", "from app.modules.auth.dependencies import CurrentSession"),
    ("cart", "payments", "from app.modules.payments.service import PaymentsService"),
    ("orders", "ai", "from app.modules.ai.router import router"),
    ("payments", "ai", "def late() -> None:\n    import app.modules.ai.graph"),
    ("admin", "payments", "from app.modules.payments import PaymentsService"),
    ("ai", "users", "from app.modules.users import UsersService"),
    ("notifications", "catalog", "from app.modules.catalog import CatalogLookup"),
    ("users", "inventory", "from app.modules.inventory import InventoryService"),
]


def test_lint_imports_reports_planted_violations(tmp_path: Path) -> None:
    shutil.copytree(BACKEND / "app", tmp_path / "app", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(BACKEND / "pyproject.toml", tmp_path)
    for source, _, statement in PLANTED:
        with (tmp_path / "app" / "modules" / source / "__init__.py").open("a") as handle:
            handle.write(f"\n{statement}\n")
    lint = Path(sys.executable).with_name("lint-imports")
    result = subprocess.run(  # noqa: S603 - fixed local tool, no untrusted input
        [str(lint), "--no-cache"], cwd=tmp_path, capture_output=True, text=True, timeout=120
    )
    assert result.returncode != 0
    report = " ".join(result.stdout.split())  # long lines are wrapped
    for source, target, _ in PLANTED:
        assert f"app.modules.{source} is not allowed to import app.modules.{target}" in report


PINNED: dict[str, str] = {
    "The Watchdog imports no business module, provider or entry point": "6265fef1ef98",
    "Nothing depends on the Watchdog": "42a4b09d6edd",
    "Prometheus and OpenTelemetry are imported only by the telemetry package": "8a8822967e4a",
    "Only the composition root uses the telemetry implementation": "c3943c2a603b",
    "Layered architecture (ARCHITECTURE 3.2)": "7980b7881020",
    "API layer must not import integrations directly": "5d4ad261ea9b",
    "Catalog uses only the public inventory interface": "f12a065ec977",
    "Inventory does not depend on other modules": "51e51ee33457",
    "Other modules use only the public users interface": "e0c28785fd63",
    "Users does not depend on other modules": "a60da7d28eb2",
    "Cart uses only public catalog and inventory interfaces": "1530283db6a8",
    "AI uses only public module interfaces": "3738c008360f",
    "Foundation modules do not depend on cart": "f8054958d028",
    "Payments does not depend on other modules": "96bcf0657768",
    "Orders use only public module interfaces": "c3ede185f533",
    "Other modules do not depend on orders": "174ee225a4fa",
    "No module depends on admin": "a4f58784e2ec",
    "Admin uses only public module interfaces": "ef96b4d18259",
    "Audit table is private to the audit component": "8cd4f6baa7fa",
    "Job runner tables and repository are private to the jobs component": "283d4c5e4d3b",
    "Platform does not import integrations or modules": "f87454ce1125",
    "Integrations do not import modules or the API": "c2a6679c4e3a",
    "Imports use only public catalog, inventory and admin interfaces": "6993e22f6621",
    "No module depends on imports": "72062fbe5a78",
    "Notification table is private to the notifications component": "cec5c2548756",
    "No module depends on notifications": "48484b97d471",
    "Notifications use only the public auth interface": "3bf9391f060a",
    "Core does not depend on entry points": "7fb597ebbd39",
    "The worker health check stays free of the application": "b5fc07fa8030",
    "anthropic is imported only by the Anthropic adapter": "0b498085bdfb",
    "mcp is imported only by the MCP integration package": "d5f4067d8bd8",
    "langgraph and langchain are imported only by the AI module": "6b4c9089a358",
    "Application code never imports httpx, langsmith or the LangGraph SDK": "b0ebd5890920",
    "admin calls only its listed modules (ARCHITECTURE 3.3)": "e0a38fdc14e9",
    "ai calls only its listed modules (ARCHITECTURE 3.3)": "23504dac7d3e",
    "auth calls only its listed modules (ARCHITECTURE 3.3)": "51dcb44af002",
    "cart calls only its listed modules (ARCHITECTURE 3.3)": "69700c7f9621",
    "catalog calls only its listed modules (ARCHITECTURE 3.3)": "1d28f4540229",
    "imports calls only its listed modules (ARCHITECTURE 3.3)": "141243dc5ee4",
    "inventory calls only its listed modules (ARCHITECTURE 3.3)": "7c627b9154b4",
    "notifications calls only its listed modules (ARCHITECTURE 3.3)": "1610580f46f9",
    "orders calls only its listed modules (ARCHITECTURE 3.3)": "48742d34e088",
    "payments calls only its listed modules (ARCHITECTURE 3.3)": "7267c15cc314",
    "users calls only its listed modules (ARCHITECTURE 3.3)": "8bc49ca82a15",
}
