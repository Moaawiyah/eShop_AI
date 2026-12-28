"""The choice of migrations for the cluster proofs (SHOP-086), with the real files and with later ones."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs import migrations as proof
from cluster_proofs.core import Report
from cluster_proofs.schema_versions import VERSIONS, before_the_last_table, migrations


class MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        for path in VERSIONS.glob("[0-9]*.py"):
            shutil.copy(path, self.folder)

    def add(self, revision: str, before: str, statement: str) -> None:
        text = f'revision: str = "{revision}"\ndown_revision: str | None = "{before}"\ndef upgrade() -> None:\n    """New."""\n    {statement}\n'
        (self.folder / f"{revision}_new.py").write_text(text, encoding="utf-8")

    def test_the_real_files_are_one_chain_and_the_repeated_one_creates_a_table(self) -> None:
        chain = migrations()
        self.assertEqual([m.revision for m in chain], sorted(path.name.split("_")[0] for path in VERSIONS.glob("[0-9]*.py")))
        repeated = next(m.revision for m in chain if m.before == before_the_last_table())
        [file] = VERSIONS.glob(f"{repeated}_*.py")
        self.assertRegex(file.read_text(encoding="utf-8").split("def upgrade() -> None:")[1].strip(), r"^op\.create_table\(")

    def test_later_migrations_do_not_break_the_choice(self) -> None:
        now, head = before_the_last_table(), migrations()[-1].revision
        self.add("9001", head, 'op.execute("GRANT SELECT ON products TO x")')
        self.assertEqual((before_the_last_table(self.folder), migrations(self.folder)[-1].revision), (now, "9001"))
        self.add("9002", "9001", 'op.create_table("x")')
        self.assertEqual(before_the_last_table(self.folder), "9001")

    def test_a_second_branch_is_refused(self) -> None:
        for before in ("no such revision", migrations()[-1].before or ""):
            with self.subTest(before=before):
                self.add("9001", before, "pass")
                with self.assertRaisesRegex(RuntimeError, "not one chain"):
                    migrations(self.folder)

    def test_the_proof_goes_back_before_the_table_and_then_to_the_newest(self) -> None:
        head = migrations()[-1].revision
        with mock.patch.multiple(proof, set_version=mock.DEFAULT, deploy=mock.DEFAULT, workloads=mock.Mock(return_value={}),
                                 job_log=mock.Mock(return_value=""), admin=mock.Mock(), works=mock.Mock(return_value=(True, ""))) as fakes:  # fmt: skip
            proof.prove_failure(mock.Mock(), Report(), mock.Mock(), head, "tag")
        self.assertEqual([call.args[1] for call in fakes["set_version"].call_args_list], [before_the_last_table(), head])


if __name__ == "__main__":
    unittest.main()
