"""扫描器测试：有效 Junction、断链、同名不同内容、原生发现、项目边界、保护项、未知/缺失。"""
from __future__ import annotations

import os
import unittest

from skilldock import hashing, paths
from skilldock.config import load_config
from skilldock.domain.models import Origin
from skilldock.engine import Engine
from skilldock.scanner import scan_environment

from .helpers import SandboxFixture


class ScannerTests(SandboxFixture):
    def test_valid_junction_detected_and_linked(self) -> None:
        self.public_skill("alpha", description="公共 alpha")
        link = self.bind_link("workbuddy", "alpha")
        eng = self.engine()
        scan = eng.scan
        entry = scan.entries[f"agent:workbuddy:alpha"]
        self.assertEqual(entry.kind, "link")
        self.assertEqual(entry.link_type, "junction")
        self.assertEqual(paths.canon(entry.target), paths.canon(os.path.join(self.public, "alpha")))
        self.assertEqual(entry.health, [])
        pkg = scan.packages[entry.package_id]
        self.assertEqual(pkg.origin, Origin.PUBLIC.value)
        self.assertEqual(pkg.name, "alpha")
        modes = {a["agent_id"]: a["modes"] for a in pkg.visible_agents}
        self.assertIn("link", modes["workbuddy"])
        self.assertIn("native", modes["codex"])
        self.assertIn("native", modes["dsh"])
        self.assertTrue(paths.is_junction(link))

    def test_broken_link_detected(self) -> None:
        self.public_skill("ok-skill")
        self.broken_link("workbuddy", "gone-skill")
        eng = self.engine()
        entry = eng.scan.entries["agent:workbuddy:gone-skill"]
        self.assertEqual(entry.kind, "link")
        self.assertIn("broken_link", entry.health)
        self.assertIsNone(entry.package_id)
        self.assertEqual(eng.scan.stats["broken_links"], 1)
        row = self.row("agent:workbuddy", "gone-skill")
        self.assertEqual(row.health_label, "断链")
        self.assertEqual(row.severity, "error")
        # 断链不能算作公共库技能包
        self.assertEqual(len(eng.scan.packages_by_name("gone-skill")), 0)

    def test_native_discovery_is_logical_not_junction(self) -> None:
        self.public_skill("alpha")
        self.public_skill("beta")
        self.agent_skill("codex", "own-tool")
        eng = self.engine()
        codex_rows = eng.rows("agent:codex")
        kinds = {r.name: r.kind for r in codex_rows}
        self.assertEqual(kinds["own-tool"], "entity")
        self.assertEqual(kinds["alpha"], "native")
        self.assertEqual(kinds["beta"], "native")
        # 原生发现只是逻辑行，不在 Codex 目录中创建任何链接
        codex_dir = self.agent_dir("codex")
        self.assertEqual(sorted(os.listdir(codex_dir)), ["own-tool"])
        native = eng.scan.entries["agent:codex:native:alpha"]
        self.assertIsNone(paths.link_kind(native.path))
        # DSH 自有目录不存在，但原生发现公共库
        self.assertFalse(os.path.exists(self.cfg.agent("dsh").skill_dir))
        dsh_rows = eng.rows("agent:dsh")
        self.assertEqual({r.name for r in dsh_rows}, {"alpha", "beta"})
        self.assertTrue(all(r.kind == "native" for r in dsh_rows))
        dsh = eng.scan.agent("dsh")
        self.assertEqual(dsh.status, "absent")
        self.assertEqual(dsh.entry_count, 2)

    def test_same_name_different_content_not_merged(self) -> None:
        self.public_skill("media-kit", description="公共库版本", files={"a.txt": "public"})
        ant = self.agent_dir("antigravity")
        self.make_skill(os.path.join(ant, "media-kit"), name="media-kit", description="Antigravity 版本", files={"a.txt": "antigravity"})
        eng = self.engine()
        pkgs = eng.scan.packages_by_name("media-kit")
        self.assertEqual(len(pkgs), 2)
        self.assertNotEqual(pkgs[0].id, pkgs[1].id)
        self.assertNotEqual(paths.canon(pkgs[0].canonical_path), paths.canon(pkgs[1].canonical_path))
        for p in pkgs:
            self.assertIn("same_name_other", p.health)
            self.assertNotIn("duplicate_name", p.health)
        # 同名独立不算错误
        rows = [r for r in eng.rows("overview") if r.name == "media-kit"]
        self.assertEqual(len(rows), 2)
        for r in rows:
            self.assertEqual(r.severity, "info")
            self.assertEqual(r.health_label, "同名独立")

    def test_duplicate_name_conflict_for_native_and_own(self) -> None:
        self.public_skill("clash", description="公共版本", files={"v.txt": "public"})
        self.agent_skill("codex", "clash", description="Codex 自有版本", files={"v.txt": "codex"})
        eng = self.engine()
        pkgs = eng.scan.packages_by_name("clash")
        self.assertEqual(len(pkgs), 2)
        for p in pkgs:
            self.assertIn("duplicate_name", p.health)
        own_entry = eng.scan.entries["agent:codex:clash"]
        native_entry = eng.scan.entries["agent:codex:native:clash"]
        self.assertIn("duplicate_name", own_entry.health)
        self.assertIn("duplicate_name", native_entry.health)
        # 其他没有同时看到两个同名包的 Agent 不受影响
        wb_pkg = [p for p in pkgs if p.origin == "public"][0]
        modes = {a["agent_id"]: a["modes"] for a in wb_pkg.visible_agents}
        self.assertIn("native", modes["codex"])
        self.assertNotIn("own", modes.get("codex", []))

    def test_target_conflict_link_to_foreign_same_name(self) -> None:
        self.public_skill("gamma", description="公共 gamma", files={"v.txt": "public"})
        foreign = self.agent_skill("antigravity", "gamma", description="Antigravity 自有 gamma", files={"v.txt": "ant"})
        self.junction(os.path.join(self.agent_dir("workbuddy"), "gamma"), foreign)
        eng = self.engine()
        entry = eng.scan.entries["agent:workbuddy:gamma"]
        self.assertIn("target_conflict", entry.health)
        self.assertIn("target_conflict", eng.scan.packages[entry.package_id].health)
        row = self.row("agent:workbuddy", "gamma")
        self.assertIn("目标冲突", row.health_label)
        self.assertEqual(row.severity, "error")

    def test_alias_mismatch_flagged(self) -> None:
        self.public_skill("alpha")
        self.junction(os.path.join(self.agent_dir("workbuddy"), "alias-name"), os.path.join(self.public, "alpha"))
        eng = self.engine()
        entry = eng.scan.entries["agent:workbuddy:alias-name"]
        self.assertIn("target_conflict", entry.health)
        self.assertEqual(eng.scan.packages[entry.package_id].name, "alpha")

    def test_project_boundary_and_no_link_traversal(self) -> None:
        # 项目内正常技能（.agents 实体 + .workbuddy 链接）
        entity, link = self.project_skill("proj-alpha", "proj-skill")
        # 项目内链接指向项目外 → 越界
        outside = self.make_skill(os.path.join(self.home, "outside", "foreign-skill"), name="foreign-skill")
        foreign_link = os.path.join(self.cfg.project("proj-alpha").root, ".agents", "skills", "foreign-skill")
        self.junction(foreign_link, outside)
        # 项目技能目录内嵌套 Junction 指向外部目录（扫描不得跟随）
        nested_outside = self.make_skill(os.path.join(self.home, "outside", "nested-target"), name="nested-target")
        nested_link = os.path.join(entity, "nested-link")
        self.junction(nested_link, nested_outside)
        eng = self.engine()
        scan = eng.scan
        e = scan.entries["project:proj-alpha:.agents/skills:foreign-skill"]
        self.assertIn("out_of_boundary", e.health)
        # 外部目录不应被登记为项目技能包
        self.assertEqual(scan.packages_by_name("foreign-skill")[0].origin, Origin.EXTERNAL.value)
        self.assertEqual(len(scan.packages_by_name("nested-target")), 0)
        # 正常项目技能：实体 + 链接指向同一包
        ent = scan.entries["project:proj-alpha:.agents/skills:proj-skill"]
        wb = scan.entries["project:proj-alpha:.workbuddy/skills:proj-skill"]
        self.assertEqual(ent.kind, "entity")
        self.assertEqual(wb.kind, "link")
        self.assertEqual(ent.package_id, wb.package_id)
        self.assertEqual(scan.packages[ent.package_id].origin, Origin.PROJECT.value)
        self.assertEqual(ent.health, [])
        self.assertEqual(wb.health, [])
        # 哈希不跟随嵌套链接
        fp = hashing.fingerprint_package(entity)
        self.assertIn("nested-link", fp.skipped_links)
        paths.remove_link(nested_link)
        paths.remove_link(foreign_link)

    def test_protected_system_dir(self) -> None:
        self.agent_skill("codex", "own-tool")
        sysdir = os.path.join(self.agent_dir("codex"), ".system", "sys-skill")
        self.make_skill(sysdir, name="sys-skill", description="系统技能")
        eng = self.engine()
        entry = eng.scan.entries["agent:codex:.system/sys-skill"]
        self.assertEqual(entry.kind, "protected")
        self.assertIn("protected", entry.health)
        pkg = eng.scan.packages[entry.package_id]
        self.assertEqual(pkg.origin, Origin.SYSTEM.value)
        self.assertTrue(pkg.protected)
        self.assertIn("protected", pkg.health)
        protected_rows = eng.rows("protected")
        self.assertEqual([r.name for r in protected_rows], [".system/sys-skill"])
        self.assertEqual(protected_rows[0].severity, "info")

    def test_unknown_and_missing_entries(self) -> None:
        # 公共库里缺 SKILL.md → 缺失
        os.makedirs(os.path.join(self.public, "no-skill-md"))
        # Agent 目录里的普通目录 → 未知
        os.makedirs(os.path.join(self.agent_dir("workbuddy"), "random-dir"))
        # 豆包空目录 → 待核实；claude_code 不存在 → absent
        os.makedirs(self.agent_dir("doubao"), exist_ok=True)
        eng = self.engine()
        scan = eng.scan
        missing = scan.entries["public:no-skill-md"]
        self.assertIn("missing", missing.health)
        self.assertIsNone(missing.package_id)
        unknown = scan.entries["agent:workbuddy:random-dir"]
        self.assertEqual(unknown.kind, "unknown")
        self.assertIn("unknown", unknown.health)
        self.assertEqual(scan.agent("doubao").status, "needs_verification")
        self.assertEqual(scan.agent("claude_code").status, "absent")
        self.assertFalse(os.path.exists(self.cfg.agent("claude_code").skill_dir))
        self.assertEqual(scan.stats["unknown_entries"], 1)

    def test_link_target_missing_skill_md_is_missing(self) -> None:
        target = os.path.join(self.public, "empty-target")
        os.makedirs(target)
        self.junction(os.path.join(self.agent_dir("workbuddy"), "empty-target"), target)
        eng = self.engine()
        entry = eng.scan.entries["agent:workbuddy:empty-target"]
        self.assertEqual(entry.kind, "link")
        self.assertIn("missing", entry.health)
        self.assertIsNone(entry.package_id)

    def test_guide_and_references(self) -> None:
        self.write_guide()
        self.public_skill("alpha", body="相关技能：beta")
        self.public_skill("beta", description="摘要技能")
        eng = self.engine()
        scan = eng.scan
        self.assertIn("alpha", scan.guide)
        pkg = scan.packages_by_name("alpha")[0]
        refs = scan.references.get(pkg.id, [])
        self.assertEqual([r.skill for r in refs], ["beta"])
        d = eng.detail(self.row("public", "alpha"))
        self.assertIsNotNone(d["usages"])
        self.assertEqual(d["usages"]["section"], "演示技能")
        self.assertEqual(d["references"][0]["skill"], "beta")
        self.assertIn("name: alpha", d["preview"])


class RealEnvironmentReadOnlyScanTest(unittest.TestCase):
    def test_real_scan_is_read_only_and_completes(self) -> None:
        cfg = load_config()
        if not os.path.isdir(cfg.public_library.path):
            self.skipTest("真实公共库不存在，跳过")
        eng = Engine(cfg)
        scan = eng.scan
        self.assertEqual(scan.environment, "real")
        self.assertGreater(scan.stats["public_packages"], 0)
        self.assertGreater(scan.stats["entries_total"], 0)
        self.assertGreater(len(eng.rows("overview")), 0)
        # 真实环境计划不可执行
        rows = eng.rows("public")
        self.assertTrue(rows)
        plan = eng.plan(__import__("skilldock.domain.models", fromlist=["OperationRequest"]).OperationRequest(op="bind", package_id=rows[0].package_id, agent_id="workbuddy"))
        self.assertFalse(plan.executable)
        self.assertTrue(any(c.code == "real_read_only" for c in plan.conflicts))


if __name__ == "__main__":
    unittest.main()
