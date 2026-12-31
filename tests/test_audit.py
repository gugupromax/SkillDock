"""Regression checks for the 0.1.1 trial. No production skill writes."""
import os
from pathlib import Path
from unittest.mock import patch

from scripts.verify_portable import _tree_state
from skilldock import hashing, paths
from skilldock.domain.models import OperationRequest
from skilldock.filesystem import Transaction, WriteGuard
from skilldock.sandbox import seed_sandbox
from .helpers import SandboxFixture


class AuditTests(SandboxFixture):
    def test_unowned_reset_and_redirected_root_refused(self):
        keep = Path(self.home, "keep")
        keep.write_text("keep")
        with self.assertRaises(PermissionError):
            seed_sandbox(self.root, reset=True)
        alias = Path(self.root, "alias")
        self.junction(str(alias), self.home)
        with self.assertRaises(PermissionError):
            seed_sandbox(str(alias / "child"))
        self.assertEqual(keep.read_text(), "keep")
        self.assertFalse(Path(self.home, "child").exists())

    def test_marker_bound_to_location(self):
        root = Path(self.root, "trial")
        seed_sandbox(str(root))
        seed_sandbox(str(root), reset=True)
        moved = root.rename(root.with_name("moved"))
        with self.assertRaises(PermissionError):
            seed_sandbox(str(moved), reset=True)

    def test_restore_rejects_later_edits(self):
        self.agent_skill("codex", "sample")
        eng = self.engine()
        row = self.row("agent:codex", "sample")
        result = eng.execute(eng.plan(OperationRequest(op="promote", entry_id=row.entry_id)))
        self.assertEqual(result.status, "committed", result.errors)
        new = Path(self.public, "sample", "later.txt")
        new.write_text("keep")
        before = self.snapshot()
        self.assertEqual(eng.restore(result.txn_id).status, "rolled_back")
        self.assertEqual(before, self.snapshot())
        self.assertEqual(new.read_text(), "keep")
        new.unlink()
        self.assertEqual(eng.restore(result.txn_id).status, "committed")

    def test_manifest_replace_failure_rolls_back(self):
        self.agent_dir("workbuddy")
        self.public_skill("one")
        eng = self.engine()
        row = self.row("public", "one")
        result = eng.execute(eng.plan(OperationRequest(op="bind", package_id=row.package_id, agent_id="workbuddy")))
        before = self.snapshot()
        with patch("os.replace", side_effect=OSError("locked")):
            self.assertEqual(eng.restore(result.txn_id).status, "rolled_back")
        self.assertEqual(before, self.snapshot())
        self.assertEqual(eng.restore(result.txn_id).status, "committed")

    def test_restore_rejects_changed_target(self):
        self.agent_dir("workbuddy")
        self.public_skill("one")
        other = self.public_skill("two")
        eng = self.engine()
        row = self.row("public", "one")
        result = eng.execute(eng.plan(OperationRequest(op="bind", package_id=row.package_id, agent_id="workbuddy")))
        self.assertEqual(result.status, "committed", result.errors)
        link = os.path.join(self.agent_dir("workbuddy"), "one")
        paths.remove_link(link)
        self.junction(link, other)
        self.assertEqual(eng.restore(result.txn_id).status, "rolled_back")
        self.assertTrue(paths.same_path(paths.read_link_target(link), other))

    def test_failed_repoint_restores_old_junction(self):
        old = self.public_skill("old")
        new = self.public_skill("new")
        link = self.bind_link("workbuddy", "old")
        tx = Transaction(WriteGuard(self.root), self.cfg.archive_dir, "test")
        with patch.object(paths, "create_junction", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                tx.repoint_link(link, old, new)
            self.assertFalse(tx.rollback()[1])
        self.assertTrue(paths.same_path(paths.read_link_target(link), old))

    def test_full_copy_and_partial_copy_failure(self):
        src = self.public_skill("pkg", files={"node_modules/lib/a.js":"value", ".git/HEAD":"ref"})
        Path(src, "empty").mkdir()
        dst = Path(self.root, "stage")
        copy = hashing.shutil.copy2
        def fail_second(source, target):
            if source.endswith("SKILL.md"):
                raise OSError("full")
            return copy(source, target)
        with patch.object(hashing.shutil, "copy2", side_effect=fail_second) as call:
            with self.assertRaises(OSError):
                hashing.copy_tree_plain(src, dst)
            self.assertGreater(call.call_count, 1)
        self.assertFalse(dst.exists())
        hashing.copy_tree_plain(src, dst)
        self.assertTrue((dst / "empty").is_dir())
        self.assertEqual((dst / "node_modules/lib/a.js").read_text(), "value")
        self.assertEqual((dst / ".git/HEAD").read_text(), "ref")
        self.assertEqual(_tree_state(src), _tree_state(str(dst)))
        (dst / "empty").rmdir()
        self.assertNotEqual(_tree_state(src), _tree_state(str(dst)))

    def test_content_change_without_rename_detected(self):
        src = self.public_skill("pkg", files={"nested/data":"one"})
        before = _tree_state(src)
        Path(src, "nested/data").write_text("two")
        self.assertNotEqual(before, _tree_state(src))

    def test_real_mode_scan_and_preview_never_write(self):
        self.public_skill("sample")
        self.cfg.mode = "real"
        self.cfg.sim_root = None
        from skilldock.filesystem import RealWriteForbidden
        import builtins
        original = builtins.open
        def readonly(path, mode="r", *args, **kw):
            if any(c in mode for c in "wax+"):
                raise AssertionError("unexpected write")
            return original(path, mode, *args, **kw)
        with patch("builtins.open", side_effect=readonly), patch("os.rename", side_effect=AssertionError), patch("os.remove", side_effect=AssertionError):
            eng = self.engine()
            row = self.row("public", "sample")
            plan = eng.plan(OperationRequest(op="delete_public", package_id=row.package_id))
            self.assertFalse(plan.executable)
            with self.assertRaises(RealWriteForbidden):
                eng.execute(plan)
            with self.assertRaises(RealWriteForbidden):
                eng.restore("trial")
