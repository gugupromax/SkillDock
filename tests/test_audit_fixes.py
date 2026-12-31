"""针对 2026-12-31 审查（ponytail-audit）第 1/2/3/4/7 条的回归测试。

全部使用临时沙箱或临时用户配置目录，不触碰真实技能目录。
"""
from __future__ import annotations

import json
import os
import tempfile
import urllib.request
from pathlib import Path
from unittest.mock import patch

from skilldock import hashing, paths, sources
from skilldock.config import load_config, load_overlay
from skilldock.domain.models import OperationRequest
from skilldock.engine import Engine
from skilldock.filesystem import GuardError, WriteGuard
from skilldock.library import LibraryGuard, LibraryTransaction
from skilldock.metadata import detect_references

from .helpers import SandboxFixture


# ---------------------------------------------------------------------------
# 第 1 条：项目视图修改标签后不能退回未分组的入口行
# ---------------------------------------------------------------------------
class ProjectTagViewTests(SandboxFixture):
    def setUp(self) -> None:
        super().setUp()
        try:
            import tkinter as tk
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"tkinter 不可用：{exc}")
        self.project_skill("proj-alpha", "proj-skill")
        self.eng = Engine(self.cfg)
        try:
            self.tk_root = tk.Tk()
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"无可用桌面显示：{exc}")
        self.tk_root.withdraw()
        self.addCleanup(self._destroy)
        from skilldock.ui.app import SkillDockApp

        self.app = SkillDockApp(self.tk_root, self.eng)
        self.tk_root.update()

    def _destroy(self) -> None:
        try:
            if getattr(self.app, "_sash_after_id", None):
                self.tk_root.after_cancel(self.app._sash_after_id)
        except Exception:
            pass
        try:
            self.tk_root.destroy()
        except Exception:
            pass

    def test_saving_tags_keeps_project_grouping(self) -> None:
        app = self.app
        app.select_scope("project:proj-alpha")
        self.tk_root.update()
        self.assertEqual(len(app._filtered_rows), 1, "项目视图默认应把原件与链接合并为一行")
        row = app._filtered_rows[0]
        self.assertEqual(row.kind, "entity")

        self.eng.edit_tags([row.package_id], "add", "数据分析")
        app._tags_saved(1)
        self.tk_root.update()
        self.assertEqual(len(app._filtered_rows), 1, "保存标签后不应变成未分组的入口行")
        self.assertEqual(len(app.table.get_children()), 1)
        self.assertIn("数据分析", app._filtered_rows[0].categories)

        # 展开入口时仍应显示原件 + 链接两行
        app.expand_entries.set(True)
        app.select_scope("project:proj-alpha")
        self.tk_root.update()
        self.assertEqual(len(app._filtered_rows), 2)
        pid = app._filtered_rows[0].package_id
        self.eng.edit_tags([pid], "add", "待复核")
        app._tags_saved(1)
        self.tk_root.update()
        self.assertEqual(len(app._filtered_rows), 2, "展开状态下保存标签不应丢行或多行")


# ---------------------------------------------------------------------------
# 第 2 条：提交后清理本次事务 trash（真实管理模式 + 独立原件库模式）
# ---------------------------------------------------------------------------
class RealTrashCleanupTests(SandboxFixture):
    """真实管理模式（ManagementGuard，临时 USERPROFILE/LOCALAPPDATA）。"""

    def setUp(self) -> None:
        super().setUp()
        self.public_skill("one", files={"scripts/run.py": "print(1)\n"})
        self.agent_skill("antigravity", "solo", files={"tools/script": "original"})
        self.agent_dir("workbuddy")
        env = patch.dict(os.environ, USERPROFILE=self.home, LOCALAPPDATA=os.path.join(self.root, "local"))
        env.start()
        self.addCleanup(env.stop)
        self.cfg.mode = "real"
        self.cfg.sim_root = None
        self.cfg.policy = {"allow_real_mutations": True}
        self.eng = Engine(self.cfg, manage=True)
        self.archive = self.cfg.archive_dir
        self.one_fp = hashing.fingerprint_package(os.path.join(self.public, "one")).digest

    def _bind(self):
        row = next(r for r in self.eng.rows("public") if r.name == "one")
        plan = self.eng.plan(OperationRequest("bind", package_id=row.package_id, agent_id="workbuddy"))
        self.assertTrue(plan.executable, plan.conflicts)
        res = self.eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        return plan

    def _manifest(self, txn_id):
        with open(os.path.join(self.archive, txn_id, "manifest.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_bind_restore_cleans_trash_keeps_archive_and_original(self) -> None:
        plan = self._bind()
        link = os.path.join(self.agent_dir("workbuddy"), "one")
        self.assertEqual(paths.link_kind(link), "junction")
        txn_dir = os.path.join(self.archive, plan.txn_id)

        res = self.eng.restore(plan.txn_id)
        self.assertEqual(res.status, "committed", res.errors)
        self.assertFalse(paths.lexists(link), "恢复后新建的链接应移除")
        self.assertFalse(os.path.exists(os.path.join(txn_dir, "trash")), "提交后本次事务 trash 应清理")
        self.assertEqual(sorted(os.listdir(txn_dir)), ["manifest.json"], "归档清单必须保留，不能删历史归档")
        self.assertEqual(self._manifest(plan.txn_id)["status"], "restored")
        self.assertEqual(hashing.fingerprint_package(os.path.join(self.public, "one")).digest, self.one_fp, "公共原件不得改变")
        self.assertTrue(os.path.isfile(os.path.join(self.public, "one", "SKILL.md")))
        # 已恢复的记录不能再次恢复（链接已不存在，守卫直接拒绝）
        with self.assertRaises(GuardError):
            self.eng.restore(plan.txn_id)

    def test_promote_restore_cleans_trash_directory_copy_and_keeps_original(self) -> None:
        own = os.path.join(self.agent_dir("antigravity"), "solo")
        before_fp = hashing.fingerprint_package(own).digest
        row = next(r for r in self.eng.rows("agent:antigravity") if r.name == "solo")
        plan = self.eng.plan(OperationRequest("promote", entry_id=row.entry_id))
        self.assertTrue(plan.executable, plan.conflicts)
        res = self.eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        txn_dir = os.path.join(self.archive, plan.txn_id)

        res2 = self.eng.restore(plan.txn_id)
        self.assertEqual(res2.status, "committed", res2.errors)
        self.assertFalse(os.path.exists(os.path.join(self.public, "solo")), "恢复后公共库副本应移除")
        self.assertFalse(os.path.exists(os.path.join(txn_dir, "trash")), "被丢弃的公共副本不应留在 trash")
        self.assertTrue(os.path.isfile(os.path.join(txn_dir, "manifest.json")), "清单必须保留")
        self.assertTrue(os.path.isdir(os.path.join(txn_dir, "original")), "恢复所需的归档原件备份必须保留")
        self.assertEqual(paths.link_kind(own), None, "原位置应恢复为实体目录")
        self.assertEqual(hashing.fingerprint_package(own).digest, before_fp, "原 Agent 原件内容不得改变")
        self.assertEqual(self._manifest(plan.txn_id)["status"], "restored")

    def test_restore_rollback_keeps_link_trash_and_original(self) -> None:
        plan = self._bind()
        link = os.path.join(self.agent_dir("workbuddy"), "one")
        snapshot = self.snapshot()
        with patch("os.replace", side_effect=OSError("locked")):
            res = self.eng.restore(plan.txn_id)
        self.assertEqual(res.status, "rolled_back", res.errors)
        self.assertEqual(self.snapshot(), snapshot, "回滚后文件状态应与恢复前一致")
        self.assertEqual(paths.link_kind(link), "junction", "回滚后链接应还原")
        self.assertEqual(self._manifest(plan.txn_id)["status"], "committed", "失败的恢复不能改清单状态")
        self.assertEqual(hashing.fingerprint_package(os.path.join(self.public, "one")).digest, self.one_fp)
        # 去掉故障后仍可正常恢复，并清掉 trash
        res2 = self.eng.restore(plan.txn_id)
        self.assertEqual(res2.status, "committed", res2.errors)
        self.assertFalse(paths.lexists(link))
        self.assertFalse(os.path.exists(os.path.join(self.archive, plan.txn_id, "trash")))

    def test_cleanup_failure_is_logged_and_leaves_original_intact(self) -> None:
        plan = self._bind()
        link = os.path.join(self.agent_dir("workbuddy"), "one")
        with patch("skilldock.hashing.remove_tree", side_effect=OSError("locked")):
            res = self.eng.restore(plan.txn_id)
        self.assertEqual(res.status, "committed", res.errors)
        self.assertTrue(any("暂存清理失败" in line for line in res.log), res.log)
        self.assertFalse(paths.lexists(link), "清理失败不应影响已完成的恢复")
        self.assertTrue(os.path.isdir(os.path.join(self.archive, plan.txn_id, "trash")), "清理失败时保留现场")
        self.assertEqual(self._manifest(plan.txn_id)["status"], "restored")
        self.assertEqual(hashing.fingerprint_package(os.path.join(self.public, "one")).digest, self.one_fp, "链接目标原件不得被删除")

    def test_config_write_uses_existing_operation_lock(self) -> None:
        pdir = os.path.join(self.root, "proj-lock")
        os.makedirs(os.path.join(pdir, ".agents", "skills"))
        with self.eng.guard.exclusive():
            with self.assertRaises(GuardError):
                self.eng.add_project(pdir)
        self.eng.add_project(pdir)
        self.assertTrue(any(p.root == paths.norm_path(pdir) for p in self.eng.cfg.projects))


class LibraryTrashCleanupTests(SandboxFixture):
    """独立原件库模式（LibraryGuard / LibraryTransaction，environment == library）。"""

    def _txn(self, txn_id, allowed, archive):
        from skilldock.sources import plain as _plain

        parent = WriteGuard(self.root, deny_roots=[])
        trash = Path(archive) / txn_id / "trash"

        class TrashAwareLibraryGuard(LibraryGuard):
            """生产 guard 只放行精确路径；move_to_trash 的目标名带随机前缀，测试里放行本事务 trash 子项。"""

            def check(self, path, *, follow_final=True):
                p = Path(path)
                if paths.is_within(p, trash):
                    if parent.environment == "sandbox":
                        parent.check(str(p), follow_final=follow_final)
                    _plain(p if follow_final else p.parent)
                    return str(p)
                return super().check(path, follow_final=follow_final)

        guard = TrashAwareLibraryGuard(parent, allowed)
        txn = LibraryTransaction(guard, str(archive), txn_id)
        self.assertEqual(guard.environment, "library")
        return txn

    def _make_victim(self, name):
        d = os.path.join(self.root, name)
        os.makedirs(d)
        with open(os.path.join(d, "file.txt"), "w", encoding="utf-8") as fh:
            fh.write("payload-" + name)
        return d

    def setUp(self) -> None:
        super().setUp()
        self.lib_root = os.path.join(self.root, "lib")
        self.archive = Path(self.lib_root) / "archive"
        self.archive.mkdir(parents=True)
        self.older = self.archive / "older-batch"
        self.older.mkdir()
        (self.older / "manifest.json").write_text('{"keep": true}', encoding="utf-8")
        self.target = self._make_victim("target")
        (Path(self.target) / "SKILL.md").write_text("---\nname: t\ndescription: d\n---\n", encoding="utf-8")

    def _allowed(self, txn_id, *extra):
        txn_dir = self.archive / txn_id
        return [self.lib_root, self.archive, txn_dir, txn_dir / "trash", txn_dir / "manifest.json",
                self.target, *extra]

    def test_commit_cleans_trash_keeps_archive_and_target(self) -> None:
        txn_id = "libtxn1"
        victim = self._make_victim("victim")
        txn = self._txn(txn_id, self._allowed(txn_id, victim), self.archive)
        txn.move_to_trash(victim)
        self.assertFalse(os.path.exists(victim))
        txn.write_manifest({"op": "test", "title": "lib", "summary": "", "steps": []})
        txn.commit()

        txn_dir = self.archive / txn_id
        self.assertFalse((txn_dir / "trash").exists(), "library 模式提交后应清理本次 trash")
        self.assertTrue((txn_dir / "manifest.json").is_file(), "清单必须保留")
        self.assertTrue((self.older / "manifest.json").is_file(), "历史归档不得被删除")
        self.assertEqual((self.older / "manifest.json").read_text(encoding="utf-8"), '{"keep": true}')
        self.assertTrue((Path(self.target) / "SKILL.md").is_file(), "无关原件不得受影响")

    def test_rollback_restores_victim(self) -> None:
        txn_id = "libtxn2"
        victim = self._make_victim("victim2")
        txn = self._txn(txn_id, self._allowed(txn_id, victim), self.archive)
        txn.move_to_trash(victim)
        self.assertFalse(os.path.exists(victim))
        _, errors = txn.rollback()
        self.assertEqual(errors, [])
        self.assertTrue(os.path.isfile(os.path.join(victim, "file.txt")), "回滚后原件应回到原位")
        with open(os.path.join(victim, "file.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "payload-victim2")
        self.assertTrue((Path(self.target) / "SKILL.md").is_file())

    def test_cleanup_failure_is_logged_and_keeps_target(self) -> None:
        txn_id = "libtxn3"
        victim = self._make_victim("victim3")
        txn = self._txn(txn_id, self._allowed(txn_id, victim), self.archive)
        txn.move_to_trash(victim)
        txn.write_manifest({"op": "test", "title": "lib", "summary": "", "steps": []})
        with patch("skilldock.hashing.remove_tree", side_effect=OSError("locked")):
            txn.commit()
        self.assertTrue(any("暂存清理失败" in line for line in txn.log), txn.log)
        self.assertTrue((self.archive / txn_id / "trash").is_dir(), "清理失败保留现场")
        self.assertTrue((self.archive / txn_id / "manifest.json").is_file())
        self.assertTrue((Path(self.target) / "SKILL.md").is_file(), "目标原件不得被删除")

    def test_cleanup_refuses_trash_outside_current_transaction(self) -> None:
        txn_id = "libtxn4"
        txn = self._txn(txn_id, self._allowed(txn_id), self.archive)
        txn.trash_dir = str(self.older)
        txn.commit()
        self.assertTrue(any("跳过清理" in line for line in txn.log), txn.log)
        self.assertTrue((self.older / "manifest.json").is_file(), "不属于本事务的目录不能被清理")


# ---------------------------------------------------------------------------
# 第 3 条：声明依赖按完整名称匹配，不做子串
# ---------------------------------------------------------------------------
class DeclaredReferenceTests(SandboxFixture):
    KNOWN = {"hyperframes": "hyperframes", "hyperframes-cli": "hyperframes-cli",
             "alpha": "alpha", "beta": "beta"}

    def _declared(self, extra):
        return {r["skill"] for r in detect_references("self-skill", "", self.KNOWN, extra) if r["kind"] == "declared"}

    def test_longer_name_does_not_declare_its_prefix(self) -> None:
        self.assertEqual(self._declared({"dependencies": ["hyperframes-cli"]}), {"hyperframes-cli"})
        self.assertEqual(self._declared({"dependencies": ["hyperframes"]}), {"hyperframes"})
        self.assertEqual(self._declared({"dependencies": ["hyperframes", "hyperframes-cli"]}), {"hyperframes", "hyperframes-cli"})

    def test_substrings_and_self_are_ignored(self) -> None:
        self.assertEqual(self._declared({"dependencies": ["alphabet", "my-alpha", "beta2"]}), set())
        self.assertEqual(self._declared({"dependencies": ["self-skill"]}), set())
        self.assertEqual(self._declared({"requires": ["plugin:alpha"]}), {"alpha"})
        self.assertEqual(self._declared({"dependencies": [{"name": "beta", "version": "1"}]}), {"beta"})

    def test_mention_scan_also_prefers_full_name(self) -> None:
        refs = {r["skill"] for r in detect_references("self-skill", "run hyperframes-cli now", self.KNOWN, None)}
        self.assertEqual(refs, {"hyperframes-cli"})


# ---------------------------------------------------------------------------
# 第 4 条：项目覆盖层并发读写（隔离配置）不丢更新
# ---------------------------------------------------------------------------
class OverlayConcurrencyTests(SandboxFixture):
    def _dir(self, name):
        d = os.path.join(self.root, name)
        os.makedirs(os.path.join(d, ".agents", "skills"), exist_ok=True)
        return d

    def test_two_engines_adding_projects_keep_both(self) -> None:
        px, py = self._dir("proj-x"), self._dir("proj-y")
        a = Engine(load_config(sim_root=self.root))
        b = Engine(load_config(sim_root=self.root))
        a.add_project(px)
        b.add_project(py)  # 旧实现会用启动时的旧快照覆盖掉 px
        overlay = load_overlay(a.cfg.overlay_path)
        roots = {paths.canon(x["root"]) for x in overlay.get("added", [])}
        self.assertEqual(roots, {paths.canon(px), paths.canon(py)})
        fresh = Engine(load_config(sim_root=self.root))
        self.assertEqual({paths.canon(p.root) for p in fresh.cfg.projects if not p.builtin},
                         {paths.canon(px), paths.canon(py)})

    def test_remove_preserves_other_engine_addition(self) -> None:
        px, py = self._dir("proj-x"), self._dir("proj-y")
        a = Engine(load_config(sim_root=self.root))
        b = Engine(load_config(sim_root=self.root))
        a.add_project(px)
        b.add_project(py)
        py_id = next(p.id for p in b.cfg.projects if paths.same_path(p.root, py))
        b.remove_project(py_id)
        overlay = load_overlay(a.cfg.overlay_path)
        self.assertEqual([paths.canon(x["root"]) for x in overlay.get("added", [])], [paths.canon(px)])

    def test_duplicate_add_from_another_engine_is_rejected(self) -> None:
        px = self._dir("proj-x")
        a = Engine(load_config(sim_root=self.root))
        b = Engine(load_config(sim_root=self.root))
        a.add_project(px)
        with self.assertRaises(ValueError):
            b.add_project(px)

    def test_overlay_write_is_atomic_and_leaves_no_temp(self) -> None:
        px = self._dir("proj-x")
        a = Engine(load_config(sim_root=self.root))
        a.add_project(px)
        folder = os.path.dirname(a.cfg.overlay_path)
        leftovers = [n for n in os.listdir(folder) if n.endswith(".tmp")]
        self.assertEqual(leftovers, [], "原子写入不应残留临时文件")
        with open(a.cfg.overlay_path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data["added"]), 1)


# ---------------------------------------------------------------------------
# 第 7 条：GitHub 下载重定向白名单与大小限制
# ---------------------------------------------------------------------------
class GithubSourceTests(SandboxFixture):
    def test_redirect_whitelist(self) -> None:
        handler = sources.GithubOnly()
        req = urllib.request.Request("https://api.github.com/repos/o/r/zipball/main")
        ok = handler.redirect_request(req, None, 302, "Found", {}, "https://codeload.github.com/o/r/zip/abc")
        self.assertEqual(ok.full_url, "https://codeload.github.com/o/r/zip/abc")
        ok2 = handler.redirect_request(req, None, 302, "Found", {}, "https://api.github.com/repositories/1/zipball")
        self.assertEqual(ok2.full_url, "https://api.github.com/repositories/1/zipball")
        for bad in ("https://evil.example/o/r.zip", "http://codeload.github.com/o/r/zip/abc",
                    "https://api.github.com.evil.example/x", "https://github.com/o/r/archive.zip"):
            with self.assertRaises(ValueError, msg=bad):
                handler.redirect_request(req, None, 302, "Found", {}, bad)

    def _fake_opener(self, blocks):
        class Response:
            def __init__(self, chunks):
                self.chunks = list(chunks)

            def read(self, n=-1):
                return self.chunks.pop(0) if self.chunks else b""

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        class Opener:
            def __init__(self, chunks):
                self.chunks = chunks
                self.calls = []

            def open(self, url, timeout=None):
                self.calls.append((url, timeout))
                return Response(self.chunks)

        return Opener(blocks)

    def test_download_rejects_non_github_url(self) -> None:
        dest = Path(self.root) / "x.zip"
        with self.assertRaises(ValueError):
            sources.download("https://gitlab.com/o/r", dest)
        with self.assertRaises(ValueError):
            sources.download("http://github.com/o/r", dest)

    def test_download_size_limit_aborts(self) -> None:
        dest = Path(self.root) / "big.zip"
        opener = self._fake_opener([b"a" * 60, b"b" * 60])
        with patch.object(sources, "MAX", 100), patch("urllib.request.build_opener", return_value=opener):
            with self.assertRaises(ValueError) as ctx:
                sources.download("https://github.com/o/r", dest)
        self.assertIn("超过", str(ctx.exception))
        self.assertEqual(dest.stat().st_size, 60, "超限后不应再写入后续数据块")

    def test_download_within_limit_writes_file(self) -> None:
        dest = Path(self.root) / "ok.zip"
        opener = self._fake_opener([b"hello", b"world"])
        with patch("urllib.request.build_opener", return_value=opener):
            folder = sources.download("https://github.com/o/r/tree/main/skills/sample", dest)
        self.assertEqual(folder, "skills/sample")
        self.assertEqual(dest.read_bytes(), b"helloworld")
        self.assertEqual(opener.calls[0][0], "https://api.github.com/repos/o/r/zipball/main")
