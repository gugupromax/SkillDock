import os
from pathlib import Path
from unittest.mock import patch

from skilldock import paths
from skilldock.domain.models import OperationRequest
from skilldock.engine import Engine
from skilldock.executor import execute_plan, restore_transaction
from skilldock.filesystem import GuardError
from .helpers import SandboxFixture


class ProjectMigrationTests(SandboxFixture):
    def setUp(self):
        super().setUp()
        self.public_skill("demo", files={"scripts/tool.txt": "sample"})
        self.bind_link("workbuddy", "demo")
        self.bind_link("antigravity", "demo")
        self.project = self.cfg.projects[0]
        self.root_dir = Path(self.project.root)
        self.root_dir.mkdir(parents=True)
        self.dest = self.root_dir / ".agents" / "skills" / "demo"
        self.eng = Engine(self.cfg)
        self.req = OperationRequest("to_project", package_id=self.eng.rows("public")[0].package_id,
                                    project_id=self.project.id, agent_id="codex")

    def management(self):
        env = patch.dict(os.environ, USERPROFILE=self.home, LOCALAPPDATA=os.path.join(self.root, "local"))
        env.start()
        self.addCleanup(env.stop)
        self.cfg.mode = "real"
        self.cfg.sim_root = None
        self.cfg.policy = {"allow_real_mutations": True}
        self.eng = Engine(self.cfg, manage=True)

    def test_delete_project_original(self):
        entity = self.make_skill(str(self.root_dir / ".workbuddy/skills/report"), name="report", description="test")
        self.management()
        before = self.snapshot()
        row = self.eng.project_rows("project:"+self.project.id, True)[0]
        req = OperationRequest("delete_owned", entry_id=row.entry_id)
        plan = self.eng.plan(req)
        self.assertTrue(plan.executable, plan.conflicts)
        import tkinter as tk
        from types import SimpleNamespace
        from skilldock.ui.dialogs import PlanDialog
        root = tk.Tk()
        root.update()
        self.addCleanup(root.destroy)
        dialog = PlanDialog(root, SimpleNamespace(engine=self.eng), plan)
        dialog.geometry("720x600")
        dialog.update()
        notes = dialog.notes_text
        self.assertTrue(notes.winfo_ismapped())
        self.assertGreater(notes.winfo_height(), 50)
        self.assertIn(plan.manifest_path, notes.get("1.0", "end"))
        notes.yview_moveto(1)
        dialog.update()
        self.assertIsNotNone(notes.dlineinfo("end-1c"))
        self.assertLess(notes.winfo_rooty()+notes.winfo_height(), dialog.exec_btn.winfo_rooty())
        dialog.close()
        result = self.eng.execute(plan)
        self.assertEqual(result.status, "committed", result.errors)
        self.assertFalse(paths.lexists(entity))
        restored = self.eng.restore(result.txn_id)
        self.assertEqual(restored.status, "committed", restored.errors)
        self.assertEqual(before, self.snapshot())
        result = self.eng.execute(self.eng.plan(req), permanent=True)
        self.assertEqual(result.status, "committed", result.errors)
        self.assertFalse(paths.lexists(entity))
        self.assertFalse(Path(self.cfg.archive_dir, result.txn_id).exists())

    def test_project_delete_chain_rollback(self):
        from skilldock.config import EntryDirConfig
        self.project.entry_dirs.append(EntryDirConfig("claude_code", ".claude/skills", "Claude"))
        entity, link = self.project_skill(self.project.id, "notes")
        self.junction(str(self.root_dir / ".claude/skills/notes"), link)
        self.management()
        before = self.snapshot()
        row = next(r for r in self.eng.project_rows("project:"+self.project.id, True) if r.kind=="entity")
        plan = self.eng.plan(OperationRequest("delete_owned", entry_id=row.entry_id))
        self.assertTrue(plan.executable, plan.conflicts)
        failed = execute_plan(plan, self.eng.guard, fault_injector=lambda i, a: a=="write_manifest")
        self.assertEqual(failed.status, "rolled_back", failed.errors)
        self.assertEqual(before, self.snapshot())
        result = self.eng.execute(plan)
        self.assertEqual(result.status, "committed", result.errors)
        self.assertFalse(paths.lexists(entity) or paths.lexists(link))
        restored = self.eng.restore(result.txn_id)
        self.assertEqual(restored.status, "committed", restored.errors)
        self.assertEqual(before, self.snapshot())

    def test_batch_delete_owned_project(self):
        self.batch()
        before = self.snapshot()
        rows = self.eng.project_rows("project:proj-alpha", True)
        req = OperationRequest("delete_owned", entry_ids=tuple(r.entry_id for r in rows))
        self.assertFalse(self.eng.plan(req).executable)
        req.entry_ids = tuple(r.entry_id for r in rows if r.kind=="entity")
        plan = self.eng.plan(req)
        self.assertTrue(plan.executable, plan.conflicts)
        result = self.eng.execute(plan)
        self.assertEqual(result.status, "committed", result.errors)
        self.assertFalse(self.eng.rows("project:proj-alpha"))
        restored = self.eng.restore(result.txn_id)
        self.assertEqual(restored.status, "committed", restored.errors)
        self.assertEqual(before, self.snapshot())

    def test_batch_unbind_links(self):
        from skilldock.config import EntryDirConfig
        self.project.entry_dirs.append(EntryDirConfig("claude_code", ".claude/skills", "Claude"))
        targets = []
        for name in ("note", "notes"):
            entity, wb = self.project_skill(self.project.id, name)
            path = str(self.root_dir / ".claude/skills" / name)
            self.junction(path, entity)
            targets.append((path, entity, wb))
        self.management()
        before = self.snapshot()
        rows = self.eng.project_rows("project:"+self.project.id, True)
        ids = tuple(r.entry_id for r in rows if r.path in [t[0] for t in targets])
        self.assertEqual(len(ids), 2)
        entity_id = next(r.entry_id for r in rows if r.kind == "entity")
        self.assertFalse(self.eng.plan(OperationRequest("unbind", entry_ids=ids+(entity_id,))).executable)
        req = OperationRequest("unbind", entry_ids=ids)
        plan = self.eng.plan(req)
        self.assertTrue(plan.executable, plan.conflicts)
        failure = execute_plan(plan, self.eng.guard, fault_injector=lambda i, a: i == 3)
        self.assertEqual(failure.status, "rolled_back")
        self.assertEqual(before, self.snapshot())
        for permanent in (False, True):
            result = self.eng.execute(self.eng.plan(req), permanent=permanent)
            self.assertEqual(result.status, "committed", result.errors)
            for path, entity, wb in targets:
                self.assertFalse(paths.lexists(path))
                self.assertTrue(paths.is_dir(entity) and paths.is_dir(wb))
            if not permanent:
                self.assertEqual(len(self.eng.archive_records()), 1)
                restored = self.eng.restore(result.txn_id)
                self.assertEqual(restored.status, "committed", restored.errors)
                self.assertEqual(before, self.snapshot())
            else:
                self.assertFalse(Path(self.cfg.archive_dir, result.txn_id).exists())

    def test_project_permanent_dialog(self):
        from skilldock.config import EntryDirConfig
        self.project.entry_dirs.append(EntryDirConfig("claude_code", ".claude/skills", "Claude"))
        entity, wb = self.project_skill(self.project.id, "note")
        claude = str(self.root_dir / ".claude/skills/note")
        self.junction(claude, entity)
        self.management()
        before = self.snapshot()
        row = next(r for r in self.eng.project_rows("project:"+self.project.id, True)
                   if paths.same_path(r.path, claude))
        plan = self.eng.plan(OperationRequest("unbind", entry_id=row.entry_id))
        self.assertTrue(plan.executable, plan.conflicts)
        import tkinter as tk
        from types import SimpleNamespace
        from skilldock.ui.dialogs import PlanDialog
        root = tk.Tk()
        root.update()
        self.addCleanup(root.destroy)
        dialog = PlanDialog(root, SimpleNamespace(engine=self.eng, after_execution=lambda r: None), plan)
        dialog.update()
        self.assertEqual(dialog.exec_btn.cget("text"), "暂时归档")
        self.assertEqual(dialog.purge_btn.cget("text"), "彻底删除")
        self.assertTrue(dialog.purge_btn.winfo_ismapped())
        with patch("skilldock.ui.dialogs.messagebox.askyesno", return_value=False):
            dialog.purge_btn.invoke()
        self.assertEqual(before, self.snapshot())
        with patch("skilldock.ui.dialogs.messagebox.askyesno", return_value=True), patch("skilldock.ui.dialogs.messagebox.showinfo"), patch("skilldock.ui.dialogs.messagebox.showerror"):
            dialog.purge_btn.invoke()
        self.assertEqual(dialog.result.status, "committed", dialog.result.errors)
        self.assertFalse(paths.lexists(claude))
        self.assertTrue(paths.is_dir(wb) and paths.is_dir(entity))
        self.assertFalse(Path(self.cfg.archive_dir, plan.txn_id).exists())

    def test_unbind_project_roundtrip(self):
        from skilldock.config import EntryDirConfig
        self.project.entry_dirs.append(EntryDirConfig("claude_code", ".claude/skills", "Claude"))
        entity, wb = self.project_skill(self.project.id, "note")
        claude = str(self.root_dir / ".claude/skills/note")
        self.junction(claude, entity)
        self.management()
        before = self.snapshot()
        row = next(r for r in self.eng.project_rows("project:"+self.project.id, True)
                   if paths.same_path(r.path, claude))
        plan = self.eng.plan(OperationRequest("unbind", entry_id=row.entry_id))
        self.assertTrue(plan.executable, plan.conflicts)
        result = self.eng.execute(plan)
        self.assertEqual(result.status, "committed", result.errors)
        self.assertFalse(paths.lexists(claude))
        self.assertTrue(paths.is_dir(wb) and paths.is_dir(entity))
        restored = self.eng.restore(plan.txn_id)
        self.assertEqual(restored.status, "committed", restored.errors)
        self.assertEqual(before, self.snapshot())

    def test_managed_roundtrip(self):
        self.management()
        before = self.snapshot()
        plan = self.eng.plan(self.req)
        self.assertTrue(plan.executable, plan.conflicts)
        self.assertEqual(before, self.snapshot())
        self.assertTrue({"codex", "dsh", "antigravity", "workbuddy"} <= {a["agent_id"] for a in plan.affected_agents})
        result = self.eng.execute(plan)
        self.assertEqual("committed", result.status, result.errors)
        self.assertEqual("sample", (self.dest/"scripts/tool.txt").read_text())
        self.assertFalse(self.eng.rows("public"))
        for agent in ("workbuddy", "antigravity", "codex", "dsh"):
            self.assertFalse(self.eng.rows("agent:" + agent))
        rows = self.eng.rows("project:" + self.project.id)
        self.assertTrue(self.eng.detail(rows[0])["project_local"])
        with self.assertRaises(GuardError):
            self.eng.guard.leaf(str(self.dest))
        self.eng = Engine(self.cfg, manage=True)
        res = self.eng.restore(result.txn_id)
        self.assertEqual("committed", res.status, res.errors)
        self.assertEqual(before, self.snapshot())

    def test_fault_at_every_step_and_restore(self):
        self.management()
        plan = self.eng.plan(self.req)
        before = self.snapshot()
        for step in plan.steps:
            with self.subTest(step=step.action):
                res = execute_plan(plan, self.eng.guard, fault_injector=lambda i, a: i == step.index)
                self.assertEqual(res.status, "rolled_back", res.errors)
                self.assertEqual(before, self.snapshot())
        result = self.eng.execute(plan)
        self.assertEqual(result.status, "committed")
        migrated = self.snapshot(self.root)
        for index in range(4):
            with self.subTest(restore=index):
                res = restore_transaction(self.cfg.archive_dir, result.txn_id, self.eng.guard,
                                          fault_injector=lambda i, a: i == index)
                self.assertEqual(res.status, "rolled_back", res.errors)
                self.assertEqual(migrated, self.snapshot(self.root))

    def test_project_cannot_escape_or_overwrite(self):
        self.req.project_id = "unknown"
        self.assertFalse(self.eng.plan(self.req).executable)
        self.req.project_id = self.project.id
        self.req.agent_id = "dsh"
        self.assertFalse(self.eng.plan(self.req).executable)
        self.req.agent_id = "codex"
        self.project.entry_dirs[0].rel_path = "../other"
        self.assertFalse(self.eng.plan(self.req).executable)
        self.project.entry_dirs[0].rel_path = ".agents/skills"
        self.dest.mkdir(parents=True)
        self.assertFalse(self.eng.plan(self.req).executable)
        self.req.agent_id = "workbuddy"
        self.assertFalse(self.eng.plan(self.req).executable)

    def test_junction_project_rejected(self):
        self.management()
        self.junction(str(self.root_dir/".agents"), self.public)
        self.assertFalse(self.eng.plan(self.req).executable)

    def test_occupied_after_preview(self):
        self.management()
        plan = self.eng.plan(self.req)
        self.dest.mkdir(parents=True)
        before = self.snapshot()
        with self.assertRaises(GuardError):
            self.eng.execute(plan)
        self.assertEqual(before, self.snapshot())

    def test_modified_project_blocks_restore(self):
        self.management()
        res = self.eng.execute(self.eng.plan(self.req))
        (self.dest/"user.txt").write_text("keep")
        before = self.snapshot()
        self.assertNotEqual(self.eng.restore(res.txn_id).status, "committed")
        self.assertEqual(before, self.snapshot())

    def test_sandbox_workbuddy(self):
        self.req.agent_id = "workbuddy"
        before = self.snapshot()
        res = self.eng.execute(self.eng.plan(self.req))
        self.assertEqual(res.status, "committed", res.errors)
        self.assertTrue((self.root_dir/".workbuddy/skills/demo/SKILL.md").is_file())
        self.assertEqual(self.eng.restore(res.txn_id).status, "committed")
        self.assertEqual(before, self.snapshot())

    def test_real_cross_volume_roundtrip_when_available(self):
        import tempfile
        sandbox = Path(__file__).resolve().parents[1] / "sandbox"
        if not sandbox.is_dir() or sandbox.drive.lower() == Path(self.home).drive.lower():
            self.skipTest("需要另一分区的项目沙箱")
        self.management()
        with tempfile.TemporaryDirectory(dir=sandbox) as folder:
            self.project.root = folder
            self.eng.refresh()
            before = self.snapshot()
            res = self.eng.execute(self.eng.plan(self.req))
            self.assertEqual(res.status, "committed", res.errors)
            self.assertTrue((Path(folder)/".agents/skills/demo/SKILL.md").is_file())
            restored = Engine(self.cfg, manage=True).restore(res.txn_id)
            self.assertEqual(restored.status, "committed", restored.errors)
            self.assertEqual(before, self.snapshot())
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_occupied_public_during_restore(self):
        self.management()
        result = self.eng.execute(self.eng.plan(self.req))
        self.public_skill("demo", description="new package")
        before = self.snapshot()
        res = self.eng.restore(result.txn_id)
        self.assertEqual(res.status, "rolled_back", res.errors)
        self.assertEqual(before, self.snapshot())

    def test_cancel_and_confirm_in_simulated_profile(self):
        import tkinter as tk
        from skilldock.ui.app import SkillDockApp
        self.management()
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        app = SkillDockApp(root, self.eng)
        self.addCleanup(root.after_cancel, app._sash_after_id)
        dlg = app.open_plan_dialog(self.eng.plan(self.req))
        before = self.snapshot()
        with patch("tkinter.messagebox.askyesno", side_effect=[False, True]), patch("tkinter.messagebox.showinfo"):
            dlg.exec_btn.invoke()
            self.assertEqual(self.snapshot(), before)
            dlg.exec_btn.invoke()
            self.assertEqual(dlg.result.status, "committed")
            self.assertEqual(app.current_scope, "project:" + self.project.id)
            self.assertEqual(app._selected_row.name, "demo")

    def test_add_project_inside_picker(self):
        import tkinter as tk
        from skilldock.ui.dialogs import ProjectPickerDialog
        self.cfg.projects.clear()
        self.eng.refresh()
        directory = self.root_dir.parent / "新项目"
        directory.mkdir()
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        dlg = ProjectPickerDialog(root, self.eng, "demo")
        self.assertTrue(dlg.ok.instate(["disabled"]))
        with patch("tkinter.filedialog.askdirectory", side_effect=["", str(directory), str(directory)]):
            dlg.add_btn.invoke()
            self.assertFalse(dlg.projects_changed)
            dlg.add_btn.invoke()
            dlg.add_btn.invoke()
        self.assertEqual(len(dlg.projects), 1)
        self.assertEqual(dlg.project.current(), 0)
        self.assertTrue(dlg.ok.instate(["disabled"]))
        self.assertEqual(len(dlg.targets), 3)
        dlg.tree.selection_set(dlg.tree.get_children()[0])
        dlg._preview()
        dlg.ok.invoke()
        pid, aid = dlg.result
        self.assertEqual(self.eng.scan.project(pid).root, str(directory))
        self.assertEqual(aid, "codex")
        self.req.project_id = pid
        self.assertTrue(self.eng.plan(self.req).executable)
        self.assertEqual(list(directory.iterdir()), [])
        self.assertTrue(Path(self.public, "demo", "SKILL.md").is_file())

    def test_failed_registration_not_retained(self):
        folder = self.root_dir.parent / "other"
        folder.mkdir()
        with patch("skilldock.engine.save_overlay", side_effect=OSError("failed")), self.assertRaises(OSError):
            self.eng.project_for_migration(str(folder))
        self.assertFalse(self.eng.overlay.get("added"))
        self.assertFalse(any(p.root == str(folder) for p in self.cfg.projects))

    def batch(self):
        self.project_skill("proj-alpha", "foo")
        self.project_skill("proj-alpha", "bar")
        Path(self.cfg.projects[1].root).mkdir(parents=True, exist_ok=True)
        self.management()
        rows = self.eng.rows("project:proj-alpha") + self.eng.rows("public")
        return OperationRequest("to_project", package_ids=tuple(r.package_id for r in rows),
                                agent_id="codex", project_id="proj-beta")

    def test_batch_roundtrip(self):
        req = self.batch()
        plan = self.eng.plan(req)
        self.assertTrue(plan.executable, plan.conflicts)
        self.assertEqual(sum(s.action=="rename" for s in plan.steps), 3)
        self.assertEqual(sum(s.action=="write_manifest" for s in plan.steps), 1)
        before = self.snapshot()
        result = self.eng.execute(plan)
        self.assertEqual(result.status,"committed",result.errors)
        self.assertEqual(len(self.eng.rows("project:proj-beta")), 3)
        self.assertFalse(self.eng.rows("project:proj-alpha"))
        restored = Engine(self.cfg, manage=True).restore(result.txn_id)
        self.assertEqual(restored.status, "committed",restored.errors)
        self.assertEqual(before,self.snapshot())

    def test_batch_atomic(self):
        req = self.batch()
        plan = self.eng.plan(req)
        before = self.snapshot()
        for step in plan.steps:
            with self.subTest(step=step.index):
                res = execute_plan(plan, self.eng.guard, fault_injector=lambda i, a: i == step.index)
                self.assertEqual(res.status, "rolled_back", res.errors)
                self.assertEqual(before, self.snapshot())
        result = self.eng.execute(plan)
        self.assertEqual(result.status, "committed",result.errors)
        migrated = self.snapshot(self.root)
        for index in range(10):
            with self.subTest(restore=index):
                res = restore_transaction(self.cfg.archive_dir, result.txn_id, self.eng.guard,
                                          fault_injector=lambda i, a: i == index)
                self.assertEqual(res.status, "rolled_back", res.errors)
                self.assertEqual(migrated, self.snapshot(self.root))

    def test_batch_block(self):
        req = self.batch()
        req.project_id = "proj-alpha"
        self.assertFalse(self.eng.plan(req).executable)
        req.project_id = "proj-beta"
        self.public_skill("foo")
        self.eng.refresh()
        req.package_ids += tuple(r.package_id for r in self.eng.rows("public"))
        self.assertFalse(self.eng.plan(req).executable)

    def test_chain_and_nested_projects(self):
        from skilldock.config import EntryDirConfig
        nested = self.cfg.projects[1]
        nested.root = str(self.root_dir/"nested")
        nested.entry_dirs.append(EntryDirConfig("claude_code", ".claude/skills", "Claude"))
        entity, link = self.project_skill(nested.id, "chain")
        self.junction(str(Path(nested.root)/".claude/skills/chain"), link)
        self.management()
        scope = "project:"+nested.id
        rows = self.eng.project_rows(scope, True)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(self.eng.project_rows(scope)), 1)
        req = OperationRequest("to_project", package_ids=tuple(r.package_id for r in rows),
                               agent_id="codex", project_id=self.project.id)
        plan = self.eng.plan(req)
        self.assertTrue(plan.executable,plan.conflicts)
        before = self.snapshot()
        result = self.eng.execute(plan)
        self.assertEqual("committed",result.status,result.errors)
        self.assertEqual(len(self.eng.rows(scope)),0)
        restored = self.eng.restore(result.txn_id)
        self.assertEqual("committed",restored.status,restored.errors)
        self.assertEqual(before,self.snapshot())

    def test_batch_picker_and_project_display(self):
        import tkinter as tk
        from skilldock.ui.app import SkillDockApp
        from skilldock.ui.dialogs import ProjectPickerDialog
        self.batch()
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        app = SkillDockApp(root, self.eng)
        self.addCleanup(root.after_cancel, app._sash_after_id)
        app.select_scope("project:proj-alpha")
        self.assertEqual(len(app.table.get_children()), 2)
        app.entries_toggle.invoke()
        self.assertEqual(len(app.table.get_children()), 4)
        app.table.selection_set(app.table.get_children())
        app._on_table_select()
        self.assertIn("2 个技能", app.detail_title.cget("text"))
        self.assertFalse(app.menu_btn.instate(["disabled"]))
        selected = app._selection()
        menu = app._build_row_menu(selected[0])
        self.assertGreaterEqual(menu.index("end"), 1)
        menu.destroy()
        dlg = ProjectPickerDialog(root, self.eng, "2 个技能", sources={"proj-alpha"},
                                  selection_count=4, package_count=2)
        self.assertEqual([p.id for p in dlg.projects], ["proj-beta"])
        dlg.close()
        before = self.snapshot()
        with patch("skilldock.ui.app.ProjectPickerDialog") as choose, patch.object(root, "wait_window"):
            choose.return_value.projects_changed = False
            choose.return_value.result = ("proj-beta", "codex")
            app._to_project(selected)
        self.assertTrue(app.last_plan.executable)
        self.assertEqual(sum(step.action=="rename" for step in app.last_plan.steps), 2)
        self.assertEqual(before, self.snapshot())
        app.last_plan_dialog.close()
        app.table.selection_set([i for i in app.table.get_children() if app._row_by_iid[i].kind == "link"])
        app._on_table_select()
        self.assertTrue(app._can_unbind(app._selection()))
        with patch.object(app, "_open_plan") as preview:
            app._act_unbind()
        req = preview.call_args.args[0]
        self.assertEqual(len(req.entry_ids), 2)
        self.assertTrue(self.eng.plan(req).executable)
