"""执行器测试：真实 Junction 操作、归档恢复、故障注入回滚、越界拒绝。"""
from __future__ import annotations

import os
import tempfile
import unittest

from skilldock import hashing, paths
from skilldock.domain.models import OperationPlan, OperationRequest, PlanStep
from skilldock.executor import PlanNotExecutable, execute_plan, list_archive, restore_transaction
from skilldock.filesystem import GuardError, RealWriteForbidden, WriteGuard

from .helpers import SandboxFixture, assert_no_dangling_links


def _fail_at(index: int):
    return lambda idx, action: idx == index


class ExecutorTests(SandboxFixture):
    def setUp(self) -> None:
        super().setUp()
        self.public_skill("alpha", description="公共 alpha", files={"scripts/a.py": "print('a')"})
        self.public_skill("beta", description="公共 beta", files={"data/b.json": "{}"})
        self.agent_skill("codex", "own-tool", description="Codex 自有", files={"scripts/run.py": "print('own')", "refs/note.md": "note"})
        self.bind_link("workbuddy", "alpha")

    # ---- bind / unbind ----
    def test_bind_execute_creates_real_junction_and_restore(self) -> None:
        eng = self.engine()
        beta = self.row("public", "beta")
        before_public = hashing.hash_package(os.path.join(self.public, "beta"))
        plan = eng.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="workbuddy"))
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        link = os.path.join(self.agent_dir("workbuddy"), "beta")
        self.assertEqual(paths.link_kind(link), "junction")
        self.assertEqual(paths.canon(paths.read_link_target(link) or ""), paths.canon(os.path.join(self.public, "beta")))
        self.assertTrue(os.path.isfile(os.path.join(link, "SKILL.md")))
        self.assertEqual(hashing.hash_package(os.path.join(self.public, "beta")), before_public)
        self.assertTrue(os.path.isfile(res.manifest_path or ""))
        row = self.row("agent:workbuddy", "beta")
        self.assertEqual(row.kind, "link")
        self.assertEqual(row.health_label, "正常")
        # 恢复：移除新建 Junction，公共原件不动
        rr = eng.restore(res.txn_id)
        self.assertEqual(rr.status, "committed", rr.errors)
        self.assertFalse(paths.lexists(link))
        self.assertTrue(os.path.isdir(os.path.join(self.public, "beta")))
        self.assertEqual(hashing.hash_package(os.path.join(self.public, "beta")), before_public)

    def test_unbind_moves_only_link_and_keeps_target(self) -> None:
        eng = self.engine()
        link = os.path.join(self.agent_dir("workbuddy"), "alpha")
        target = os.path.join(self.public, "alpha")
        before = hashing.fingerprint_package(target)
        snap_before = self.snapshot()
        row = self.row("agent:workbuddy", "alpha")
        plan = eng.plan(OperationRequest(op="unbind", entry_id=row.entry_id))
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        self.assertFalse(paths.lexists(link))
        self.assertTrue(os.path.isdir(target))
        after = hashing.fingerprint_package(target)
        self.assertEqual(before.digest, after.digest)
        self.assertEqual(before.file_count, after.file_count)
        self.assertEqual(list_archive(self.cfg.archive_dir)[0].status, "committed")
        # 恢复后状态与原来一致
        rr = eng.restore(res.txn_id)
        self.assertEqual(rr.status, "committed", rr.errors)
        self.assertEqual(self.snapshot(), snap_before)
        self.assertEqual(paths.link_kind(link), "junction")
        self.assertEqual(hashing.fingerprint_package(target).digest, before.digest)

    def test_unbind_broken_link_cleans_without_target(self) -> None:
        self.broken_link("workbuddy", "gone")
        eng = self.engine()
        row = self.row("agent:workbuddy", "gone")
        plan = eng.plan(OperationRequest(op="unbind", entry_id=row.entry_id))
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        self.assertFalse(paths.lexists(os.path.join(self.agent_dir("workbuddy"), "gone")))
        self.assertEqual(eng.scan.stats["broken_links"], 0)
        assert_no_dangling_links(self, self.home)

    # ---- delete_public / delete_owned ----
    def test_permanent_link_preserves_original_and_prior_archive(self):
        eng = self.engine()
        previous = eng.execute(eng.plan(OperationRequest("delete_public", package_id=self.row("public", "beta").package_id)))
        link = self.row("agent:workbuddy", "alpha")
        target = os.path.join(self.public, "alpha")
        before = hashing.fingerprint_package(target)
        plan = eng.plan(OperationRequest("unbind", entry_id=link.entry_id))
        result = eng.execute(plan, permanent=True)
        self.assertEqual(result.status, "committed", result.errors)
        self.assertEqual(before, hashing.fingerprint_package(target))
        self.assertFalse(paths.lexists(link.path))
        self.assertEqual([r.txn_id for r in eng.archive_records()], [previous.txn_id])
        self.assertEqual(eng.restore(previous.txn_id).status, "committed")

    def test_permanent_public(self):
        eng = self.engine()
        plan = eng.plan(OperationRequest("delete_public", package_id=self.row("public", "alpha").package_id))
        res = eng.execute(plan, permanent=True)
        self.assertEqual(res.status, "committed", res.errors)
        self.assertFalse(res.manifest_path)
        self.assertFalse(paths.lexists(os.path.join(self.cfg.archive_dir, plan.txn_id)))
        self.assertFalse(paths.lexists(os.path.join(self.public, "alpha")))
        self.assertTrue(paths.is_dir(os.path.join(self.public, "beta")))

    def test_permanent_cleanup_failure(self):
        from unittest.mock import patch
        eng = self.engine()
        plan = eng.plan(OperationRequest("delete_public", package_id=self.row("public", "alpha").package_id))
        with patch("skilldock.hashing.remove_tree", side_effect=PermissionError("locked")):
            result = eng.execute(plan, permanent=True)
        self.assertEqual(result.status, "cleanup_failed")
        self.assertFalse(eng.archive_records())
        self.assertTrue(os.path.isfile(os.path.join(self.cfg.archive_dir, plan.txn_id, "deleting.json")))

    def test_delete_public_cleans_all_links_and_restores(self) -> None:
        self.bind_link("antigravity", "alpha")
        eng = self.engine()
        snap_before = self.snapshot()
        alpha = self.row("public", "alpha")
        plan = eng.plan(OperationRequest(op="delete_public", package_id=alpha.package_id))
        self.assertTrue(plan.executable)
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        # 公共实体与全部链接均被移除
        self.assertFalse(paths.lexists(os.path.join(self.public, "alpha")))
        self.assertFalse(paths.lexists(os.path.join(self.agent_dir("workbuddy"), "alpha")))
        self.assertFalse(paths.lexists(os.path.join(self.agent_dir("antigravity"), "alpha")))
        # 原生发现逻辑行消失
        self.assertNotIn("alpha", [r.name for r in eng.rows("agent:codex")])
        self.assertNotIn("alpha", [r.name for r in eng.rows("agent:dsh")])
        self.assertFalse(eng.scan.packages_by_name("alpha"))
        assert_no_dangling_links(self, self.home)
        # 其他技能完好
        self.assertTrue(os.path.isfile(os.path.join(self.public, "beta", "SKILL.md")))
        # 归档中存在实体与两个链接
        rec = [r for r in list_archive(self.cfg.archive_dir) if r.txn_id == res.txn_id][0]
        self.assertEqual(rec.archived_count, 3)
        self.assertEqual(rec.op, "delete_public")
        # 恢复
        rr = eng.restore(res.txn_id)
        self.assertEqual(rr.status, "committed", rr.errors)
        self.assertEqual(self.snapshot(), snap_before)
        self.assertIn("alpha", [r.name for r in eng.rows("agent:workbuddy")])
        self.assertIn("alpha", [r.name for r in eng.rows("agent:codex")])
        assert_no_dangling_links(self, self.home)

    def test_delete_owned_removes_referring_links_then_entity(self) -> None:
        own_dir = os.path.join(self.agent_dir("codex"), "own-tool")
        self.junction(os.path.join(self.agent_dir("workbuddy"), "own-tool"), own_dir)
        eng = self.engine()
        snap_before = self.snapshot()
        row = [r for r in eng.rows("agent:codex") if r.name == "own-tool" and r.kind == "entity"][0]
        plan = eng.plan(OperationRequest(op="delete_owned", entry_id=row.entry_id))
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        self.assertFalse(paths.lexists(own_dir))
        self.assertFalse(paths.lexists(os.path.join(self.agent_dir("workbuddy"), "own-tool")))
        assert_no_dangling_links(self, self.home)
        rr = eng.restore(res.txn_id)
        self.assertEqual(rr.status, "committed", rr.errors)
        self.assertEqual(self.snapshot(), snap_before)

    # ---- promote ----
    def test_promote_copies_verifies_and_backfills(self) -> None:
        eng = self.engine()
        own_dir = os.path.join(self.agent_dir("codex"), "own-tool")
        before_fp = hashing.fingerprint_package(own_dir)
        row = [r for r in eng.rows("agent:codex") if r.name == "own-tool" and r.kind == "entity"][0]
        plan = eng.plan(OperationRequest(op="promote", entry_id=row.entry_id))
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        public_copy = os.path.join(self.public, "own-tool")
        self.assertTrue(os.path.isdir(public_copy))
        self.assertEqual(paths.link_kind(public_copy), None)
        after_fp = hashing.fingerprint_package(public_copy)
        self.assertEqual(before_fp.digest, after_fp.digest)
        self.assertEqual(before_fp.file_count, 3)
        self.assertTrue(os.path.isfile(os.path.join(public_copy, "scripts", "run.py")))
        # 原位置变为 Junction 指向公共库
        self.assertEqual(paths.link_kind(own_dir), "junction")
        self.assertEqual(paths.canon(paths.read_link_target(own_dir) or ""), paths.canon(public_copy))
        self.assertEqual(hashing.fingerprint_package(public_copy).digest, before_fp.digest)
        self.assertEqual(hashing.fingerprint_package(paths.resolve_real(own_dir)).digest, before_fp.digest)
        # 归档保留原始实体备份
        arch = [r for r in list_archive(self.cfg.archive_dir) if r.txn_id == res.txn_id][0]
        self.assertEqual(arch.op, "promote")
        self.assertEqual(arch.archived_count, 1)
        backup = os.path.join(self.cfg.archive_dir, res.txn_id, "original", "own-tool")
        self.assertEqual(hashing.fingerprint_package(backup).digest, before_fp.digest)
        # 扫描结果：公共库出现 own-tool，Codex 原入口为链接
        self.assertIn("own-tool", [r.name for r in eng.rows("public")])
        codex_entry = [r for r in eng.rows("agent:codex") if r.name == "own-tool" and r.kind == "link"][0]
        self.assertEqual(codex_entry.health_label, "正常")
        assert_no_dangling_links(self, self.home)
        # 恢复
        rr = eng.restore(res.txn_id)
        self.assertEqual(rr.status, "committed", rr.errors)
        self.assertFalse(paths.lexists(public_copy))
        self.assertIsNone(paths.link_kind(own_dir))
        self.assertEqual(hashing.fingerprint_package(own_dir).digest, before_fp.digest)

    def test_promote_rollback_on_fault_at_every_step(self) -> None:
        eng = self.engine()
        row = [r for r in eng.rows("agent:codex") if r.name == "own-tool" and r.kind == "entity"][0]
        base_plan = eng.plan(OperationRequest(op="promote", entry_id=row.entry_id))
        self.assertTrue(base_plan.executable)
        before = self.snapshot()
        for i in range(len(base_plan.steps)):
            plan = eng.plan(OperationRequest(op="promote", entry_id=row.entry_id))
            res = execute_plan(plan, eng.guard, archive_dir=self.cfg.archive_dir, fault_injector=_fail_at(i))
            self.assertEqual(res.status, "rolled_back", f"step {i} ({base_plan.steps[i].action}) errors={res.errors}")
            self.assertTrue(res.errors)
            self.assertIsNone(res.manifest_path)
            self.assertEqual(self.snapshot(), before, f"step {i} ({base_plan.steps[i].action}) 回滚后文件状态不一致")
            self.assertFalse(paths.lexists(os.path.join(self.public, "own-tool")))
            self.assertFalse(paths.lexists(os.path.join(self.cfg.archive_dir, plan.txn_id, "manifest.json")))
        eng.refresh()
        self.assertEqual(self.snapshot(), before)

    def test_migrate_rollback_on_fault_at_every_step(self) -> None:
        ant = self.agent_dir("antigravity")
        self.make_skill(os.path.join(ant, "solo"), name="solo", files={"x.txt": "data"})
        eng = self.engine()
        row = self.row("agent:antigravity", "solo")
        base_plan = eng.plan(OperationRequest(op="migrate", entry_id=row.entry_id, agent_id="workbuddy"))
        self.assertTrue(base_plan.executable)
        before = self.snapshot()
        for i in range(len(base_plan.steps)):
            plan = eng.plan(OperationRequest(op="migrate", entry_id=row.entry_id, agent_id="workbuddy"))
            res = execute_plan(plan, eng.guard, archive_dir=self.cfg.archive_dir, fault_injector=_fail_at(i))
            self.assertEqual(res.status, "rolled_back", f"step {i} errors={res.errors}")
            self.assertEqual(self.snapshot(), before, f"step {i} ({base_plan.steps[i].action}) 回滚后文件状态不一致")
        eng.refresh()
        self.assertEqual(self.snapshot(), before)

    def test_delete_public_rollback_on_fault_at_every_step(self) -> None:
        self.bind_link("antigravity", "alpha")
        eng = self.engine()
        row = self.row("public", "alpha")
        base_plan = eng.plan(OperationRequest(op="delete_public", package_id=row.package_id))
        self.assertTrue(base_plan.executable)
        before = self.snapshot()
        for i in range(len(base_plan.steps)):
            plan = eng.plan(OperationRequest(op="delete_public", package_id=row.package_id))
            res = execute_plan(plan, eng.guard, archive_dir=self.cfg.archive_dir, fault_injector=_fail_at(i))
            self.assertEqual(res.status, "rolled_back", f"step {i} errors={res.errors}")
            self.assertEqual(self.snapshot(), before, f"step {i} ({base_plan.steps[i].action}) 回滚后文件状态不一致")
            assert_no_dangling_links(self, self.home)
        eng.refresh()
        self.assertEqual(self.snapshot(), before)

    # ---- share / migrate ----
    def test_share_execute_and_restore(self) -> None:
        ant = self.agent_dir("antigravity")
        self.make_skill(os.path.join(ant, "solo"), name="solo", files={"f.txt": "solo"})
        eng = self.engine()
        row = self.row("agent:antigravity", "solo")
        plan = eng.plan(OperationRequest(op="share", entry_id=row.entry_id, agent_id="workbuddy"))
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        link = os.path.join(self.agent_dir("workbuddy"), "solo")
        self.assertEqual(paths.link_kind(link), "junction")
        self.assertEqual(paths.canon(paths.read_link_target(link) or ""), paths.canon(os.path.join(ant, "solo")))
        # 原件未移动
        self.assertIsNone(paths.link_kind(os.path.join(ant, "solo")))
        self.assertEqual([r.kind for r in eng.rows("agent:antigravity") if r.name == "solo"], ["entity"])
        rr = eng.restore(res.txn_id)
        self.assertEqual(rr.status, "committed", rr.errors)
        self.assertFalse(paths.lexists(link))
        self.assertTrue(os.path.isfile(os.path.join(ant, "solo", "f.txt")))

    def test_migrate_execute_and_restore(self) -> None:
        ant = self.agent_dir("antigravity")
        self.make_skill(os.path.join(ant, "solo"), name="solo", files={"f.txt": "solo"})
        eng = self.engine()
        snap_before = self.snapshot()
        row = self.row("agent:antigravity", "solo")
        plan = eng.plan(OperationRequest(op="migrate", entry_id=row.entry_id, agent_id="workbuddy"))
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)
        old_path = os.path.join(ant, "solo")
        new_path = os.path.join(self.agent_dir("workbuddy"), "solo")
        self.assertEqual(paths.link_kind(old_path), "junction")
        self.assertEqual(paths.canon(paths.read_link_target(old_path) or ""), paths.canon(new_path))
        self.assertIsNone(paths.link_kind(new_path))
        self.assertTrue(os.path.isfile(os.path.join(new_path, "f.txt")))
        self.assertEqual([r.kind for r in eng.rows("agent:workbuddy") if r.name == "solo"], ["entity"])
        self.assertEqual([r.kind for r in eng.rows("agent:antigravity") if r.name == "solo"], ["link"])
        assert_no_dangling_links(self, self.home)
        rr = eng.restore(res.txn_id)
        self.assertEqual(rr.status, "committed", rr.errors)
        self.assertEqual(self.snapshot(), snap_before)

    # ---- restore 故障回滚 ----
    def test_restore_fault_rolls_back_to_committed_state(self) -> None:
        eng = self.engine()
        row = [r for r in eng.rows("agent:codex") if r.name == "own-tool" and r.kind == "entity"][0]
        plan = eng.plan(OperationRequest(op="promote", entry_id=row.entry_id))
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed")
        post_commit = self.snapshot()
        # 恢复流程：移除链接、移除公共副本、还原原件 —— 在每一步注入失败都应回到已提交状态
        for i in range(3):
            rr = restore_transaction(self.cfg.archive_dir, res.txn_id, eng.guard, fault_injector=_fail_at(i))
            self.assertEqual(rr.status, "rolled_back", f"restore step {i} errors={rr.errors}")
            self.assertEqual(self.snapshot(), post_commit, f"restore step {i} 回滚后状态不一致")
        # 最后一次正常恢复成功
        rr = eng.restore(res.txn_id)
        self.assertEqual(rr.status, "committed", rr.errors)
        self.assertIsNone(paths.link_kind(os.path.join(self.agent_dir("codex"), "own-tool")))


class GuardTests(SandboxFixture):
    def setUp(self) -> None:
        super().setUp()
        self.public_skill("alpha")
        self.guard = WriteGuard(self.root)

    def test_guard_rejects_outside_and_traversal(self) -> None:
        outside = os.path.join(os.path.dirname(self.root), "skilldock-outside-" + os.path.basename(self.root))
        with self.assertRaises(GuardError):
            self.guard.check(outside)
        with self.assertRaises(GuardError):
            self.guard.check(os.path.join(self.root, "..", "escape"))
        with self.assertRaises(GuardError):
            self.guard.check(os.path.join(self.root, "a", "..", "..", "escape"))
        # 模拟根内正常路径允许
        ok = self.guard.check(os.path.join(self.root, "home", "x"))
        self.assertTrue(paths.is_within(ok, self.root))

    def test_guard_rejects_junction_escape(self) -> None:
        outside = paths.norm_path(tempfile.mkdtemp(prefix="skilldock-outside-"))
        self.addCleanup(lambda: hashing.remove_tree(outside))
        escape = os.path.join(self.root, "escape-link")
        paths.create_junction(escape, outside)
        self.addCleanup(lambda: paths.remove_link(escape) if paths.lexists(escape) else None)
        # 通过越界 Junction 写入 → 父目录解析后越界，拒绝
        with self.assertRaises(GuardError):
            self.guard.check(os.path.join(escape, "evil.txt"))
        with self.assertRaises(GuardError):
            self.guard.check_link_target(os.path.join(self.root, "new-link"), outside)
        # 链接入口自身允许被移除（只删链接）
        self.guard.check(escape, follow_final=False)

    def test_guard_rejects_sim_root_inside_deny_root(self) -> None:
        real = os.path.join(self.root, "real-home")
        os.makedirs(os.path.join(real, "nested"), exist_ok=True)
        with self.assertRaises(GuardError):
            WriteGuard(os.path.join(real, "nested"), deny_roots=[real])
        with self.assertRaises(GuardError):
            WriteGuard(os.path.join(self.root, "nonexistent-sim-root"))

    def test_tampered_plan_path_outside_sandbox_is_rejected(self) -> None:
        outside = paths.norm_path(tempfile.mkdtemp(prefix="skilldock-outside-"))
        self.addCleanup(lambda: hashing.remove_tree(outside))
        target = os.path.join(self.root, "home", ".agents", "skills", "alpha")
        plan = OperationPlan(
            plan_id="plan-tampered",
            txn_id="txn-tampered-001",
            op="bind",
            title="tampered",
            summary="tampered plan",
            environment="sandbox",
            executable=True,
            steps=[PlanStep(index=0, action="create_junction", description="越界创建", params={"link": os.path.join(outside, "evil"), "target": target})],
            archive_dir=self.cfg.archive_dir,
        )
        guard = WriteGuard(self.root)
        res = execute_plan(plan, guard, archive_dir=self.cfg.archive_dir)
        self.assertEqual(res.status, "rolled_back")
        self.assertTrue(any("GuardError" in e for e in res.errors))
        self.assertFalse(paths.lexists(os.path.join(outside, "evil")))

    def test_blocked_plan_and_missing_guard_rejected(self) -> None:
        eng = self.engine()
        self.agent_dir("workbuddy")
        eng.refresh()
        alpha = self.row("public", "alpha")
        blocked = eng.plan(OperationRequest(op="bind", package_id=alpha.package_id, agent_id="codex"))
        self.assertFalse(blocked.executable)
        with self.assertRaises(PlanNotExecutable):
            execute_plan(blocked, eng.guard, archive_dir=self.cfg.archive_dir)
        ok_plan = eng.plan(OperationRequest(op="bind", package_id=alpha.package_id, agent_id="workbuddy"))
        self.assertTrue(ok_plan.executable)
        with self.assertRaises(RealWriteForbidden):
            execute_plan(ok_plan, None)
        # 真实环境 Engine 无法执行/恢复
        from skilldock.config import load_config
        from skilldock.engine import Engine

        real_cfg = load_config()
        if os.path.isdir(real_cfg.public_library.path):
            real_eng = Engine(real_cfg)
            with self.assertRaises(RealWriteForbidden):
                real_eng.execute(ok_plan)
            with self.assertRaises(RealWriteForbidden):
                real_eng.restore("anything")


if __name__ == "__main__":
    unittest.main()
