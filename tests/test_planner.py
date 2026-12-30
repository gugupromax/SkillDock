"""规划器测试：干运行计划、冲突检查、真实环境强制不可执行。"""
from __future__ import annotations

import os
import unittest

from skilldock.domain.models import OperationRequest
from skilldock.executor import execute_plan
from skilldock.filesystem import RealWriteForbidden

from .helpers import SandboxFixture


class PlannerTests(SandboxFixture):
    def setUp(self) -> None:
        super().setUp()
        self.public_skill("alpha", description="公共 alpha")
        self.public_skill("beta", description="公共 beta")
        self.agent_skill("codex", "own-tool", files={"scripts/run.py": "print('own')"})
        self.bind_link("workbuddy", "alpha")

    # ---- bind ----
    def test_bind_plan_creates_junction_without_copy(self) -> None:
        eng = self.engine()
        beta = self.row("public", "beta")
        plan = eng.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="workbuddy"))
        self.assertTrue(plan.executable)
        self.assertEqual([s.action for s in plan.steps], ["create_junction", "verify_link", "write_manifest"])
        self.assertIn("不复制", plan.summary)
        self.assertEqual(plan.steps[0].params["link"], os.path.join(self.agent_dir("workbuddy"), "beta"))
        self.assertEqual(plan.steps[0].params["target"], os.path.join(self.public, "beta"))
        # 干运行不触碰文件系统
        self.assertFalse(os.path.lexists(os.path.join(self.agent_dir("workbuddy"), "beta")))

    def test_bind_to_native_discovery_blocked(self) -> None:
        eng = self.engine()
        beta = self.row("public", "beta")
        plan = eng.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="codex"))
        self.assertFalse(plan.executable)
        self.assertIn("native_discovery", [c.code for c in plan.blocking()])
        self.assertEqual(plan.steps, [])
        # DSH 同样原生发现
        plan_dsh = eng.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="dsh"))
        self.assertIn("native_discovery", [c.code for c in plan_dsh.blocking()])

    def test_bind_absent_agent_dir_blocked(self) -> None:
        eng = self.engine()
        beta = self.row("public", "beta")
        plan = eng.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="claude_code"))
        self.assertFalse(plan.executable)
        self.assertIn("agent_dir_absent", [c.code for c in plan.blocking()])
        self.assertFalse(os.path.exists(self.cfg.agent("claude_code").skill_dir))

    def test_bind_existing_entity_conflict(self) -> None:
        self.agent_skill("workbuddy", "beta", description="WorkBuddy 已有同名实体")
        eng = self.engine()
        beta = self.row("public", "beta")
        plan = eng.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="workbuddy"))
        self.assertFalse(plan.executable)
        self.assertIn("name_conflict", [c.code for c in plan.blocking()])

    def test_bind_already_bound_is_noop_info(self) -> None:
        eng = self.engine()
        alpha = self.row("public", "alpha")
        plan = eng.plan(OperationRequest(op="bind", package_id=alpha.package_id, agent_id="workbuddy"))
        self.assertFalse(plan.executable)
        self.assertEqual([c.code for c in plan.infos()], ["already_bound"])

    def test_bind_existing_link_to_other_target_conflict(self) -> None:
        foreign = self.agent_skill("antigravity", "beta", description="别的 beta")
        self.junction(os.path.join(self.agent_dir("workbuddy"), "beta"), foreign)
        eng = self.engine()
        beta = self.row("public", "beta")
        plan = eng.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="workbuddy"))
        self.assertFalse(plan.executable)
        self.assertIn("target_conflict", [c.code for c in plan.blocking()])

    def test_bind_non_public_blocked(self) -> None:
        eng = self.engine()
        own = self.row("agent:codex", "own-tool")
        plan = eng.plan(OperationRequest(op="bind", entry_id=own.entry_id, agent_id="workbuddy"))
        self.assertFalse(plan.executable)
        self.assertIn("not_public", [c.code for c in plan.blocking()])

    # ---- unbind ----
    def test_unbind_link_plan_only_moves_link(self) -> None:
        eng = self.engine()
        row = self.row("agent:workbuddy", "alpha")
        plan = eng.plan(OperationRequest(op="unbind", entry_id=row.entry_id))
        self.assertTrue(plan.executable)
        self.assertEqual([s.action for s in plan.steps], ["assert_link", "archive_link", "write_manifest"])
        self.assertIn("不删除", " ".join(plan.notes))
        self.assertEqual(plan.affected_agents[0]["agent_id"], "workbuddy")

    def test_unbind_entity_blocked(self) -> None:
        eng = self.engine()
        row = self.row("agent:codex", "own-tool")
        plan = eng.plan(OperationRequest(op="unbind", entry_id=row.entry_id))
        self.assertFalse(plan.executable)
        self.assertIn("not_a_link", [c.code for c in plan.blocking()])

    def test_unbind_native_blocked(self) -> None:
        eng = self.engine()
        row = self.row("agent:codex", "alpha", kind="native")
        plan = eng.plan(OperationRequest(op="unbind", entry_id=row.entry_id))
        self.assertFalse(plan.executable)
        self.assertIn("native_discovery", [c.code for c in plan.blocking()])

    def test_unbind_broken_link_allowed_with_warning(self) -> None:
        self.broken_link("workbuddy", "broken-one")
        eng = self.engine()
        row = self.row("agent:workbuddy", "broken-one")
        plan = eng.plan(OperationRequest(op="unbind", entry_id=row.entry_id))
        self.assertTrue(plan.executable)
        self.assertEqual([c.code for c in plan.warnings()], ["broken_link"])

    # ---- delete_owned ----
    def test_delete_owned_lists_referring_entries_first(self) -> None:
        # 另一个 Agent 链接到 Codex 自有原件
        own_dir = os.path.join(self.agent_dir("codex"), "own-tool")
        self.junction(os.path.join(self.agent_dir("workbuddy"), "own-tool"), own_dir)
        eng = self.engine()
        own = self.row("agent:codex", "own-tool")
        plan = eng.plan(OperationRequest(op="delete_owned", entry_id=own.entry_id))
        self.assertTrue(plan.executable)
        self.assertEqual([s.action for s in plan.steps], ["archive_link", "archive_entity", "write_manifest"])
        self.assertEqual(plan.steps[0].params["path"], os.path.join(self.agent_dir("workbuddy"), "own-tool"))
        self.assertEqual(plan.steps[1].params["path"], own_dir)
        actions = {(e["scope"], e["action"]) for e in plan.affected_entries}
        self.assertIn(("WorkBuddy", "解除链接并归档"), actions)
        self.assertIn(("Codex", "删除独立原件（归档）"), actions)

    def test_delete_owned_blocks_public_and_protected(self) -> None:
        eng = self.engine()
        alpha = self.row("public", "alpha")
        plan = eng.plan(OperationRequest(op="delete_owned", package_id=alpha.package_id))
        self.assertFalse(plan.executable)
        self.assertIn("use_delete_public", [c.code for c in plan.blocking()])
        # 链接入口不能用 delete_owned
        link = self.row("agent:workbuddy", "alpha")
        plan2 = eng.plan(OperationRequest(op="delete_owned", entry_id=link.entry_id))
        self.assertIn("not_entity", [c.code for c in plan2.blocking()])
        # 保护项
        sysdir = os.path.join(self.agent_dir("codex"), ".system", "sys-skill")
        self.make_skill(sysdir, name="sys-skill")
        eng.refresh()
        sysrow = [r for r in eng.rows("protected") if r.name.endswith("sys-skill")][0]
        plan3 = eng.plan(OperationRequest(op="delete_owned", entry_id=sysrow.entry_id))
        self.assertIn("protected", [c.code for c in plan3.blocking()])

    # ---- delete_public ----
    def test_delete_public_lists_all_agents_and_native(self) -> None:
        self.bind_link("antigravity", "alpha")
        eng = self.engine()
        alpha = self.row("public", "alpha")
        plan = eng.plan(OperationRequest(op="delete_public", package_id=alpha.package_id))
        self.assertTrue(plan.executable)
        self.assertEqual([s.action for s in plan.steps], ["archive_link", "archive_link", "archive_entity", "write_manifest"])
        agents = {a["agent_name"]: a["action"] for a in plan.affected_agents}
        self.assertIn("WorkBuddy", agents)
        self.assertIn("Antigravity", agents)
        self.assertIn("Codex", agents)
        self.assertIn("DSH", agents)
        self.assertIn("原生发现", agents["Codex"])
        self.assertIn("原生发现", agents["DSH"])
        self.assertEqual([c.code for c in plan.warnings()], ["native_visibility"])
        # 链接先解，实体最后
        self.assertEqual(plan.steps[-2].action, "archive_entity")
        self.assertEqual(plan.steps[-2].params["path"], os.path.join(self.public, "alpha"))

    def test_delete_public_mentions_same_name_independent_copy(self) -> None:
        self.public_skill("media-kit", description="公共版本")
        ant = self.agent_dir("antigravity")
        self.make_skill(os.path.join(ant, "media-kit"), name="media-kit", description="Antigravity 独立版本")
        eng = self.engine()
        row = self.row("public", "media-kit")
        plan = eng.plan(OperationRequest(op="delete_public", package_id=row.package_id))
        self.assertTrue(plan.executable)
        self.assertIn("same_name_independent", [c.code for c in plan.infos()])
        self.assertNotIn("Antigravity", [a["agent_name"] for a in plan.affected_agents])
        # 独立副本本身不应被标记为受影响入口
        self.assertFalse(any(e["scope"] == "Antigravity 自有" for e in plan.affected_entries))

    def test_delete_public_blocked_by_out_of_boundary_link(self) -> None:
        # 项目里有一个指向公共 alpha 的链接（越界）
        proj_root = self.cfg.project("proj-alpha").root
        self.junction(os.path.join(proj_root, ".agents", "skills", "alpha"), os.path.join(self.public, "alpha"))
        eng = self.engine()
        alpha = self.row("public", "alpha")
        plan = eng.plan(OperationRequest(op="delete_public", package_id=alpha.package_id))
        self.assertFalse(plan.executable)
        self.assertIn("out_of_boundary", [c.code for c in plan.blocking()])

    # ---- promote ----
    def test_promote_plan_copies_verifies_and_backfills_link(self) -> None:
        eng = self.engine()
        own = self.row("agent:codex", "own-tool")
        plan = eng.plan(OperationRequest(op="promote", entry_id=own.entry_id))
        self.assertTrue(plan.executable)
        actions = [s.action for s in plan.steps]
        for expected in ("assert_absent", "stage_copy", "verify_hash", "rename", "verify_hash", "archive_entity", "create_junction", "verify_link", "write_manifest"):
            self.assertIn(expected, actions)
        self.assertEqual(plan.steps[0].params["path"], os.path.join(self.public, "own-tool"))
        self.assertIn("哈希", plan.summary)

    def test_promote_name_conflict_different_content(self) -> None:
        self.public_skill("own-tool", description="公共库里不同内容", files={"scripts/run.py": "print('public')"})
        eng = self.engine()
        own = [r for r in eng.rows("agent:codex") if r.name == "own-tool" and r.kind == "entity"][0]
        plan = eng.plan(OperationRequest(op="promote", entry_id=own.entry_id))
        self.assertFalse(plan.executable)
        self.assertIn("name_conflict", [c.code for c in plan.blocking()])

    def test_promote_same_content_already_in_public_blocked(self) -> None:
        # 构造公共库里同名同内容的包
        self.make_skill(os.path.join(self.public, "own-tool"), name="own-tool", description="Agent 自有技能", files={"scripts/run.py": "print('own')"})
        eng = self.engine()
        own = [r for r in eng.rows("agent:codex") if r.name == "own-tool" and r.kind == "entity"][0]
        plan = eng.plan(OperationRequest(op="promote", entry_id=own.entry_id))
        self.assertFalse(plan.executable)
        self.assertIn("already_in_public", [c.code for c in plan.blocking()])

    def test_promote_project_skill_blocked(self) -> None:
        self.project_skill("proj-alpha", "proj-skill")
        eng = self.engine()
        row = self.row("project:proj-alpha", "proj-skill", kind="entity")
        plan = eng.plan(OperationRequest(op="promote", entry_id=row.entry_id))
        self.assertFalse(plan.executable)
        self.assertIn("project_scope", [c.code for c in plan.blocking()])

    # ---- share / migrate ----
    def test_share_does_not_move_original(self) -> None:
        ant = self.agent_dir("antigravity")
        self.make_skill(os.path.join(ant, "solo"), name="solo")
        eng = self.engine()
        row = self.row("agent:antigravity", "solo")
        plan = eng.plan(OperationRequest(op="share", entry_id=row.entry_id, agent_id="workbuddy"))
        self.assertTrue(plan.executable)
        self.assertEqual([s.action for s in plan.steps], ["assert_absent", "create_junction", "verify_link", "write_manifest"])
        self.assertIn("不移动原件", plan.summary)
        self.assertIn("不移动原件", " ".join(plan.notes))

    def test_migrate_moves_original_and_backfills(self) -> None:
        ant = self.agent_dir("antigravity")
        self.make_skill(os.path.join(ant, "solo"), name="solo")
        eng = self.engine()
        row = self.row("agent:antigravity", "solo")
        plan = eng.plan(OperationRequest(op="migrate", entry_id=row.entry_id, agent_id="workbuddy"))
        self.assertTrue(plan.executable)
        self.assertEqual([s.action for s in plan.steps], ["assert_absent", "rename", "assert_skill", "create_junction", "verify_link", "write_manifest"])
        rename = plan.steps[1]
        self.assertEqual(rename.params["src"], os.path.join(ant, "solo"))
        self.assertEqual(rename.params["dst"], os.path.join(self.agent_dir("workbuddy"), "solo"))
        self.assertTrue(rename.params.get("move_back"))

    def test_agent_to_agent_conflicts(self) -> None:
        ant = self.agent_dir("antigravity")
        self.make_skill(os.path.join(ant, "solo"), name="solo")
        eng = self.engine()
        row = self.row("agent:antigravity", "solo")
        # 目标为原生发现客户端 → 阻止
        p1 = eng.plan(OperationRequest(op="share", entry_id=row.entry_id, agent_id="codex"))
        self.assertIn("native_discovery", [c.code for c in p1.blocking()])
        # 同 Agent
        p2 = eng.plan(OperationRequest(op="migrate", entry_id=row.entry_id, agent_id="antigravity"))
        self.assertIn("same_agent", [c.code for c in p2.blocking()])
        # 目标目录不存在
        p3 = eng.plan(OperationRequest(op="share", entry_id=row.entry_id, agent_id="claude_code"))
        self.assertIn("agent_dir_absent", [c.code for c in p3.blocking()])
        # 目标已有同名实体
        self.agent_skill("workbuddy", "solo")
        p4 = eng.plan(OperationRequest(op="share", entry_id=row.entry_id, agent_id="workbuddy"))
        self.assertIn("name_conflict", [c.code for c in p4.blocking()])
        # 源是链接 → 阻止
        p5 = eng.plan(OperationRequest(op="share", entry_id=self.row("agent:workbuddy", "alpha").entry_id, agent_id="antigravity"))
        self.assertIn("not_entity", [c.code for c in p5.blocking()])
        # 项目技能不跨 Agent
        self.project_skill("proj-alpha", "proj-skill")
        eng.refresh()
        prow = self.row("project:proj-alpha", "proj-skill", kind="entity")
        p6 = eng.plan(OperationRequest(op="share", entry_id=prow.entry_id, agent_id="workbuddy"))
        self.assertIn("project_scope", [c.code for c in p6.blocking()])


class RealEnvironmentPlanGuardTest(unittest.TestCase):
    def test_real_plan_cannot_execute(self) -> None:
        from skilldock.config import load_config
        from skilldock.engine import Engine

        cfg = load_config()
        if not os.path.isdir(cfg.public_library.path):
            self.skipTest("真实公共库不存在，跳过")
        eng = Engine(cfg)
        self.assertFalse(eng.is_sandbox)
        self.assertIsNone(eng.guard)
        rows = eng.rows("public")
        target = [r for r in rows if r.name not in {x.name for x in eng.rows("agent:workbuddy")}]
        target_row = target[0] if target else rows[0]
        plan = eng.plan(OperationRequest(op="bind", package_id=target_row.package_id, agent_id="workbuddy"))
        self.assertFalse(plan.executable)
        self.assertTrue(any(c.code == "real_read_only" for c in plan.conflicts))
        with self.assertRaises(RealWriteForbidden):
            execute_plan(plan, None)
        with self.assertRaises(RealWriteForbidden):
            eng.execute(plan)
        # 即使伪造一个 guard，只要 plan.environment=real 也必须拒绝
        from skilldock.filesystem import WriteGuard

        import tempfile

        with tempfile.TemporaryDirectory() as td:
            guard = WriteGuard(td)
            with self.assertRaises(RealWriteForbidden):
                execute_plan(plan, guard)


if __name__ == "__main__":
    unittest.main()
