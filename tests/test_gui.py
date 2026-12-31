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

    def test_inspector_and_responsive_list(self):
        from types import SimpleNamespace
        app = self.app
        self.assertEqual(app.theme_mode, "dark")
        for width in (660, 900, 1200):
            app._resize_table(SimpleNamespace(width=width))
            cols = app.table["displaycolumns"]
            self.assertTrue({"name", "purpose", "visible", "health"}.issubset(cols))
            self.assertEqual("category" in cols, width >= 770)
            self.assertEqual("source" in cols, width >= 1120)
        app.tabs[1].invoke()
        self.assertEqual(app.prev_wrap.winfo_manager(), "pack")
        self.assertFalse(app.info_wrap.winfo_manager())
        app.tabs[0].invoke()
        self.assertEqual(app.info_wrap.winfo_manager(), "pack")
        self.assertFalse(app.prev_wrap.winfo_manager())
        app.set_search("alpha")
        self.assertTrue(app.table.get_children())
        app.table.selection_set("r0")
        app._on_table_select()
        self.assertFalse(app.menu_btn.instate(["disabled"]))
        app.set_search("nothing-such-here")
        self.assertTrue(app.menu_btn.instate(["disabled"]))

    def test_usage_without_external_guide_entry(self) -> None:
        self.public_skill("style-sampling", description="Sample a style")
        self.public_skill("custom-demo", description="自定义用途")
        app = self.app
        import time
        app._on_refresh()
        job = app._refresh_job
        app._on_refresh()
        self.assertIs(app._refresh_job, job)
        deadline = time.monotonic() + 10
        while app._refresh_job and time.monotonic() < deadline:
            self.tk_root.update()
            time.sleep(0.01)
        self.assertIsNone(app._refresh_job)
        rows = {r.name: r for r in app.engine.rows("public")}
        app._show_detail(rows["style-sampling"])
        info = app.info_text.get("1.0", "end")
        self.assertIn("沿用参考片", info)
        self.assertIn("用本期数据写新分镜", info)
        app._show_detail(rows["custom-demo"])
        info = app.info_text.get("1.0", "end")
        self.assertIn("自定义用途", info)
        self.assertIn("通用提问示例", info)
        self.assertNotIn("新分镜", info)

    def test_same_name_reference_does_not_replace_original(self):
        self.public_skill("humanizer", description="Calculate staffing costs")
        self.agent_skill("codex", "humanizer", description="Other copy")
        self.app.engine.refresh()
        row = next(r for r in self.app.engine.rows("public") if r.name == "humanizer")
        self.assertTrue(row.purpose.startswith("Calculate staffing costs"))
        self.app._show_detail(row)
        info = self.app.info_text.get("1.0", "end")
        self.assertIn("存在同名独立副本", info)
        self.assertIn("内置参考", info)
        self.assertIn("Calculate staffing costs", info)

    def test_codex_builtin_label_and_read_only_selection(self):
        self.make_skill(os.path.join(self.agent_dir("codex"), ".system", "match-settings-to-the-task"),
                        description="Adjust your settings")
        self.public_skill("match-settings-to-the-task", description="Local skill")
        app = self.app
        app.engine.refresh()
        app._refresh_all("protected")
        self.assertIn("Codex 系统内置", app.nav.item("protected", "text"))
        for scope in ("protected", "agent:codex", "overview"):
            row = next(r for r in app.engine.rows(scope) if r.kind == "protected")
            self.assertEqual(row.source, "Codex 系统内置")
            self.assertEqual(row.purpose, "按任务需求调整 Codex 设置")
            app._show_detail(row)
            self.assertTrue(app.btn_delete_owned.instate(["disabled"]))
            self.assertTrue(app.menu_btn.instate(["disabled"]))
            info = app.info_text.get("1.0", "end")
            self.assertIn("由 Codex 管理", info)
            self.assertLess(info.index("使用示例"), info.index("Adjust your settings"))
        public = next(r for r in app.engine.rows("public") if r.name == "match-settings-to-the-task")
        self.assertNotEqual(public.source, "Codex 系统内置")
        app._show_detail(public)
        self.assertFalse(app.btn_delete_owned.instate(["disabled"]))
        app.select_scope("overview")
        app.set_search("match-settings-to-the-task")
        self.assertEqual(len(app._filtered_rows), 2)
        app.hide_builtin_btn.invoke()
        self.assertEqual([r.kind for r in app._filtered_rows], ["entity"])
        app.apply_theme_mode("dark", persist=False)
        self.assertTrue(app.hide_builtin.get())
        app.select_scope("agent:codex")
        self.assertFalse(any(r.kind == "protected" for r in app._filtered_rows))
        app.select_scope("protected")
        self.assertIn("内置技能已隐藏", app.empty_label.cget("text"))
        app.hide_builtin_btn.invoke()
        self.assertEqual([r.kind for r in app._filtered_rows], ["protected"])

    def test_category_filter_counts_search_and_theme(self):
        from skilldock.categories import DATA, UI, VIS, CATEGORIES, OTHER, classify
        self.assertEqual(classify("dingtalk-calendar", description="视频会议"), ("协同办公",))
        self.assertEqual(classify("custom", description="图表可视化与 UI 设计"), (VIS, UI))
        self.assertEqual(classify("generic"), (OTHER,))
        self.public_skill("guanvis")
        self.public_skill("frontend-design")
        app = self.app
        app.engine.refresh()
        app._refresh_all("public")
        app.category_combo.current(CATEGORIES.index(VIS) + 1)
        app._select_category()
        self.assertEqual([r.name for r in app._filtered_rows], ["guanvis"])
        self.assertIn("（1）", app.category_combo.get())
        self.public_skill("dingtalk-aitable")
        app.engine.refresh()
        app._refresh_all("public")
        app.category_combo.current(CATEGORIES.index(DATA) + 1)
        app._select_category()
        self.assertEqual(app._filtered_rows, [])
        self.assertIn("（0）", app.category_combo.get())
        app.secondary_btn.invoke()
        self.assertEqual([r.name for r in app._filtered_rows], ["dingtalk-aitable"])
        self.assertIn("（1）", app.category_combo.get())
        self.assertEqual(app.table.set("r0", "category"), "协同办公")
        app._show_detail(app._filtered_rows[0])
        info = app.info_text.get("1.0", "end")
        self.assertIn("主分类  协同办公", info)
        self.assertIn("辅助标签  数据分析", info)
        app.set_search("frontend")
        self.assertFalse(app._filtered_rows)
        app.category_combo.current(CATEGORIES.index(UI) + 1)
        app._select_category()
        app.hide_builtin_btn.invoke()
        app.apply_theme_mode("dark", persist=False)
        self.assertEqual(app.category, UI)
        self.assertEqual([r.name for r in app._filtered_rows], ["frontend-design"])
        app._show_detail(app._filtered_rows[0])
        self.assertIn("主分类  UI 设计", app.info_text.get("1.0", "end"))
        self.assertTrue(app.include_secondary.get())

    def test_tag_dialog_and_multi_selection(self):
        from unittest.mock import patch
        app = self.app
        app.select_scope("public")
        self.tk_root.update()
        items = app.table.get_children()
        app.table.selection_set(items[0])
        app._on_table_select()
        dlg = app._edit_tags()
        dlg.value.set("常用，观远 BI")
        dlg.save()
        self.tk_root.update()
        self.assertIn("观远 BI", app.engine.tag_choices)
        self.assertIn("手动标签", app.info_text.get("1.0", "end"))
        app.table.selection_set(app.table.get_children())
        app._on_table_select()
        self.assertTrue(app.btn_delete_public.instate(["disabled"]))
        self.assertEqual(app.tag_btn.cget("text"), "批量编辑标签")
        dlg = app._edit_tags()
        dlg.toggle("待研究")
        dlg.save()
        self.tk_root.update()
        self.assertTrue(all("待研究" in row.categories for row in app._filtered_rows))
        self.assertEqual(len(app.table.selection()), 2)
        dlg = app._edit_tags()
        dlg.action.set("remove")
        dlg.value.set("待研究")
        dlg.save()
        self.tk_root.update()
        self.assertNotIn("待研究", app.engine.tag_choices)
        dlg = app._edit_tags()
        with patch("tkinter.messagebox.askyesno", return_value=True):
            dlg.reset()
        self.assertNotIn("观远 BI", app.engine.tag_choices)
        self.assertTrue(all(not app.engine.manual_tags(row.package_id) for row in app._filtered_rows))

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
        self.assertLess(info.index("技能用途"), info.index("使用示例"))
        self.assertLess(info.index("使用示例"), info.index("基本信息"))
        self.assertEqual(info.count("用 alpha 整理这份清单。"), 1)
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
            if "app" in locals() and app._sash_after_id:
                root.after_cancel(app._sash_after_id)
            root.destroy()


if __name__ == "__main__":
    unittest.main()
