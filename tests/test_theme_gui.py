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


if __name__ == "__main__":
    unittest.main()
