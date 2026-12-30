"""GUI 冒烟测试（需要可用的桌面会话；无显示时跳过）。"""
from __future__ import annotations

import os
import unittest

from skilldock.config import load_config
from skilldock.engine import Engine

from .helpers import SandboxFixture


class GuiSmokeTests(SandboxFixture):
    def setUp(self) -> None:
        super().setUp()
        try:
            import tkinter as tk
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"tkinter 不可用：{exc}")
        try:
            self.tk_root = tk.Tk()
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"无可用桌面显示：{exc}")
        self.tk_root.withdraw()
        self.addCleanup(self._destroy_root)
        from skilldock.ui.app import SkillDockApp, enable_dpi_awareness

        enable_dpi_awareness()
        self.write_guide()
        self.public_skill("alpha", description="公共 alpha 描述", body="相关技能：beta")
        self.public_skill("beta", description="公共 beta 描述")
        self.agent_skill("codex", "own-tool", description="Codex 自有")
        self.bind_link("workbuddy", "alpha")
        self.broken_link("workbuddy", "broken-one")
        self.app = SkillDockApp(self.tk_root, Engine(self.cfg))
        self.tk_root.update()

    def _destroy_root(self) -> None:
        try:
            app = getattr(self, "app", None)
            if app is not None and getattr(app, "_sash_after_id", None):
                self.tk_root.after_cancel(app._sash_after_id)
        except Exception:
            pass
        try:
            self.tk_root.destroy()
        except Exception:
            pass

    def test_tree_table_search_and_detail(self) -> None:
        app = self.app
        # 左侧树有总览 / 公共库 / Agent / 项目节点
        items = set(app.nav.get_children())
        self.assertIn("overview", items)
        self.assertIn("public", items)
        self.assertIn("sec:agents", items)
        self.assertIn("agent:codex", app.nav.get_children("sec:agents"))
        # 总览表格行数 == 引擎行数
        self.assertEqual(len(app.table.get_children()), len(app.engine.rows("overview")))
        # 切换范围并搜索
        app.select_scope("agent:workbuddy")
        self.tk_root.update()
        self.assertEqual(len(app.table.get_children()), len(app.engine.rows("agent:workbuddy")))
        app.set_search("alpha")
        self.tk_root.update()
        self.assertEqual(len(app.table.get_children()), 1)
        # 选中行 → 详情包含 SKILL.md 预览
        iid = app.table.get_children()[0]
        app.table.selection_set(iid)
        app.table.focus(iid)
        app._on_table_select()
        self.tk_root.update()
        self.assertIsNotNone(app._selected_row)
        preview = app.preview_text.get("1.0", "end")
        self.assertIn("name: alpha", preview)
        info = app.info_text.get("1.0", "end")
        self.assertIn("可见 Agent", info)
        # 清空搜索恢复
        app.set_search("")
        self.tk_root.update()
        self.assertEqual(len(app.table.get_children()), len(app.engine.rows("agent:workbuddy")))
        # 状态筛选异常 → 仅断链行
        app.set_status_filter("issues")
        self.tk_root.update()
        self.assertEqual([r.name for r in app._filtered_rows], ["broken-one"])
        app.set_status_filter("all")
        self.tk_root.update()

    def test_overview_package_row_actions_resolve_entity_entry(self) -> None:
        app = self.app
        app.select_scope("overview")
        self.tk_root.update()
        row = next(r for r in app._all_rows if r.name == "own-tool" and r.source == "Codex 自有")
        eid = app._entity_entry_id(row)
        self.assertIsNotNone(eid)
        from skilldock.domain.models import OperationRequest

        plan = app.engine.plan(OperationRequest(op="promote", entry_id=eid))
        self.assertTrue(plan.executable)
        menu = app._build_row_menu(row)
        self.assertGreaterEqual(menu.index("end") or 0, 4)
        menu.destroy()
        pub_row = next(r for r in app._all_rows if r.name == "alpha" and r.source == "公共库")
        menu2 = app._build_row_menu(pub_row)
        self.assertGreaterEqual(menu2.index("end") or 0, 2)
        menu2.destroy()

    def test_plan_dialog_execute_state_matches_mode(self) -> None:
        app = self.app
        alpha_row = self.row("public", "alpha")
        plan = app.engine.plan(__import__("skilldock.domain.models", fromlist=["OperationRequest"]).OperationRequest(op="bind", package_id=alpha_row.package_id, agent_id="workbuddy"))
        # 已绑定 → 非可执行（info），弹窗执行按钮禁用
        dlg = app.open_plan_dialog(plan)
        self.tk_root.update()
        self.assertTrue(dlg.exec_btn.instate(["disabled"]))
        dlg.close()
        # 绑定 beta（未绑定的公共原件）→ 沙箱可执行，按钮可用
        beta_row = self.row("public", "beta")
        plan2 = app.engine.plan(__import__("skilldock.domain.models", fromlist=["OperationRequest"]).OperationRequest(op="bind", package_id=beta_row.package_id, agent_id="workbuddy"))
        self.assertTrue(plan2.executable)
        dlg2 = app.open_plan_dialog(plan2)
        self.tk_root.update()
        self.assertFalse(dlg2.exec_btn.instate(["disabled"]))
        dlg2.close()
        self.tk_root.update()


class RealGuiReadOnlyTest(unittest.TestCase):
    def test_real_app_builds(self) -> None:
        try:
            import tkinter as tk
        except Exception:
            self.skipTest("tkinter 不可用")
        cfg = load_config()
        if not os.path.isdir(cfg.public_library.path):
            self.skipTest("真实公共库不存在")
        try:
            root = tk.Tk()
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"无可用桌面显示：{exc}")
        root.withdraw()
        try:
            from skilldock.ui.app import SkillDockApp

            app = SkillDockApp(root, Engine(cfg))
            root.update()
            self.assertGreater(len(app.table.get_children()), 0)
            app.select_scope("agent:workbuddy")
            root.update()
            self.assertGreater(len(app.table.get_children()), 0)
            # 真实环境计划对话框中执行按钮必须禁用
            row = next(r for r in app.engine.rows("agent:codex") if r.kind == "entity")
            plan = app.engine.plan(__import__("skilldock.domain.models", fromlist=["OperationRequest"]).OperationRequest(op="promote", entry_id=row.entry_id))
            self.assertFalse(plan.executable)
            dlg = app.open_plan_dialog(plan)
            root.update()
            self.assertTrue(dlg.exec_btn.instate(["disabled"]))
            dlg.close()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
