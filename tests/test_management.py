"""Run the desktop management path under a disposable Windows profile."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from skilldock import paths
from skilldock.domain.models import OperationRequest
from skilldock.engine import Engine
from skilldock.filesystem import GuardError, RealWriteForbidden
from .helpers import SandboxFixture


class ManagementTests(SandboxFixture):
    def setUp(self):
        super().setUp()
        self.public_skill("one")
        self.public_skill("two")
        self.agent_skill("antigravity", "solo", files={"tools/script": "original"})
        self.bind_link("workbuddy", "two")
        self.agent_dir("codex")
        env = patch.dict(os.environ, USERPROFILE=self.home, LOCALAPPDATA=os.path.join(self.root, "local"))
        env.start()
        self.addCleanup(env.stop)
        self.cfg.mode = "real"
        self.cfg.sim_root = None
        self.cfg.policy = {"allow_real_mutations": True}
        self.eng = Engine(self.cfg, manage=True)

    def request(self, op):
        if op in {"bind", "delete_public"}:
            name = "one" if op == "bind" else "two"
            row = next(r for r in self.eng.rows("public") if r.name == name)
            return OperationRequest(op, package_id=row.package_id, agent_id="workbuddy")
        agent, name = ("workbuddy", "two") if op == "unbind" else ("antigravity", "solo")
        row = next(r for r in self.eng.rows("agent:" + agent) if r.name == name)
        return OperationRequest(op, entry_id=row.entry_id, agent_id="workbuddy")

    def test_batch_owned_from_selection(self):
        import tkinter as tk
        from skilldock.ui.app import SkillDockApp
        from skilldock.executor import execute_plan
        self.agent_skill("antigravity", "one")
        self.agent_skill("antigravity", "two")
        self.eng.refresh()
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        app = SkillDockApp(root, self.eng)
        self.addCleanup(root.after_cancel, app._sash_after_id)
        app.select_scope("agent:antigravity")
        app.table.selection_set([i for i in app.table.get_children() if app._row_by_iid[i].name in ("one", "two")])
        app._on_table_select()
        self.assertTrue(app._can_delete_owned(app._selection()))
        public = self.eng.rows("public")[0]
        self.assertFalse(app._can_delete_owned(app._selection()+[public]))
        with patch.object(app, "_open_plan") as preview:
            app._act_delete_owned()
        req = preview.call_args.args[0]
        self.assertEqual(len(req.entry_ids), 2)
        before = self.snapshot()
        plan = self.eng.plan(req)
        self.assertTrue(plan.executable, plan.conflicts)
        failed = execute_plan(plan, self.eng.guard, fault_injector=lambda i, a: i == 1)
        self.assertEqual(failed.status, "rolled_back")
        self.assertEqual(before, self.snapshot())
        for permanent in (False, True):
            res = self.eng.execute(self.eng.plan(req), permanent=permanent)
            self.assertEqual(res.status, "committed", res.errors)
            self.assertEqual([r.name for r in self.eng.rows("agent:antigravity")], ["solo"])
            self.assertEqual(len(self.eng.rows("public")), 2)
            if not permanent:
                self.assertEqual(self.eng.restore(res.txn_id).status, "committed")
                self.assertEqual(before, self.snapshot())
            else:
                self.assertFalse(Path(self.cfg.archive_dir, res.txn_id).exists())

    def test_operations_round_trip_after_restart(self):
        for op in ("bind", "unbind", "delete_public", "delete_owned", "share", "migrate", "promote"):
            with self.subTest(op=op):
                before = self.snapshot()
                plan = self.eng.plan(self.request(op))
                self.assertTrue(plan.executable, plan.conflicts)
                self.assertEqual(before, self.snapshot())
                result = self.eng.execute(plan)
                self.assertEqual(result.status, "committed", result.errors)
                self.assertNotEqual(before, self.snapshot())
                self.assertEqual(json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))["environment"], "real")
                self.eng = Engine(self.cfg, manage=True)
                restored = self.eng.restore(result.txn_id)
                self.assertEqual(restored.status, "committed", restored.errors)
                self.assertEqual(before, self.snapshot())

    def test_guard_and_stale_plan(self):
        for p in (self.home, os.path.join(self.agent_dir("codex"), ".system"),
                  os.path.join(self.public, "one", "scripts"), os.path.join(self.home, "other")):
            with self.assertRaises(GuardError):
                self.eng.guard.leaf(p)
        plan = self.eng.plan(self.request("delete_public"))
        Path(self.public, "two", "new").write_text("keep")
        before = self.snapshot()
        with self.assertRaises(GuardError):
            self.eng.execute(plan)
        self.assertEqual(before, self.snapshot())
        plan = self.eng.plan(self.request("bind"))
        plan.steps[0].params["link"] = self.home
        with self.assertRaises(GuardError):
            self.eng.execute(plan)
        self.assertEqual(before, self.snapshot())

    def test_restore_keeps_later_bindings(self):
        result = self.eng.execute(self.eng.plan(self.request("promote")))
        row = next(r for r in self.eng.rows("public") if r.name == "solo")
        bind = self.eng.execute(self.eng.plan(OperationRequest("bind", package_id=row.package_id, agent_id="workbuddy")))
        with self.assertRaises(GuardError):
            self.eng.restore(result.txn_id)
        self.assertTrue(Path(self.agent_dir("workbuddy"), "solo", "SKILL.md").is_file())
        self.eng.restore(bind.txn_id)
        self.assertEqual(self.eng.restore(result.txn_id).status, "committed")

    def test_failed_commit_rolls_back_real_directory(self):
        from skilldock.filesystem import Transaction
        for op in ("bind", "unbind", "delete_public", "delete_owned", "share", "migrate", "promote"):
            with self.subTest(op=op), patch.object(Transaction, "write_manifest", side_effect=OSError("disk full")):
                before = self.snapshot()
                result = self.eng.execute(self.eng.plan(self.request(op)))
                self.assertEqual(result.status, "rolled_back", result.errors)
                self.assertEqual(before, self.snapshot())

    def test_other_window_cannot_commit(self):
        plan = self.eng.plan(self.request("bind"))
        with self.eng.guard.exclusive(), self.assertRaises(GuardError):
            self.eng.execute(plan)

    def test_protected_native_and_disabled(self):
        req = self.request("bind")
        req.agent_id = "codex"
        self.assertFalse(self.eng.plan(req).executable)
        self.cfg.policy["allow_real_mutations"] = False
        eng = Engine(self.cfg, manage=True)
        plan = eng.plan(self.request("bind"))
        self.assertFalse(plan.executable)
        with self.assertRaises(RealWriteForbidden):
            eng.execute(plan)

    def test_ui_cancel_then_confirm(self):
        import tkinter as tk
        from skilldock.ui.app import SkillDockApp
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        app = SkillDockApp(root, self.eng)
        self.addCleanup(root.after_cancel, app._sash_after_id)
        dlg = app.open_plan_dialog(self.eng.plan(self.request("bind")))
        link = os.path.join(self.agent_dir("workbuddy"), "one")
        with patch("tkinter.messagebox.askyesno", side_effect=[False, True]), patch("tkinter.messagebox.showinfo"), patch("tkinter.messagebox.showerror") as err:
            dlg.exec_btn.invoke()
            self.assertFalse(paths.lexists(link))
            dlg.exec_btn.invoke()
            err.assert_not_called()
            self.assertEqual(paths.link_kind(link), "junction")
