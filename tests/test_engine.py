"""Engine 门面测试：行/筛选/详情/项目覆盖层/导出/归档列表/沙箱种子。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest

from skilldock import hashing, paths
from skilldock.config import load_config
from skilldock.domain.models import OperationRequest
from skilldock.engine import Engine
from skilldock.sandbox import seed_sandbox

from .helpers import SandboxFixture


class EngineViewTests(SandboxFixture):
    def setUp(self) -> None:
        super().setUp()
        self.write_guide()
        self.public_skill("alpha", description="公共 alpha 描述", body="相关技能：beta")
        self.public_skill("beta", description="公共 beta 描述", files={"scripts/b.py": "print('b')"})
        self.public_skill("browser-skill", description="浏览器技能")
        self.agent_skill("codex", "own-tool", description="Codex 自有")
        self.bind_link("workbuddy", "alpha")
        self.broken_link("workbuddy", "broken-one")
        os.makedirs(os.path.join(self.public, "no-md"))

    def test_scopes_and_rows(self) -> None:
        eng = self.engine()
        scopes = {s.key: s for s in eng.scopes()}
        self.assertIn("overview", scopes)
        self.assertIn("public", scopes)
        self.assertIn("agent:codex", scopes)
        self.assertIn("agent:workbuddy", scopes)
        self.assertIn("agent:dsh", scopes)
        self.assertIn("protected", scopes) if any(e.kind == "protected" for e in eng.scan.entries.values()) else None
        self.assertEqual(scopes["public"].count, 3)
        self.assertEqual(len(eng.rows("public")), 4)
        self.assertEqual(scopes["agent:workbuddy"].status, "ok")
        self.assertEqual(scopes["agent:dsh"].status, "warn")
        # overview 只列唯一包
        ov = eng.rows("overview")
        names = [r.name for r in ov]
        self.assertEqual(names.count("alpha"), 1)
        self.assertIn("browser-skill", names)
        # workbuddy 行包含断链
        wb = {r.name: r for r in eng.rows("agent:workbuddy")}
        self.assertEqual(wb["alpha"].kind, "link")
        self.assertEqual(wb["broken-one"].health_label, "断链")
        # 公共库包含缺失项（无 SKILL.md）
        pub = {r.name: r for r in eng.rows("public")}
        self.assertEqual(pub["no-md"].health_label, "缺失")
        # codex 行包含自有实体与原生发现
        codex = {r.name: r.kind for r in eng.rows("agent:codex")}
        self.assertEqual(codex["own-tool"], "entity")
        self.assertEqual(codex["alpha"], "native")

    def test_search_and_status_filters(self) -> None:
        eng = self.engine()
        rows = eng.rows("overview")
        self.assertEqual([r.name for r in eng.filter_rows(rows, "alpha")], ["alpha"])
        self.assertEqual([r.name for r in eng.filter_rows(rows, "浏览器")], ["browser-skill"])
        self.assertEqual([r.name for r in eng.filter_rows(rows, "公共 beta")], ["beta"])
        # 状态筛选
        wb_rows = eng.rows("agent:workbuddy")
        issues = eng.filter_rows(wb_rows, "", "issues")
        self.assertEqual([r.name for r in issues], ["broken-one"])
        ok_rows = eng.filter_rows(wb_rows, "", "ok")
        self.assertEqual([r.name for r in ok_rows], ["alpha"])
        broken = eng.filter_rows(wb_rows, "", "broken_link")
        self.assertEqual([r.name for r in broken], ["broken-one"])
        # 组合：搜索 + 状态
        self.assertEqual(eng.filter_rows(wb_rows, "alpha", "ok")[0].name, "alpha")
        self.assertEqual(eng.filter_rows(wb_rows, "alpha", "issues"), [])

    def test_detail_contains_fields_preview_usage_links_and_adaptation(self) -> None:
        eng = self.engine()
        alpha_row = self.row("public", "alpha")
        d = eng.detail(alpha_row)
        labels = [f[0] for f in d["fields"]]
        self.assertIn("真实位置", labels)
        self.assertIn("来源", labels)
        self.assertIn("管理状态", labels)
        self.assertIn("name: alpha", d["preview"])
        self.assertEqual(d["usages"]["section"], "演示技能")
        self.assertEqual(d["usages"]["suitable"], "演示用基础技能：整理清单与步骤")
        self.assertEqual(d["references"][0]["skill"], "beta")
        link_scopes = [l["scope"] for l in d["links"]]
        self.assertIn("WorkBuddy", link_scopes)
        self.assertTrue(any(a["agent_id"] == "codex" for a in d["visible"]))
        # 适配元数据：browser-skill 在配置中为部分支持，未列出的技能为未知
        b_row = self.row("public", "browser-skill")
        bd = eng.detail(b_row)
        codex_ad = [a for a in bd["adaptations"] if a["agent_id"] == "codex"][0]
        self.assertEqual(codex_ad["support_label"], "部分支持")
        self.assertTrue(codex_ad["tool_constraints"])
        alpha_ad = [a for a in d["adaptations"] if a["agent_id"] == "codex"][0]
        self.assertEqual(alpha_ad["support_label"], "未知（未评估）")
        # 入口行详情包含链接目标
        entry_row = self.row("agent:workbuddy", "alpha")
        ed = eng.detail(entry_row)
        elabels = dict(ed["fields"])
        self.assertIn("入口类型", elabels)
        self.assertIn("Junction", elabels["入口类型"])
        self.assertEqual(paths.canon(elabels["链接目标"]), paths.canon(os.path.join(self.public, "alpha")))

    def test_export_scan_json(self) -> None:
        eng = self.engine()
        out = os.path.join(self.root, "export", "scan.json")
        eng.export_scan_json(out)
        with open(out, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["environment"], "sandbox")
        self.assertIn("stats", data)
        self.assertGreater(len(data["packages"]), 0)
        self.assertGreater(len(data["entries"]), 0)
        self.assertTrue(any(p["name"] == "alpha" for p in data["packages"]))


class ProjectOverlayTests(SandboxFixture):
    def test_add_and_remove_user_project_only_changes_overlay(self) -> None:
        # 准备一个外部项目目录
        proj_root = os.path.join(self.root, "external-project")
        skill_dir = os.path.join(proj_root, ".agents", "skills", "extra-skill")
        self.make_skill(skill_dir, name="extra-skill", description="外部项目技能")
        eng = self.engine()
        before_snapshot = self.snapshot(proj_root)
        before_home = self.snapshot()
        proj = eng.add_project(proj_root, "外部项目")
        self.assertEqual(proj.name, "外部项目")
        self.assertFalse(proj.builtin)
        scopes = {s.key for s in eng.scopes()}
        self.assertIn(f"project:{proj.id}", scopes)
        rows = eng.rows(f"project:{proj.id}")
        self.assertEqual([r.name for r in rows], ["extra-skill"])
        # 覆盖层持久化，且未触碰技能文件
        self.assertTrue(os.path.isfile(self.cfg.overlay_path))
        self.assertEqual(self.snapshot(proj_root), before_snapshot)
        self.assertEqual(self.snapshot(), before_home)
        # 重复添加被拒绝
        with self.assertRaises(ValueError):
            eng.add_project(proj_root)
        # 新建 Engine 仍能看到（持久化生效）
        eng2 = Engine(load_config(sim_root=self.root))
        self.assertIn(f"project:{proj.id}", {s.key for s in eng2.scopes()})
        # 移除用户项目：只改覆盖层，不删除任何文件
        eng.remove_project(proj.id)
        self.assertNotIn(f"project:{proj.id}", {s.key for s in eng.scopes()})
        self.assertTrue(os.path.isfile(os.path.join(skill_dir, "SKILL.md")))
        self.assertEqual(self.snapshot(proj_root), before_snapshot)
        self.assertEqual(self.snapshot(), before_home)
        with open(self.cfg.overlay_path, encoding="utf-8") as fh:
            overlay = json.load(fh)
        self.assertEqual(overlay["added"], [])

    def test_remove_builtin_project_is_reversible_hide(self) -> None:
        self.project_skill("proj-alpha", "proj-skill")
        eng = self.engine()
        before = self.snapshot()
        self.assertIn("project:proj-alpha", {s.key for s in eng.scopes()})
        eng.remove_project("proj-alpha")
        self.assertNotIn("project:proj-alpha", {s.key for s in eng.scopes()})
        self.assertEqual(self.snapshot(), before)  # 文件未动
        with open(self.cfg.overlay_path, encoding="utf-8") as fh:
            overlay = json.load(fh)
        self.assertIn("proj-alpha", overlay["hidden"])
        # 重新加载后仍保持隐藏
        eng2 = Engine(load_config(sim_root=self.root))
        self.assertNotIn("project:proj-alpha", {s.key for s in eng2.scopes()})


class ArchiveAndSandboxTests(SandboxFixture):
    def test_archive_records_and_restore_status(self) -> None:
        self.public_skill("alpha")
        self.agent_dir("workbuddy")
        eng = self.engine()
        plan = eng.plan(OperationRequest(op="bind", package_id=self.row("public", "alpha").package_id, agent_id="workbuddy"))
        res = eng.execute(plan)
        self.assertEqual(res.status, "committed")
        recs = eng.archive_records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].txn_id, plan.txn_id)
        self.assertEqual(recs[0].status, "committed")
        self.assertEqual(recs[0].op, "bind")
        self.assertEqual(eng.restore(plan.txn_id).status, "committed")
        recs = eng.archive_records()
        self.assertEqual(recs[0].status, "restored")
        self.assertTrue(recs[0].restored_at)

    def test_seed_sandbox_and_scan(self) -> None:
        with tempfile.TemporaryDirectory(prefix="skilldock-seed-") as td:
            sim = os.path.join(td, "sim")
            info = seed_sandbox(sim)
            self.assertEqual(paths.canon(info["sim_root"]), paths.canon(sim))
            eng = Engine(load_config(sim_root=sim))
            stats = eng.scan.stats
            self.assertEqual(stats["public_packages"], 5)
            self.assertEqual(stats["broken_links"], 1)
            self.assertEqual(stats["same_name_other"], 2)
            self.assertGreater(stats["links"], 5)
            names = [r.name for r in eng.rows("overview")]
            self.assertIn("alpha", names)
            self.assertIn("own-tool", names)
            # 种子可重建（reset），不残留旧事务
            seed_sandbox(sim, reset=True)
            eng2 = Engine(load_config(sim_root=sim))
            self.assertEqual(eng2.scan.stats["broken_links"], 1)
            # 清理（含断链 Junction）
            hashing.remove_tree(sim)


class ConfigLocalOverrideTests(unittest.TestCase):
    """config/local.json（gitignore 的本机覆盖）应叠加在 default.json 之上。"""

    def test_local_json_overrides_projects_and_references(self) -> None:
        src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "default.json")
        with tempfile.TemporaryDirectory(prefix="skilldock-cfg-") as td:
            with open(src, encoding="utf-8") as fh:
                base = json.load(fh)
            cfg_path = os.path.join(td, "default.json")
            with open(cfg_path, "w", encoding="utf-8") as fh:
                json.dump(base, fh, ensure_ascii=False)
            before = load_config(cfg_path)
            local_pid = before.projects[0].id if before.projects else "project-a"

            local = {
                "projects": [
                    {
                        "id": local_pid,
                        "name": "本机项目",
                        "root": os.path.join(td, "proj-real"),
                        "entry_dirs": [{"agent_id": "codex", "rel_path": ".agents\\skills", "label": ".agents/skills"}],
                    }
                ],
                "references": {"codex_guide": os.path.join(td, "guide.md")},
            }
            with open(os.path.join(td, "local.json"), "w", encoding="utf-8") as fh:
                json.dump(local, fh, ensure_ascii=False)

            after = load_config(cfg_path)
            self.assertEqual([p.id for p in after.projects], [local_pid])
            self.assertEqual(after.projects[0].name, "本机项目")
            self.assertEqual(paths.canon(after.projects[0].root), paths.canon(os.path.join(td, "proj-real")))
            self.assertEqual(paths.canon(after.guide_path), paths.canon(os.path.join(td, "guide.md")))
            # 其余键（agents / public_library）仍来自 default.json
            self.assertEqual([a.id for a in after.agents], [a.id for a in before.agents])
            self.assertEqual(after.public_library.path, before.public_library.path)
            # 没有 local.json 时保持示例配置
            os.remove(os.path.join(td, "local.json"))
            again = load_config(cfg_path)
            self.assertEqual([p.id for p in again.projects], [p.id for p in before.projects])


if __name__ == "__main__":
    unittest.main()
