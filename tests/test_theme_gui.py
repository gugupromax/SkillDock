"""深色/浅色主题的真实 Tk GUI 测试（屏幕可用时运行）。

覆盖：
- 浅色与深色真实套用到根窗口、树、表格、详情、搜索框、状态栏、按钮、ttk Style；
- 顶栏按钮真实切换主题，切换后范围/搜索/筛选/选中行保持，偏好文件写入临时沙箱；
- 预演 / 归档 / Agent 选择 / 共享迁移选择 / ThemedMenu 在深色下的颜色全部来自深色调色板；
- 新窗口按已保存偏好以深色启动。

全部使用临时沙箱 Engine 与临时偏好路径，不触碰真实技能目录或真实 data 目录。
"""
from __future__ import annotations

import os
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest

from skilldock.config import load_config
from skilldock.domain.models import OperationRequest
from skilldock.engine import Engine
from skilldock.ui import preferences as prefs
from skilldock.ui.app import SkillDockApp
from skilldock.ui.dialogs import AgentPickerDialog, ArchiveDialog, DirectionDialog, PlanDialog
from skilldock.ui.theme import DARK_PALETTE, LIGHT_PALETTE, set_theme
from skilldock.ui.widgets import ThemedMenu

from .helpers import SandboxFixture


def _norm_color(value) -> str:
    return str(value).upper() if isinstance(value, str) and value.startswith("#") else str(value)


def _widget_bg_colors(win: tk.Misc) -> list[tuple[str, str]]:
    """收集 tk 原生控件（Tk/Frame/Label/Text/Entry/Button/Listbox）的 bg 颜色。"""
    colors: list[tuple[str, str]] = []
    stack: list[tk.Misc] = [win]
    while stack:
        w = stack.pop()
        try:
            stack.extend(w.winfo_children())
        except tk.TclError:
            pass
        if isinstance(w, (tk.Tk, tk.Toplevel, tk.Frame, tk.Label, tk.Text, tk.Entry, tk.Button, tk.Listbox, tk.Canvas)):
            try:
                bg = w.cget("bg")
            except tk.TclError:
                continue
            if isinstance(bg, str) and bg.startswith("#"):
                colors.append((str(w), _norm_color(bg)))
    return colors


class ThemeGuiTests(SandboxFixture):
    def setUp(self) -> None:
        super().setUp()
        from skilldock.ui.app import enable_dpi_awareness

        enable_dpi_awareness()
        self.public_skill("alpha", description="公共 alpha")
        self.public_skill("beta", description="公共 beta")
        self.agent_dir("workbuddy")
        self.bind_link("workbuddy", "alpha")
        self.tk_root = tk.Tk()
        self.tk_root.withdraw()
        self.addCleanup(self._destroy_root)
        self.pref_path = os.path.join(self.root, "prefs", "ui_preferences.json")
        set_theme("light")
        self.app = SkillDockApp(self.tk_root, Engine(self.cfg), theme="light", preferences_path=self.pref_path)
        self.tk_root.update()

    def _destroy_root(self) -> None:
        try:
            if getattr(self, "app", None) is not None and self.app._sash_after_id:
                self.tk_root.after_cancel(self.app._sash_after_id)
        except Exception:
            pass
        try:
            self.tk_root.destroy()
        except Exception:
            pass

    def _assert_colors_within(self, win: tk.Misc, palette: dict[str, str], label: str) -> None:
        allowed = {_norm_color(v) for k, v in palette.items() if isinstance(v, str) and v.startswith("#")}
        bad = [(w, c) for w, c in _widget_bg_colors(win) if c not in allowed]
        self.assertEqual(bad, [], f"{label} 存在非主题色：{bad[:8]}")

    def _assert_ttk_dark(self) -> None:
        style = ttk.Style(self.tk_root)
        checks = {
            "Treeview.background": ("Treeview", "background", DARK_PALETTE["panel"]),
            "Treeview.foreground": ("Treeview", "foreground", DARK_PALETTE["text"]),
            "Treeview.fieldbackground": ("Treeview", "fieldbackground", DARK_PALETTE["panel"]),
            "Treeview.Heading.background": ("Treeview.Heading", "background", DARK_PALETTE["table_head_bg"]),
            "Treeview.Heading.foreground": ("Treeview.Heading", "foreground", DARK_PALETTE["table_head_fg"]),
            "TButton.background": ("TButton", "background", DARK_PALETTE["btn_bg"]),
            "TButton.foreground": ("TButton", "foreground", DARK_PALETTE["btn_fg"]),
            "Accent.TButton.background": ("Accent.TButton", "background", DARK_PALETTE["accent_fill"]),
            "Accent.TButton.foreground": ("Accent.TButton", "foreground", DARK_PALETTE["on_accent"]),
            "TCombobox.fieldbackground": ("TCombobox", "fieldbackground", DARK_PALETTE["input_bg"]),
            "TEntry.fieldbackground": ("TEntry", "fieldbackground", DARK_PALETTE["input_bg"]),
            "Vertical.TScrollbar.troughcolor": ("Vertical.TScrollbar", "troughcolor", DARK_PALETTE["scroll_trough"]),
        }
        for label, (widget, option, expected) in checks.items():
            self.assertEqual(_norm_color(style.lookup(widget, option)), _norm_color(expected), f"{label} 不符合深色主题")

    def test_confirmation_and_archive_labels(self):
        from unittest.mock import patch
        engine = self.app.engine
        beta = next(r for r in engine.rows("public") if r.name == "beta")
        plan = engine.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="workbuddy"))
        self.assertTrue(plan.executable, plan.conflicts)
        with patch.object(engine, "managing", True):
            dlg = PlanDialog(self.tk_root, self.app, plan)
            self.assertTrue(dlg.title().startswith("确认操作"))
            self.assertEqual(dlg.exec_btn.cget("text"), "确认执行")
            with patch("skilldock.ui.dialogs.messagebox.askyesno", return_value=False), patch.object(engine, "execute") as execute:
                dlg.exec_btn.invoke()
                execute.assert_not_called()
            dlg.close()
        self.assertEqual(engine.execute(plan).status, "committed")
        archive = ArchiveDialog(self.tk_root, self.app)
        self.assertEqual(archive.tree.set(archive.tree.get_children()[0], "op"), "绑定技能")
        archive.close()

    def test_picker_footer_visible(self):
        self.tk_root.deiconify()
        self.tk_root.update()
        picker = AgentPickerDialog(self.tk_root, self.app.engine.scan, "绑定到 Agent",
                                   "把公共原件 verification-loop 绑定到哪个 Agent？（将创建 Junction，不复制文件）")
        self.assertEqual(picker.preview_btn.cget("text"), "下一步")
        self.assertEqual(picker.hint.cget("text"), "下一步确认绑定信息")
        for size in ("520x420", "740x540"):
            picker.geometry(size)
            picker.update()
            for item in (picker.preview_btn, picker.cancel_btn, picker.hint):
                self.assertTrue(item.winfo_ismapped())
                self.assertGreaterEqual(item.winfo_height(), item.winfo_reqheight())
                self.assertGreaterEqual(item.winfo_width(), item.winfo_reqwidth())
                self.assertLessEqual(item.winfo_rooty()+item.winfo_height(), picker.winfo_rooty()+picker.winfo_height())
                self.assertGreaterEqual(item.winfo_rooty(), picker.tree.winfo_rooty()+picker.tree.winfo_height())
            last = picker.tree.get_children()[-1]
            picker.tree.see(last)
            picker.update()
            self.assertTrue(picker.tree.bbox(last))
        picker.tree.selection_set(last)
        picker.preview_btn.invoke()
        self.assertEqual(picker.result, picker.agents[-1].id)

    def test_light_theme_applied_to_widgets_and_ttk(self) -> None:
        p = LIGHT_PALETTE
        self.assertEqual(self.app.theme_mode, "light")
        self.assertEqual(_norm_color(self.app.container.cget("bg")), _norm_color(p["bg"]))
        self.assertEqual(_norm_color(self.app.search_entry.cget("bg")), _norm_color(p["input_bg"]))
        self.assertEqual(_norm_color(self.app.info_text.cget("bg")), _norm_color(p["panel"]))
        self.assertEqual(_norm_color(self.app.preview_text.cget("bg")), _norm_color(p["preview_bg"]))
        self.assertEqual(_norm_color(self.app.status_left.master.cget("bg")), _norm_color(p["panel_alt"]))
        self.assertEqual(_norm_color(self.app.theme_btn.cget("bg")), _norm_color(p["header_btn_bg"]))
        self.assertEqual(_norm_color(self.app.nav.tag_configure("warn", "foreground")), _norm_color(p["warn"]))
        self.assertEqual(_norm_color(self.app.table.tag_configure("sev_warn", "foreground")), _norm_color(p["warn"]))
        self.assertEqual(_norm_color(self.app.table.tag_configure("odd", "background")), _norm_color(p["row_odd"]))
        style = ttk.Style(self.tk_root)
        self.assertEqual(_norm_color(style.lookup("Treeview", "background")), _norm_color(p["panel"]))
        self.assertEqual(_norm_color(style.lookup("Treeview.Heading", "background")), _norm_color(p["table_head_bg"]))
        self._assert_colors_within(self.app.container, p, "浅色主界面")

    def test_toggle_button_switches_theme_preserves_state_and_persists(self) -> None:
        self.app.select_scope("public")
        self.app.set_search("alpha")
        self.tk_root.update()
        self.assertEqual(len(self.app.table.get_children()), 1)
        iid = self.app.table.get_children()[0]
        self.app.table.selection_set(iid)
        self.app.table.focus(iid)
        self.app._on_table_select()
        selected_key = self.app._selected_row.key if self.app._selected_row else None
        self.assertIsNotNone(selected_key)

        self.app.theme_btn.invoke()  # 真实按钮回调 → after_idle → 重建
        self.tk_root.update()
        self.tk_root.update_idletasks()
        self.tk_root.update()
        self.assertEqual(self.app.theme_mode, "dark")
        self.assertEqual(self.app.current_scope, "public")
        self.assertEqual(self.app.search_query, "alpha")
        self.assertEqual(self.app.search_entry.value(), "alpha")
        self.assertIsNotNone(self.app._selected_row)
        self.assertEqual(self.app._selected_row.key, selected_key)
        self.assertEqual(self.app.theme_btn.cget("text"), "切换到浅色")
        self.assertEqual(prefs.load_theme_preference(self.pref_path), "dark")

        p = DARK_PALETTE
        self.assertEqual(_norm_color(self.app.container.cget("bg")), _norm_color(p["bg"]))
        self.assertEqual(_norm_color(self.app.search_entry.cget("bg")), _norm_color(p["input_bg"]))
        self.assertEqual(_norm_color(self.app.info_text.cget("bg")), _norm_color(p["panel"]))
        self.assertEqual(_norm_color(self.app.preview_text.cget("bg")), _norm_color(p["preview_bg"]))
        self.assertEqual(_norm_color(self.app.status_left.master.cget("bg")), _norm_color(p["panel_alt"]))
        self.assertEqual(_norm_color(self.app.theme_btn.cget("bg")), _norm_color(p["header_btn_bg"]))
        self.assertEqual(_norm_color(self.app.nav.tag_configure("warn", "foreground")), _norm_color(p["warn"]))
        self.assertEqual(_norm_color(self.app.table.tag_configure("sev_warn", "foreground")), _norm_color(p["warn"]))
        self.assertEqual(_norm_color(self.app.table.tag_configure("odd", "background")), _norm_color(p["row_odd"]))
        self._assert_ttk_dark()
        self._assert_colors_within(self.app.container, p, "深色主界面")

        # 再切回浅色，偏好也应更新
        self.app.theme_btn.invoke()
        self.tk_root.update()
        self.tk_root.update_idletasks()
        self.tk_root.update()
        self.assertEqual(self.app.theme_mode, "light")
        self.assertEqual(prefs.load_theme_preference(self.pref_path), "light")

    def test_dark_theme_applies_to_all_dialogs_and_menu(self) -> None:
        self.app.apply_theme_mode("dark", persist=True)
        self.tk_root.update()
        p = DARK_PALETTE

        # 预演对话框
        beta = next(r for r in self.app.engine.rows("public") if r.name == "beta")
        plan = self.app.engine.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="workbuddy"))
        dlg = PlanDialog(self.tk_root, self.app, plan)
        self.tk_root.update()
        self.assertEqual(_norm_color(dlg.cget("bg")), _norm_color(p["bg"]))
        self._assert_colors_within(dlg, p, "深色预演对话框")
        dlg.close()
        self.tk_root.update()

        # 归档对话框
        arch = ArchiveDialog(self.tk_root, self.app)
        self.tk_root.update()
        self.assertEqual(_norm_color(arch.cget("bg")), _norm_color(p["bg"]))
        self._assert_colors_within(arch, p, "深色归档对话框")
        arch.close()
        self.tk_root.update()

        # Agent 选择 / 共享迁移选择
        picker = AgentPickerDialog(self.tk_root, self.app.engine.scan, "测试选择", "选择一个 Agent")
        self.tk_root.update()
        self.assertEqual(_norm_color(picker.cget("bg")), _norm_color(p["bg"]))
        self._assert_colors_within(picker, p, "深色 Agent 选择对话框")
        picker.close()
        direction = DirectionDialog(self.tk_root, "alpha", "Antigravity", "WorkBuddy")
        self.tk_root.update()
        self.assertEqual(_norm_color(direction.cget("bg")), _norm_color(p["bg"]))
        self._assert_colors_within(direction, p, "深色共享迁移对话框")
        direction.close()

        # 自绘菜单
        menu = ThemedMenu(self.tk_root)
        menu.add_command(label="复制路径", command=lambda: None)
        menu.add_separator()
        menu.add_command(label="不可用项", state="disabled")
        self.tk_root.update()
        self.assertEqual(_norm_color(menu.cget("bg")), _norm_color(p["border"]))
        self._assert_colors_within(menu, p, "深色自绘菜单")
        self.assertGreaterEqual(menu.index("end"), 2)
        menu.destroy()
        self.tk_root.update()

    def _matrix(self) -> dict[tuple, list[str]]:
        """遍历 范围 x 状态筛选 x 搜索 x 排序，记录每个组合下的行名称序列。"""
        out: dict[tuple, list[str]] = {}
        for scope in ("overview", "public", "agent:workbuddy", "project:proj-alpha"):
            self.app.select_scope(scope)
            for code in ("all", "issues", "broken_link", "protected"):
                self.app.set_status_filter(code)
                for q in ("", "alpha"):
                    self.app.set_search(q)
                    for col, rev in (("name", False), ("name", True), ("health", False)):
                        self.app.sort_column, self.app.sort_reverse = col, rev
                        self.app._populate_table()
                        names = [self.app._row_by_iid[i].name for i in self.app.table.get_children()]
                        out[(scope, code, q, col, rev)] = names
        return out

    def test_theme_matrix_scopes_filters_sort_same_in_both_themes(self) -> None:
        self.project_skill("proj-alpha", "proj-skill")
        self.app.engine.refresh()
        self.app._refresh_all()
        self.tk_root.update()

        self.app.apply_theme_mode("light", persist=False)
        self.tk_root.update()
        light = self._matrix()
        self.tk_root.update()

        self.app.apply_theme_mode("dark", persist=False)
        self.tk_root.update()
        dark = self._matrix()
        self.tk_root.update()

        self.assertEqual(set(light), set(dark))
        for key, names in light.items():
            self.assertEqual(dark[key], names, f"主题切换改变了筛选/排序结果：{key}")
        # 有数据的组合至少要存在，避免测试退化成空集
        self.assertTrue(any(n for n in light.values()), "矩阵中所有组合都为空，测试无效")
        self.assertTrue(light[("public", "all", "", "name", False)], "公共库应有技能行")
        self.assertTrue(light[("project:proj-alpha", "all", "", "name", False)], "项目范围应有项目技能行")

        # 深色下当前界面颜色全部来自深色调色板，且 ttk 样式为深色
        self._assert_colors_within(self.app.container, DARK_PALETTE, "深色矩阵结束状态")
        self._assert_ttk_dark()

    def test_toggle_keeps_filter_sort_and_selection(self) -> None:
        self.app.select_scope("overview")
        self.app.set_status_filter("all")
        self.app.set_search("")
        self.app.sort_column, self.app.sort_reverse = "name", True
        self.app._populate_table()
        self.tk_root.update()
        children = self.app.table.get_children()
        self.assertGreater(len(children), 0)
        first = children[0]
        self.app.table.selection_set(first)
        self.app.table.focus(first)
        self.app._on_table_select()
        sel_key = self.app._selected_row.key

        self.app.toggle_theme()
        self.tk_root.update()
        self.tk_root.update_idletasks()
        self.tk_root.update()
        self.assertEqual(self.app.theme_mode, "dark")
        self.assertEqual(self.app.status_filter, "all")
        self.assertEqual((self.app.sort_column, self.app.sort_reverse), ("name", True))
        after = [self.app._row_by_iid[i].name for i in self.app.table.get_children()]
        expected = [self.app._row_by_iid[i].name for i in children]
        self.assertEqual(after, expected, "切换主题后排序结果不一致")
        self.assertEqual(self.app._selected_row.key, sel_key)

    def test_saved_dark_preference_is_applied_on_next_start(self) -> None:
        self.app.apply_theme_mode("dark", persist=True)
        self.tk_root.update()
        root2 = tk.Tk()
        root2.withdraw()
        app2 = SkillDockApp(root2, Engine(self.cfg), preferences_path=self.pref_path)
        root2.update()
        try:
            self.assertEqual(app2.theme_mode, "dark")
            self.assertEqual(_norm_color(app2.container.cget("bg")), _norm_color(DARK_PALETTE["bg"]))
        finally:
            if app2._sash_after_id:
                root2.after_cancel(app2._sash_after_id)
            root2.destroy()


class RealEnvironmentDarkGuiTests(unittest.TestCase):
    """真实环境（只读）下的深色界面冒烟：只读取扫描结果，偏好写入临时路径，不写真实 data 目录。"""

    def test_real_scan_in_dark_theme_stays_readonly(self) -> None:
        from skilldock.ui.app import enable_dpi_awareness

        enable_dpi_awareness()
        real_cfg = load_config()
        real_pref = os.path.join(real_cfg.data_dir or ".", prefs.PREFERENCES_FILENAME)
        existed_before = os.path.exists(real_pref)
        with tempfile.TemporaryDirectory(prefix="skilldock-realpref-") as td:
            pref = os.path.join(td, "ui_preferences.json")
            root = tk.Tk()
            root.withdraw()
            set_theme("light")
            app = SkillDockApp(root, Engine(real_cfg), theme="dark", preferences_path=pref)
            root.update()
            try:
                self.assertEqual(app.theme_mode, "dark")
                self.assertFalse(app.engine.is_sandbox)
                self.assertTrue(len(app.engine.rows("overview")) > 0, "真实环境应有技能行")
                # 只读保护：真实环境预演不可执行
                row = app.engine.rows("public")[0]
                plan = app.engine.plan(OperationRequest(op="bind", package_id=row.package_id, agent_id="codex"))
                self.assertFalse(plan.executable, "真实环境预演必须不可执行")
                allowed = {_norm_color(v) for v in DARK_PALETTE.values() if isinstance(v, str) and v.startswith("#")}
                bad = [(w, c) for w, c in _widget_bg_colors(app.container) if c not in allowed]
                self.assertEqual(bad, [], f"真实环境深色界面存在非主题色：{bad[:8]}")
                self.assertEqual(prefs.load_theme_preference(pref), "dark")
            finally:
                try:
                    if app._sash_after_id:
                        root.after_cancel(app._sash_after_id)
                except Exception:
                    pass
                root.destroy()
        self.assertEqual(os.path.exists(real_pref), existed_before, "不得创建真实 data/ui_preferences.json")


if __name__ == "__main__":
    unittest.main()
