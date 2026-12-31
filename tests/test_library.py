from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from skilldock.engine import Engine
from skilldock.filesystem import GuardError
from skilldock.sources import source_folder
from skilldock import paths
from .helpers import SandboxFixture


class LibraryTests(SandboxFixture):
    def setUp(self):
        super().setUp()
        self.src = Path(self.make_skill(str(Path(self.root)/"inputs"/"sample"), name="sample", description="test"))
        self.eng = Engine(self.cfg)
        self.lib = self.eng.library()

    def test_install_and_reassign(self):
        p = self.lib.plan(self.src, "folder", ("codex", "dsh"))
        self.lib.apply(p)
        self.eng.refresh()
        self.assertIn("sample", [r.name for r in self.eng.rows("overview")])
        self.assertEqual(len(p.add), 2)
        for link in p.add:
            self.assertTrue(paths.same_path(paths.resolve_real(link), p.target))
        self.lib.apply(self.lib.plan(p.target, "", (), existing=True))
        self.assertTrue(p.target.is_dir())
        self.assertFalse(any(paths.lexists(link) for link in p.add))
        with self.assertRaises(ValueError):
            self.lib.plan(self.src, "folder")

    def test_rollback(self):
        plan = self.lib.plan(self.src, "folder", ("dsh","codex"))
        original = paths.create_junction
        def fail(link, target):
            if ".dsh" in link:
                raise OSError("blocked")
            original(link, target)
        with patch("skilldock.paths.create_junction", side_effect=fail), self.assertRaises(OSError):
            self.lib.apply(plan)
        self.assertFalse(plan.target.exists())
        self.assertFalse(any(paths.lexists(link) for link in plan.add))
        self.assertTrue(self.src.exists())

    def test_adopt(self):
        src = Path(self.agent_skill("workbuddy","owned"))
        plan = self.lib.plan(src, "local", ["workbuddy"], "workbuddy")
        self.lib.apply(plan)
        self.assertTrue(src.is_junction())
        self.assertTrue(Path(self.lib.records()["owned"]["backup"], "SKILL.md").is_file())
        retained = self.lib.restore_independent("owned")
        self.assertFalse(src.is_junction())
        self.assertTrue((src/"SKILL.md").is_file())
        self.assertTrue((retained/"SKILL.md").is_file())
        self.assertEqual(self.lib.records(), {})

    def test_project(self):
        project = self.cfg.projects[0]
        Path(project.root).mkdir(parents=True, exist_ok=True)
        lib = self.eng.library(project.id)
        plan = lib.plan(self.src, "local", ["codex", "workbuddy"])
        lib.apply(plan)
        self.assertTrue(paths.is_within(plan.target, project.root))
        self.assertFalse(self.lib.records())

    def test_zip(self):
        archive = Path(self.root) / "a.zip"
        with ZipFile(archive, "w") as z:
            z.write(self.src / "SKILL.md", "repo/sample/SKILL.md")
        with source_folder(archive) as folder:
            self.lib.apply(self.lib.plan(folder, str(archive)))
        self.assertTrue((self.lib.root / "skills/sample/SKILL.md").exists())
        with ZipFile(archive, "w") as z:
            z.writestr("../escape", "bad")
        with self.assertRaises(ValueError), source_folder(archive):
            pass

    def test_conflicts(self):
        p = self.lib.plan(self.src, "local", ["codex"])
        self.agent_skill("codex", "sample")
        with self.assertRaises(ValueError):
            self.lib.apply(p)
        self.assertFalse(p.target.exists())
        with self.assertRaises(ValueError):
            self.eng.library(custom=self.cfg.public_library.path)

    def test_install_dialog(self):
        import tkinter as tk
        from types import SimpleNamespace
        from skilldock.ui.install import InstallDialog
        from skilldock.ui.theme import apply_theme
        root = tk.Tk()
        self.addCleanup(root.destroy)
        apply_theme(root)
        root.update()
        dialog = InstallDialog(root, SimpleNamespace(engine=self.eng))
        dialog.update()
        dialog.source.set(str(self.src))
        dialog.checks["dsh"].set(True)
        self.assertTrue(dialog.next.winfo_ismapped())
        self.assertTrue(dialog.note.winfo_ismapped())
        with patch("skilldock.ui.install.messagebox.askyesno", return_value=True), patch("skilldock.ui.install.messagebox.showinfo"), patch("skilldock.ui.install.messagebox.showerror") as error:
            dialog.next.invoke()
            import time
            end = time.monotonic() + 6
            while dialog.busy and time.monotonic() < end:
                root.update()
                time.sleep(.02)
            self.assertTrue(dialog.result, error.call_args)
        self.assertEqual(self.lib.records()["sample"]["agents"], ["dsh"])

    def test_ignored(self):
        self.agent_skill("workbuddy", "my-test")
        self.eng.refresh()
        pkg = next(iter(self.lib.candidates().values()))
        self.lib.ignore(pkg, True)
        self.assertFalse(self.lib.candidates())
        self.lib.ignore(pkg, False)
        self.assertTrue(self.lib.candidates())

    def test_github_tree(self):
        import io
        payload = io.BytesIO()
        with ZipFile(payload, "w") as z:
            z.write(self.src / "SKILL.md", "repo-123/skills/sample/SKILL.md")
        payload.seek(0)
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = payload
            with source_folder("https://github.com/test/repo/tree/main/skills/sample") as folder:
                self.lib.apply(self.lib.plan(folder, "url"))
            self.assertEqual(opener.return_value.open.call_args.args[0], "https://api.github.com/repos/test/repo/zipball/main")

    def test_cli(self):
        from skilldock.cli import main
        with patch("builtins.print"):
            self.assertEqual(main(["--sim-root", self.root, "install", str(self.src), "--agents", "codex,dsh"]), 0)
            self.assertEqual(main(["--sim-root", self.root, "assign", "sample", "--agents="]), 0)
        self.assertEqual(self.lib.records()["sample"]["agents"], [])

    def test_management_profile(self):
        import os
        with patch.dict(os.environ, USERPROFILE=self.home, LOCALAPPDATA=os.path.join(self.root,"local")), patch("skilldock.config.data_root", return_value=Path(self.cfg.data_dir)):
            self.cfg.mode = "real"
            self.cfg.sim_root = None
            self.cfg.policy = {"allow_real_mutations": True}
            engine = Engine(self.cfg, manage=True)
            lib = engine.library()
            plan = lib.plan(self.src, "folder", ["codex", "dsh"])
            lib.apply(plan)
            engine.refresh()
            self.assertEqual(engine.rows("managed")[0].name, "sample")
            self.assertEqual(engine.rows("agent:dsh")[0].kind, "link")
            self.assertFalse(engine.rows("public"))
            self.assertTrue(all(x.is_junction() for x in plan.add))

    def test_nested_link_refused(self):
        self.junction(str(self.src / "nested"), self.public_skill("outside"))
        with self.assertRaises(ValueError):
            self.lib.plan(self.src, "folder")

    def test_recheck_after_confirmation(self):
        plan = self.lib.plan(self.src, "folder", ("dsh",))
        (self.src / "new.txt").write_text("changed")
        with self.assertRaises(GuardError):
            self.lib.apply(plan)
        self.assertFalse(plan.target.exists())
