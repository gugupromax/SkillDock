from pathlib import Path
import os
from unittest.mock import patch
from skilldock.engine import Engine
from skilldock import paths
from skilldock.filesystem import GuardError
from .helpers import SandboxFixture


class BatchLibraryTests(SandboxFixture):
    def setUp(self):
        super().setUp()
        self.names = ["report", "design", "office"]
        for name in self.names:
            self.public_skill(name, files={"templates/demo.txt": name})
        self.bind_link("workbuddy", "office")
        self.bind_link("antigravity", "report")
        self.eng = Engine(self.cfg)
        self.batch = self.eng.batch_library()
        self.choices = self.batch.initial(self.names, "move")

    def test_move_assign_restore(self):
        self.assertEqual(self.choices["office"], {"codex", "dsh", "workbuddy"})
        self.choices["design"].clear()
        self.choices["report"].discard("dsh")
        plan = self.batch.plan("move", self.choices)
        self.batch.apply(plan)
        self.eng.refresh()
        self.assertEqual(len(self.eng.rows("managed")), 3)
        self.assertEqual(len(self.eng.rows("public")), 0)
        self.assertEqual(len(self.eng.rows("agent:dsh")), 1)
        for it in plan.items:
            self.assertEqual((plan.backup / it.name / "templates/demo.txt").read_text(), it.name)
        self.batch.apply(self.batch.plan("assign", {"office": ["claude_code"], "design": ["dsh"]}))
        self.eng.refresh()
        self.assertEqual([r.name for r in self.eng.rows("agent:dsh")], ["design"])
        self.batch.apply(self.batch.restore_plan(plan.batch))
        self.eng.refresh()
        self.assertEqual(len(self.eng.rows("public")), 3)
        self.assertEqual(len(self.eng.rows("managed")), 0)
        self.assertFalse(self.batch.groups())
        for aid, n in [("workbuddy", "office"), ("antigravity", "report")]:
            self.assertEqual((Path(self.agent_dir(aid)) / n).resolve(), Path(self.public) / n)
        self.assertFalse(paths.lexists(Path(self.agent_dir("claude_code"))/"office"))

    def test_link_failure(self):
        plan = self.batch.plan("move", self.choices)
        original = paths.create_junction
        def fail(link, target):
            if "SkillDockLibrary" in str(target) and "report" in str(target):
                raise OSError("simulated")
            original(link, target)
        with patch("skilldock.paths.create_junction", side_effect=fail), self.assertRaises(OSError):
            self.batch.apply(plan)
        for n in self.names:
            self.assertEqual((Path(self.public)/n/"templates/demo.txt").read_text(), n)
        self.assertTrue((Path(self.agent_dir("workbuddy"))/"office").is_junction())
        self.assertEqual(self.batch.lib.records(), {})

    def test_occupied(self):
        self.agent_skill("codex", "report")
        with self.assertRaises(GuardError):
            self.batch.plan("move", self.choices)
        self.assertTrue((Path(self.public)/"report").is_dir())

    def test_edited(self):
        plan = self.batch.plan("move", self.choices)
        self.batch.apply(plan)
        (plan.root / "skills/office/new.txt").write_text("changed")
        with self.assertRaises(GuardError):
            self.batch.restore_plan(plan.batch)

    def test_stale(self):
        plan = self.batch.plan("move", self.choices)
        (Path(self.public)/"design/new.txt").write_text("changed")
        with self.assertRaises(GuardError):
            self.batch.apply(plan)
        self.assertFalse(plan.backup.exists())

    def test_profile(self):
        with patch.dict(os.environ, USERPROFILE=self.home, LOCALAPPDATA=os.path.join(self.root,"local")), patch("skilldock.batch_library.data_root",return_value=Path(self.cfg.data_dir)):
            self.cfg.mode="real"
            self.cfg.sim_root=None
            self.cfg.policy={"allow_real_mutations": True}
            eng = Engine(self.cfg, manage=True)
            batch = eng.batch_library()
            plan = batch.plan("move", self.choices)
            batch.apply(plan)
            batch.apply(batch.restore_plan(plan.batch))
            self.assertTrue((Path(self.public)/"report"/"SKILL.md").is_file())

    def test_ui(self):
        import tkinter as tk
        from skilldock.ui.batch import BatchDialog
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.update()
        d = BatchDialog(root,self.batch,"move",self.names)
        d.update()
        d.column("dsh")
        self.assertFalse(any("dsh" in s for s in d.choices.values()))
        d.confirm(self.batch.plan("move", d.choices))
        d.update()
        self.assertIn("迁移", d.go.cget("text"))
        self.assertTrue(d.go.winfo_ismapped())
        d.edit()
        d.close()

    def test_fifty(self):
        names = [f"tool-{i:02}" for i in range(50)]
        for i,name in enumerate(names):
            self.public_skill(name)
            if i < 43:
                for aid in ("workbuddy", "antigravity"):
                    self.bind_link(aid, name)
        choices = self.batch.initial(names, "move")
        self.assertEqual(sum(map(len, choices.values())), 186)
        for name in names[5:]:
            choices[name].remove("dsh")
        plan = self.batch.plan("move", choices)
        self.batch.apply(plan)
        self.eng.refresh()
        self.assertEqual(len(self.eng.rows("managed")), 50)
        self.assertEqual(len([r for r in self.eng.rows("agent:dsh") if r.kind=="link"]), 5)
        self.assertEqual(len(list(plan.backup.glob("*/SKILL.md"))), 50)
        self.batch.apply(self.batch.restore_plan(plan.batch))
        self.assertEqual(self.batch.initial(names, "move"), {n: choices[n] | {"dsh"} for n in names})
        self.assertTrue(all((Path(self.public)/n/"SKILL.md").is_file() for n in names))
