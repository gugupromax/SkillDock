"""SkillDock 桌面主窗口（tkinter/ttk）。

界面只通过 Engine 读取扫描结果与生成计划；不直接操作文件系统。
真实管理模式逐次确认操作，受保护项目只读。
"""
from __future__ import annotations

import copy
from concurrent.futures import Future
from threading import Thread
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any

from .. import __version__
from ..config import AppConfig
from ..domain.models import OperationPlan, OperationRequest, Row
from ..engine import Engine
from . import preferences
from .dialogs import ProjectPickerDialog, ArchiveDialog, PlanDialog, TagDialog, pick_agent, pick_direction
from .theme import (
    FONT_BOLD,
    FONT_DETAIL_TITLE,
    FONT_MONO,
    FONT_SECTION,
    FONT_SMALL,
    FONT_TINY,
    FONT_TITLE,
    PALETTE,
    SEVERITY_COLORS,
    apply_theme,
    apply_window_frame,
    get_theme,
    set_theme,
)
from tkinter.font import Font
from .icons import LINES, icon
from .widgets import ThemedMenu

STATUS_OPTIONS: list[tuple[str, str]] = [
    ("全部状态", "all"),
    ("仅异常", "issues"),
    ("正常", "ok"),
    ("断链", "broken_link"),
    ("缺失", "missing"),
    ("重名", "duplicate_name"),
    ("目标冲突", "target_conflict"),
    ("越界", "out_of_boundary"),
    ("未知", "unknown"),
    ("保护项", "protected"),
    ("同名独立", "same_name_other"),
]

TABLE_COLUMNS = [
    ("name", "名称", 144, "w"),
    ("category", "主分类", 98, "w"),
    ("purpose", "技能用途", 212, "w"),
    ("kind", "类型", 66, "center"),
    ("source", "来源", 112, "w"),
    ("visible", "可见客户端", 142, "w"),
    ("health", "健康状态", 80, "center"),
]


class SearchEntry(tk.Entry):
    def __init__(self, master: tk.Misc, placeholder: str, on_change, **kw):
        super().__init__(master, **kw)
        self.placeholder = placeholder
        self.on_change = on_change
        self._has_placeholder = False
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        self.bind("<KeyRelease>", self._key)
        self.bind("<Escape>", lambda _e: self.clear())
        self._show_placeholder()

    def _show_placeholder(self) -> None:
        if not self.get():
            self._has_placeholder = True
            self.insert(0, self.placeholder)
            self.configure(fg=PALETTE["placeholder"])

    def _focus_in(self, _e=None) -> None:
        if self._has_placeholder:
            self.delete(0, "end")
            self._has_placeholder = False
            self.configure(fg=PALETTE["input_fg"])

    def _focus_out(self, _e=None) -> None:
        if not self.get():
            self._show_placeholder()

    def _key(self, _e=None) -> None:
        if self._has_placeholder:
            return
        self.on_change(self.value())

    def value(self) -> str:
        return "" if self._has_placeholder else self.get().strip()

    def clear(self) -> None:
        self._has_placeholder = False
        self.delete(0, "end")
        self.configure(fg=PALETTE["input_fg"])
        self.on_change("")

    def set_value(self, text: str) -> None:
        self._has_placeholder = False
        self.delete(0, "end")
        if text:
            self.insert(0, text)
            self.configure(fg=PALETTE["input_fg"])
        else:
            self.configure(fg=PALETTE["input_fg"])
            try:
                if self.focus_get() is not self:
                    self._show_placeholder()
            except Exception:
                self._show_placeholder()
        self.on_change(text)

    def set_text(self, text: str) -> None:
        """仅设置显示文本（不触发 on_change）；用于切换主题重建界面后恢复搜索框内容。"""
        self._has_placeholder = False
        self.delete(0, "end")
        if text:
            self.insert(0, text)
            self.configure(fg=PALETTE["input_fg"])
        else:
            self.configure(fg=PALETTE["input_fg"])
            self._show_placeholder()


class SkillDockApp:
    def __init__(self, root: tk.Tk, engine: Engine, theme: str | None = None, preferences_path: str | None = None):
        self.root = root
        self.engine = engine
        self._refresh_job = None
        self.category = ""
        self.expand_entries = tk.BooleanVar(master=root, value=False)
        self.include_secondary = tk.BooleanVar(master=root, value=False)
        self.hide_builtin = tk.BooleanVar(master=root, value=False)
        self.current_scope = "overview"
        self.search_query = ""
        self.status_filter = "all"
        self.sort_column = "name"
        self.sort_reverse = False
        self._all_rows: list[Row] = []
        self._filtered_rows: list[Row] = []
        self._row_by_iid: dict[str, Row] = {}
        self._scope_meta: dict[str, dict[str, str]] = {}
        self._selected_row: Row | None = None
        self._drag: dict[str, Any] | None = None
        self.last_plan_dialog: PlanDialog | None = None
        self.last_archive_dialog: ArchiveDialog | None = None
        self.last_plan: OperationPlan | None = None
        self._sash_after_id: str | None = None

        # 主题偏好：显式参数（--theme）> 已保存偏好 > 默认深色
        self.preferences_path = preferences_path or preferences.preferences_path(engine)
        initial = preferences.resolve_initial_theme(self.preferences_path, theme)
        set_theme(initial)
        self.theme_mode = get_theme()
        if theme is not None and preferences.normalize_theme(theme) is not None:
            try:
                preferences.save_theme_preference(self.preferences_path, self.theme_mode)
            except Exception:
                pass

        root.title(f"SkillDock {__version__} · 跨 Agent 技能管理器")
        root.geometry("1500x880")
        root.minsize(1200, 720)
        root.bind("<Map>", lambda e: apply_window_frame(root) if e.widget is root else None, add="+")
        self._build_all()
        self._refresh_all(select_key="overview")
        if self.table.exists("r0"):
            self.table.selection_set("r0")
            self.table.focus("r0")
        self._sash_after_id = root.after(90, self._init_sashes)
        root.bind("<F5>", lambda _e: self._on_refresh())
        root.bind("<Control-f>", lambda _e: self.search_entry.focus_set())

    # ------------------------------------------------------------------
    # 主题切换（浅色 <-> 深色，记忆偏好；重建主界面容器以统一全部控件配色）
    # ------------------------------------------------------------------
    def toggle_theme(self) -> None:
        # 通过 after_idle 延迟到按钮回调返回后再重建容器，避免在按钮自身回调中销毁按钮
        target = preferences.next_theme(self.theme_mode)
        self.root.after_idle(lambda t=target: self.apply_theme_mode(t, persist=True))

    def apply_theme_mode(self, mode: str, persist: bool = True) -> None:
        normalized = preferences.normalize_theme(mode)
        if normalized is None:
            return
        old_scope = self.current_scope
        old_search = self.search_query
        old_filter = self.status_filter
        old_key = self._selected_row.key if self._selected_row else None
        set_theme(normalized)
        self.theme_mode = get_theme()
        save_err = ""
        if persist:
            try:
                preferences.save_theme_preference(self.preferences_path, self.theme_mode)
            except Exception as exc:
                save_err = f"偏好保存失败：{exc}"
        self._rebuild_ui(old_scope, old_search, old_filter, old_key, save_err)

    def _rebuild_ui(self, scope: str, search: str, status: str, selected_key: str | None, save_err: str = "") -> None:
        if self._sash_after_id:
            try:
                self.root.after_cancel(self._sash_after_id)
            except tk.TclError:
                pass
            self._sash_after_id = None
        self.current_scope = scope or "overview"
        self.search_query = search or ""
        self.status_filter = status or "all"
        self._selected_row = None
        self._all_rows = []
        self._filtered_rows = []
        self._row_by_iid = {}
        self._drag = None
        try:
            self.container.destroy()
        except (AttributeError, tk.TclError):
            pass
        self._build_all()
        self._refresh_tree()
        key = self.current_scope if self.current_scope in self._scope_meta else "overview"
        if self.nav.exists(key):
            self.nav.selection_set(key)
            self.nav.focus(key)
            self.nav.see(key)
        self.select_scope(key)
        self.search_entry.set_text(self.search_query)
        if selected_key:
            for iid, row in self._row_by_iid.items():
                if row.key == selected_key:
                    self.table.selection_set(iid)
                    self.table.focus(iid)
                    self.table.see(iid)
                    self._selected_row = row
                    self._show_detail(row)
                    break
        self._sash_after_id = self.root.after(90, self._init_sashes)
        extra = f"已切换到{preferences.theme_label(self.theme_mode)}模式"
        if save_err:
            extra += f"（{save_err}）"
        self._update_status(extra=extra)

    def _build_all(self) -> None:
        p = PALETTE
        self.root.configure(bg=p["bg"])
        apply_theme(self.root)
        self.window_icons = [icon(self.root, "mark", p["accent"], size) for size in (32, 16)]
        self.root.iconphoto(True, *self.window_icons)
        self.root.iconphoto(False, *self.window_icons)
        apply_window_frame(self.root)
        self.container = tk.Frame(self.root, bg=p["bg"])
        self.container.pack(fill="both", expand=True)
        self._build_header()
        self._build_statusbar()
        self._build_main()

    # ------------------------------------------------------------------
    # 布局构建
    # ------------------------------------------------------------------
    def _build_header(self) -> None:
        p = PALETTE
        self.icons = {k: icon(self.root, k, p["accent"] if k == "mark" else p["muted"],
                              27 if k == "mark" else 16) for k in LINES}
        bg = p["header_bg"]
        header = tk.Frame(self.container, bg=bg, height=60)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(header, image=self.icons["mark"], text="  SkillDock", compound="left",
                 bg=bg, fg=p["header_fg"], font=FONT_TITLE).pack(side="left", padx=(20, 57))

        def action(label, key, command):
            button = tk.Button(header, text=label, image=self.icons[key], compound="left",
                               bg=p["header_btn_bg"], fg=p["header_btn_fg"], bd=0,
                               activebackground=p["header_btn_hover"], activeforeground=p["text"],
                               font=FONT_SMALL, padx=9, pady=6, cursor="hand2", command=command)
            button.bind("<Enter>", lambda e: button.configure(bg=p["header_btn_hover"]))
            button.bind("<Leave>", lambda e: button.configure(bg=p["header_btn_bg"]))
            button.pack(side="right", padx=6)
            return button

        self.theme_btn = action(preferences.toggle_button_text(self.theme_mode),
                                "moon" if self.theme_mode == "light" else "sun", self.toggle_theme)
        self.btn_archive = action("  归档与恢复", "archive", self._open_archive)
        self.btn_refresh = action("  刷新  F5", "refresh", self._on_refresh)
        self.install_btn = action("  安装技能", "box", self._install)
        if self.engine.guard is None:
            self.install_btn.configure(state="disabled")
        if not self.engine.managing:
            tk.Label(header, text="模拟环境" if self.engine.is_sandbox else self.engine.mode_label,
                     bg=bg, fg=p["warn"], font=FONT_TINY).pack(side="right", padx=15)
        field = tk.Frame(header, bg=p["input_bg"], highlightthickness=1,
                         highlightbackground=p["input_border"])
        field.pack(side="left", fill="x", expand=True, padx=(0, 32))
        tk.Label(field, image=self.icons["search"], bg=p["input_bg"]).pack(side="left", padx=9)
        tk.Label(field, text="Ctrl + F", font=FONT_TINY, bg=p["input_bg"],
                 fg=p["muted"]).pack(side="right", padx=10)
        self.search_entry = SearchEntry(field, "搜索技能名称、用途或路径", self._on_search_change,
            relief="flat", bg=p["input_bg"], fg=p["input_fg"], insertbackground=p["input_fg"],
            selectbackground=p["select_bg"], selectforeground=p["select_fg"], font=FONT_SMALL,
            highlightthickness=0)
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.search_entry.bind("<Down>", self._focus_results)
        self.search_entry.bind("<Return>", self._focus_results)
        for event, color in (("<FocusIn>", "input_focus"), ("<FocusOut>", "input_border")):
            self.search_entry.bind(event, lambda e, c=color: field.configure(highlightbackground=p[c]), add="+")
        tk.Frame(self.container, bg=p["border"], height=1).pack(fill="x")

    def _focus_results(self, event):
        items = self.table.get_children()
        if items:
            iid = self.table.focus()
            if iid not in items:
                iid = items[0]
            self.table.selection_set(iid)
            self.table.focus(iid)
            self.table.see(iid)
            self.table.focus_set()
        return "break"

    def _build_toolbar(self, bar) -> None:
        p = PALETTE
        current_label = next((lbl for lbl, code in STATUS_OPTIONS if code == self.status_filter), STATUS_OPTIONS[0][0])
        self.status_var = tk.StringVar(value=current_label)
        self.status_combo = ttk.Combobox(bar, textvariable=self.status_var, values=[x[0] for x in STATUS_OPTIONS], state="readonly", width=10, font=FONT_SMALL)
        self.status_combo.pack(side="left", padx=(0, 10), ipady=2)
        self.status_combo.bind("<<ComboboxSelected>>", self._on_status_selected)
        self.hide_builtin_btn = tk.Checkbutton(
            bar, text="隐藏内置", variable=self.hide_builtin, command=self._populate_table,
            bg=p["panel"], fg=p["text"], activebackground=p["panel"],
            activeforeground=p["heading"], selectcolor=p["input_bg"],
            highlightthickness=0, font=FONT_SMALL, cursor="hand2",
        )
        self.hide_builtin_btn.pack(side="left", padx=(0, 6))
        self.secondary_btn = tk.Checkbutton(
            bar, text="含辅助", variable=self.include_secondary, command=self._populate_table,
            bg=p["panel"], fg=p["text"], activebackground=p["panel"],
            activeforeground=p["heading"], selectcolor=p["input_bg"],
            highlightthickness=0, font=FONT_SMALL, cursor="hand2")
        self.secondary_btn.pack(side="left", padx=(0, 5))

        def btn(text, command):
            return ttk.Button(bar, text=text, command=command)

        self.btn_bind = btn("绑定到 Agent…", self._act_bind)
        self.btn_unbind = btn("解除入口", self._act_unbind)
        self.btn_delete_owned = btn("删除独立…", self._act_delete_owned)
        self.btn_delete_public = btn("删除公共…", self._act_delete_public)
        self.btn_promote = btn("提升到公共库…", self._act_promote)
        self.btn_share = btn("共享/迁移…", self._act_share_or_migrate)

    def _build_main(self) -> None:
        p = PALETTE
        self.paned = ttk.Panedwindow(self.container, orient="horizontal")
        self.paned.pack(fill="both", expand=True)

        # ---- 左栏：树 ----
        left = tk.Frame(self.paned, bg=p["panel_alt"])
        self.paned.add(left, weight=0)
        lhead = tk.Frame(left, bg=p["panel_alt"])
        lhead.pack(fill="x", padx=12, pady=(16, 15))
        tk.Label(lhead, text="技能库", bg=p["panel_alt"], fg=p["text"], font=FONT_SECTION).pack(side="left")
        self.entries_toggle = tk.Checkbutton(lhead, text="展开入口", variable=self.expand_entries,
            command=lambda: self.select_scope(self.current_scope), font=FONT_TINY, cursor="hand2",
            bg=p["panel_alt"], fg=p["text"], activebackground=p["panel_alt"],
            activeforeground=p["accent"], selectcolor=p["input_bg"], highlightthickness=0)
        tree_wrap = tk.Frame(left, bg=p["panel_alt"])
        tree_wrap.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        self.nav = ttk.Treeview(tree_wrap, show="tree", style="Nav.Treeview", columns=("count",), selectmode="browse")
        self.nav.column("#0", width=145, minwidth=80, stretch=True)
        self.nav.column("count", width=38, minwidth=32, stretch=False, anchor="center")
        nav_vs = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.nav.yview)
        self.nav.configure(yscrollcommand=nav_vs.set)
        self.nav.pack(side="left", fill="both", expand=True)
        nav_vs.pack(side="right", fill="y")
        self.nav.tag_configure("section", font=FONT_BOLD, foreground=p["muted"])
        self.nav.tag_configure("warn", foreground=p["warn"])
        self.nav.tag_configure("error", foreground=p["danger"])
        self.nav.bind("<<TreeviewSelect>>", self._on_nav_select)
        self.nav.bind("<Button-3>", self._on_nav_context)
        lfoot = tk.Frame(left, bg=p["panel_alt"])
        lfoot.pack(fill="x", padx=8, pady=(2, 8))
        ttk.Button(lfoot, text="添加项目…", command=self._on_add_project).pack(side="left", padx=(0, 4))
        ttk.Button(lfoot, text="移除项目", command=self._on_remove_project).pack(side="left")

        # ---- 中栏：表格 ----
        center = tk.Frame(self.paned, bg=p["panel"])
        self.paned.add(center, weight=1)
        chead = tk.Frame(center, bg=p["panel"])
        chead.pack(fill="x", padx=12, pady=(12, 12))
        self.center_title = tk.Label(chead, text="总览", bg=p["panel"], fg=p["text"], font=FONT_SECTION)
        self.center_title.pack(side="left")
        self.category_combo = ttk.Combobox(chead, state="readonly", width=14, height=13, font=FONT_SMALL)
        self.category_combo.pack(side="right")
        self.category_combo.bind("<<ComboboxSelected>>", self._select_category)
        filters = tk.Frame(chead, bg=p["panel"])
        filters.pack(side="right")
        self._build_toolbar(filters)
        self.center_note = tk.Label(chead, text="", bg=p["panel"], fg=p["muted"], font=FONT_TINY)
        self.center_note.pack(side="left", padx=(10, 0))
        table_wrap = tk.Frame(center, bg=p["panel"])
        table_wrap.pack(fill="both", expand=True, padx=2, pady=(0, 4))
        self.table = ttk.Treeview(table_wrap, columns=[c[0] for c in TABLE_COLUMNS], show="headings", selectmode="extended")
        for cid, text, width, anchor in TABLE_COLUMNS:
            self.table.heading(cid, text=text, anchor=anchor, command=lambda c=cid: self._on_heading_click(c))
            self.table.column(cid, width=width, minwidth=60, anchor=anchor, stretch=(cid == "purpose"))
        self.cell_font = Font(root=self.root, font=FONT_SMALL)
        self.table.bind("<Configure>", self._resize_table)
        self.table.bind("<ButtonRelease-1>", lambda e: self._fit_cells(), add="+")
        self.table.tag_configure("hover", background=p["panel_hover"])
        self.table.bind("<Motion>", self._hover_row)
        self.table.bind("<Leave>", self._hover_row)
        self._hover_iid = ""
        self._cell_sizes = None
        vs = ttk.Scrollbar(table_wrap, orient="vertical", command=self.table.yview)
        hs = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.table.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        def scroll(first, last):
            hs.set(first, last)
            if float(last)-float(first) >= .999:
                hs.grid_remove()
            else:
                hs.grid(row=1, column=0, sticky="ew")
        self.table.configure(xscrollcommand=scroll)
        table_wrap.rowconfigure(0, weight=1)
        table_wrap.columnconfigure(0, weight=1)
        self.table.tag_configure("sev_error", foreground=p["danger"])
        self.table.tag_configure("sev_warn", foreground=p["warn"])
        self.table.tag_configure("sev_info", foreground=p["muted"])
        self.table.tag_configure("sev_ok", foreground=p["text"])
        self.table.tag_configure("odd", background=p["row_odd"])
        self.table.tag_configure("even", background=p["row_even"])
        self.table.bind("<<TreeviewSelect>>", self._on_table_select)
        self.table.bind("<Control-a>", self._select_all_tags)
        self.table.bind("<Control-t>", lambda event: self._edit_tags())
        self.table.bind("<Button-3>", self._on_table_context)
        self.table.bind("<ButtonPress-1>", self._on_drag_press, add="+")
        self.table.bind("<B1-Motion>", self._on_drag_motion, add="+")
        self.table.bind("<ButtonRelease-1>", self._on_drag_release, add="+")
        self.empty_label = tk.Label(center, text="", bg=p["panel"], fg=p["subtle"], font=FONT_SMALL)


        # ---- 右栏：详情 ----
        right = tk.Frame(self.paned, bg=p["panel"])
        self.paned.add(right, weight=0)
        rhead = tk.Frame(right, bg=p["panel"])
        rhead.pack(fill="x", padx=16, pady=(12, 10))
        self.menu_btn = ttk.Button(rhead, text="操作 ▾", command=self._actions, state="disabled", width=7)
        self.menu_btn.pack(side="right")
        self.tag_btn = ttk.Button(rhead, text="编辑标签", image=self.icons["tag"], compound="left",
                                  command=self._edit_tags, state="disabled")
        self.tag_btn.pack(side="right", padx=6)
        self.tabs = []
        for i, title in enumerate(("概览", "原文")):
            tab = tk.Button(rhead, text=title, font=FONT_BOLD, bg=p["panel"], relief="flat", bd=0,
                            activebackground=p["panel_hover"], activeforeground=p["accent"],
                            cursor="hand2", command=lambda n=i: self._tab(n))
            tab.pack(side="left", padx=(0, 9))
            self.tabs.append(tab)
        tk.Frame(right, bg=p["border"], height=1).pack(fill="x")
        self.detail_title = tk.Label(right, text="详情", bg=p["panel"], fg=p["text"],
                                     font=FONT_DETAIL_TITLE, anchor="w", justify="left")
        self.detail_title.pack(fill="x", padx=18, pady=(15, 6))
        self.detail_title.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(160,e.width-4)))
        self.detail_chips = tk.Frame(right, bg=p["panel"])
        self.detail_chips.pack(fill="x", padx=18, pady=(0, 4))
        self.detail_paned = tk.Frame(right, bg=p["panel"])
        self.detail_paned.pack(fill="both", expand=True, padx=(8, 0), pady=(0, 6))
        info_wrap = self.info_wrap = tk.Frame(self.detail_paned, bg=p["panel"])
        self.info_text = tk.Text(
            info_wrap,
            bg=p["panel"],
            fg=p["text"],
            font=FONT_SMALL,
            relief="flat",
            wrap="char",
            padx=10,
            pady=4,
            highlightthickness=0,
            state="disabled",
            cursor="arrow",
            selectbackground=p["select_bg"],
            selectforeground=p["select_fg"],
        )
        info_vs = ttk.Scrollbar(info_wrap, orient="vertical", command=self.info_text.yview)
        self.info_text.configure(yscrollcommand=info_vs.set)
        self.info_text.pack(side="left", fill="both", expand=True)
        info_vs.pack(side="right", fill="y")
        self.info_text.tag_configure("h", font=FONT_BOLD, foreground=p["muted"], spacing1=15, spacing3=5)
        self.info_text.configure(tabs=(105,), spacing2=3, spacing3=3)
        self.info_text.tag_configure("label", foreground=p["muted"])
        self.info_text.tag_configure("copy", foreground=p["accent"], font=FONT_TINY)
        self.info_text.tag_bind("copy", "<Button-1>", lambda e: self._copy(self.example))
        self.info_text.tag_bind("copy", "<Enter>", lambda e: e.widget.configure(cursor="hand2"))
        self.info_text.tag_bind("copy", "<Leave>", lambda e: e.widget.configure(cursor="arrow"))
        self.info_text.tag_configure("value", foreground=p["text"])
        self.info_text.tag_configure("mono", foreground=p["muted"], font=FONT_MONO)
        self.info_text.tag_configure("muted", foreground=p["muted"])
        self.info_text.tag_configure("err", foreground=p["danger"])
        self.info_text.tag_configure("warn", foreground=p["warn"])
        self.info_text.tag_configure("ok", foreground=p["ok"])

        prev_wrap = tk.Frame(self.detail_paned, bg=p["panel"])
        self.prev_wrap = prev_wrap
        self._tab(0)
        self.preview_title = tk.Label(prev_wrap, text="SKILL.md 只读预览", bg=p["panel"], fg=p["muted"], font=FONT_TINY, anchor="w")
        self.preview_title.pack(fill="x", padx=10, pady=(8, 8))
        self.preview_title.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(160, e.width-5)))
        self.preview_title.configure(justify="left")
        prev_inner = tk.Frame(prev_wrap, bg=p["panel"])
        prev_inner.pack(fill="both", expand=True)
        self.preview_text = tk.Text(
            prev_inner,
            bg=p["preview_bg"],
            fg=p["text"],
            font=FONT_MONO,
            relief="flat",
            wrap="char",
            padx=10,
            pady=6,
            highlightthickness=1,
            highlightbackground=p["preview_border"],
            state="disabled",
            cursor="arrow",
            selectbackground=p["select_bg"],
            selectforeground=p["select_fg"],
        )
        prev_vs = ttk.Scrollbar(prev_inner, orient="vertical", command=self.preview_text.yview)
        self.preview_text.configure(yscrollcommand=prev_vs.set)
        self.preview_text.pack(side="left", fill="both", expand=True)
        prev_vs.pack(side="right", fill="y")

    def _tab(self, index):
        for i, frame in enumerate((self.info_wrap, self.prev_wrap)):
            self.tabs[i].configure(fg=PALETTE["accent" if i == index else "muted"])
            if i == index:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()

    def _actions(self):
        rows = self._selection()
        if rows:
            b = self.menu_btn
            self._build_row_menu(rows[0]).tk_popup(b.winfo_rootx(), b.winfo_rooty()+b.winfo_height())

    def _hover_row(self, event):
        row = "" if event.type == tk.EventType.Leave else self.table.identify_row(event.y)
        if row == self._hover_iid:
            return
        for item in (self._hover_iid, row):
            if item and self.table.exists(item):
                tags = [tag for tag in self.table.item(item, "tags") if tag != "hover"]
                self.table.item(item, tags=(["hover"] if item == row else []) + tags)
        self._hover_iid = row

    def _resize_table(self, event):
        width = event.width
        cols = ["name", "purpose", "visible", "health"]
        if width >= 770:
            cols.insert(1, "category")
        if width >= 1120:
            cols[3:3] = ["kind", "source"]
        self.table.configure(displaycolumns=cols)
        for key, size in (("name", min(225, max(145, width//4))), ("category", 111),
                          ("visible", min(210, max(142, width//5))), ("health", 90)):
            self.table.column(key, width=size)
        fixed = sum(self.table.column(k, "width") for k in cols if k != "purpose")
        self.table.column("purpose", width=max(128, width-fixed))
        self._fit_cells()

    def _fit_cells(self):
        sizes = {k:self.table.column(k, "width")-18 for k in ("name", "purpose", "visible", "category")}
        if getattr(self, "_cell_sizes", None) == sizes:
            return
        self._cell_sizes = sizes
        measure = self.cell_font.measure

        def shorten(value, limit):
            value = " ".join(value.split())
            if measure(value) <= limit:
                return value
            lo, hi = 0, len(value)
            while lo+1 < hi:
                mid = (lo+hi)//2
                if measure(value[:mid]+"…") <= limit:
                    lo = mid
                else:
                    hi = mid
            return value[:lo]+"…"

        for iid in self.table.get_children():
            row = self._row_by_iid[iid]
            clients = [v.split("·")[0] for v in row.visible.split("、")] if "·" in row.visible and not (row.scope_key.startswith("project:") and self.expand_entries.get()) else [row.visible]
            total = len(clients)
            while len(clients)>1 and measure(" · ".join(clients)) > sizes["visible"]-(24 if len(clients)<total else 0):
                clients.pop()
            extra = total - len(clients)
            visible = " · ".join(clients) + (f" +{extra}" if extra else "")
            category = row.categories[0]
            for col, value in (("name",row.name), ("purpose",row.purpose), ("visible",visible), ("category",category)):
                self.table.set(iid, col, shorten(value, sizes[col]))

    def _build_statusbar(self) -> None:
        p = PALETTE
        tk.Frame(self.container, bg=p["border"], height=1).pack(side="bottom", fill="x")
        bar = tk.Frame(self.container, bg=p["panel_alt"], height=28)
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)
        self.status_left = tk.Label(bar, text="", bg=p["panel_alt"], fg=p["text"], font=FONT_TINY, anchor="w")
        self.status_left.pack(side="left", padx=12)
        self.status_right = tk.Label(bar, text="", bg=p["panel_alt"], fg=p["muted"], font=FONT_TINY, anchor="e")
        self.status_right.pack(side="right", padx=12)

    def _init_sashes(self) -> None:
        try:
            self.root.update_idletasks()
            total = self.paned.winfo_width()
            if total < 600:
                return
            left_w = 210
            right_w = max(310, min(422, total // 4))
            self.paned.sashpos(0, left_w)
            self.paned.sashpos(1, max(left_w + 320, total - right_w))
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # 刷新与导航
    # ------------------------------------------------------------------
    def _refresh_all(self, select_key: str | None = None) -> None:
        self._refresh_tree()
        key = select_key or self.current_scope
        if key not in self._scope_meta:
            key = "overview"
        if self.nav.exists(key):
            self.nav.selection_set(key)
            self.nav.focus(key)
            self.nav.see(key)
        self.select_scope(key)

    def _batch_library(self, mode, names=()):
        from .batch import BatchDialog
        try:
            batch = self.engine.batch_library()
            if mode == "restore" and not batch.groups():
                self._notify("恢复公共库", "没有可恢复的公共库迁移记录。")
                return
            if mode != "restore" and not names:
                self._notify("批量管理", "当前没有可处理的技能。")
                return
            dlg = BatchDialog(self.root, batch, mode, names)
        except Exception as exc:
            self._notify("无法打开批量管理", str(exc))
            return
        self.root.wait_window(dlg)
        if dlg.result:
            self.engine.refresh()
            self.search_entry.set_value("")
            self.search_query = self.category = ""
            self.status_filter = STATUS_OPTIONS[0][1]
            self.status_var.set(STATUS_OPTIONS[0][0])
            self._refresh_all(select_key="public" if mode == "restore" else "managed")

    def _batch_options(self, menu, rows):
        if not rows or self.engine.guard is None:
            return
        packages = [self.engine.scan.packages.get(r.package_id) for r in rows]
        names = [r.name for r in rows]
        if all(p and p.origin == "public" and r.kind == "entity" for p, r in zip(packages, rows)):
            menu.add_command(label="迁移到独立原件库…", command=lambda: self._batch_library("move", names))
        elif all(p and p.origin == "managed" and p.owner_id == "library" for p in packages):
            menu.add_command(label="批量分配客户端…", command=lambda: self._batch_library("assign", names))
            menu.add_command(label="恢复公共库整批迁移…", command=lambda: self._batch_library("restore"))

    def _install(self, name="", project="", adopt=""):
        from .install import InstallDialog
        dlg = InstallDialog(self.root, self, name, project, adopt)
        self.root.wait_window(dlg)
        if dlg.result:
            self._on_refresh()

    def _on_refresh(self) -> None:
        if self._refresh_job is not None:
            return
        engine = self.engine
        previous = engine.scan
        cfg = copy.deepcopy(engine.cfg)
        job = self._refresh_job = Future()
        self.btn_refresh.configure(text="扫描中…", state="disabled")

        def run():
            try:
                job.set_result(engine.scan_snapshot(cfg))
            except Exception as exc:
                job.set_exception(exc)

        def finish():
            if not job.done():
                self.root.after(40, finish)
                return
            self._refresh_job = None
            self.btn_refresh.configure(text="刷新 F5", state="normal")
            if engine.scan is not previous:
                return  # A newer project change or transaction already refreshed the view.
            if job.exception():
                messagebox.showerror("刷新失败", str(job.exception()), parent=self.root)
                return
            engine.accept_scan(job.result())
            self._refresh_all(select_key=self.current_scope)

        Thread(target=run, daemon=True).start()
        self.root.after(40, finish)

    def _refresh_tree(self) -> None:
        scopes = self.engine.scopes()
        self._scope_meta = {}
        self.nav.delete(*self.nav.get_children())
        for s in scopes:
            self._scope_meta[s.key] = {"label": s.label, "kind": s.kind, "note": s.note or ""}
        # 总览
        ov = next((s for s in scopes if s.key == "overview"), None)
        if ov:
            self.nav.insert("", "end", iid="overview", text="  全部技能", image=self.icons["grid"], values=(ov.count,))
        managed = next((s for s in scopes if s.key == "managed"), None)
        if managed:
            self.nav.insert("", "end", iid="managed", text="  独立原件库", image=self.icons["box"], values=(managed.count,))
        # 公共库
        pub = next((s for s in scopes if s.key == "public"), None)
        if pub:
            self.nav.insert("", "end", iid="public", text="  公共库", image=self.icons["box"], values=(pub.count,), tags=("error",) if pub.status == "error" else ())
        # 按 Agent
        agents = [s for s in scopes if s.kind == "agent"]
        self.nav.insert("", "end", iid="sec:agents", text="  客户端", image=self.icons["agent"], open=True, tags=("section",))
        for s in agents:
            tags = ("warn",) if s.status == "warn" else ()
            self.nav.insert("sec:agents", "end", iid=s.key, text=s.label.rsplit("（",1)[0], values=(s.count,), tags=tags)
        # 项目
        project_scopes = [s for s in scopes if s.kind == "project"]
        self.nav.insert("", "end", iid="sec:projects", text="  项目", image=self.icons["folder"], open=True, tags=("section",))
        for s in project_scopes:
            tags = ("warn",) if s.status == "warn" else ()
            self.nav.insert("sec:projects", "end", iid=s.key, text=s.label.rsplit("（",1)[0], values=(s.count,), tags=tags)
        # 保护项
        prot = next((s for s in scopes if s.key == "protected"), None)
        if prot:
            self.nav.insert("", "end", iid="protected", text="  "+prot.label.split("（")[0], image=self.icons["lock"], values=(prot.count,))

    def _on_nav_select(self, _event=None) -> None:
        sel = self.nav.selection()
        if not sel:
            return
        key = sel[0]
        if key.startswith("sec:"):
            return
        if key != self.current_scope:
            self.select_scope(key)

    def _reload_rows(self) -> None:
        """按当前范围重新取行：项目范围需保持分组（与展开开关一致），不能退回原始入口行。"""
        if self.current_scope.startswith("project:"):
            self._all_rows = self.engine.project_rows(self.current_scope, self.expand_entries.get())
        else:
            self._all_rows = self.engine.rows(self.current_scope)

    def select_scope(self, key: str) -> None:
        if key not in self._scope_meta and key != "overview":
            key = "overview"
        self.current_scope = key
        if key.startswith("project:"):
            self.entries_toggle.pack(side="right")
        else:
            self.entries_toggle.pack_forget()
        self._reload_rows()
        meta = self._scope_meta.get(key, {"label": "总览", "note": ""})
        self.center_title.configure(text="全部技能" if key=="overview" else meta["label"].rsplit("（",1)[0])
        note = meta.get("note") or ""
        if key.startswith("agent:"):
            info = self.engine.scan.agent(key.split(":", 1)[1])
            if info:
                note = f"{info.status_label} · {info.dir_exists and '目录存在' or '目录不存在'} · 可见/自有入口 {info.entry_count}"
        self.scope_note = note
        self.center_note.configure(text="")
        self._populate_table()

    def _on_search_change(self, text: str) -> None:
        self.search_query = text or ""
        self._populate_table()

    def _on_status_selected(self, _event=None) -> None:
        label = self.status_var.get()
        code = dict(STATUS_OPTIONS).get(label, "all")
        self.status_filter = code
        self._populate_table()

    def set_search(self, text: str) -> None:
        self.search_entry.set_value(text)

    def set_status_filter(self, code: str) -> None:
        for label, c in STATUS_OPTIONS:
            if c == code:
                self.status_var.set(label)
        self.status_filter = code
        self._populate_table()

    def _on_heading_click(self, col: str) -> None:
        if self.sort_column == col:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_column = col
            self.sort_reverse = False
        self._populate_table()

    def _sort_rows(self, rows: list[Row]) -> list[Row]:
        keymap = {
            "name": lambda r: (r.name.casefold(), r.source.casefold()),
            "category": lambda r: (r.categories, r.name.casefold()),
            "purpose": lambda r: (r.purpose.casefold(), r.name.casefold()),
            "kind": lambda r: (r.kind_label, r.name.casefold()),
            "source": lambda r: (r.source.casefold(), r.name.casefold()),
            "visible": lambda r: (r.visible.casefold(), r.name.casefold()),
            "health": lambda r: (r.severity, r.health_label, r.name.casefold()),
        }
        fn = keymap.get(self.sort_column, keymap["name"])
        return sorted(rows, key=fn, reverse=self.sort_reverse)

    def _select_category(self, _event=None) -> None:
        index = self.category_combo.current()
        if index >= 0:
            self.category = ("", *self.engine.tag_choices)[index]
            self._populate_table()

    def _populate_table(self) -> None:
        rows = self.engine.filter_rows(self._all_rows, self.search_query, self.status_filter, hide_builtin=self.hide_builtin.get())
        from collections import Counter
        include_all = self.include_secondary.get()
        def filter_tags(row):
            return row.categories if include_all else row.categories[:1]

        counts = Counter(tag for row in rows for tag in filter_tags(row))
        self.category_combo.configure(values=[f"全部分类（{len(rows)}）"] + [
            f"{tag}（{counts[tag]}）" for tag in self.engine.tag_choices])
        if self.category not in self.engine.tag_choices:
            self.category = ""
        self.category_combo.current(("", *self.engine.tag_choices).index(self.category))
        if self.category:
            rows = [row for row in rows if self.category in filter_tags(row)]
        for key, caption, *_ in TABLE_COLUMNS:
            arrow = (" ↓" if self.sort_reverse else " ↑") if key == self.sort_column else ""
            if key == "visible" and self.current_scope.startswith("project:"):
                caption = "项目入口" if self.expand_entries.get() else "项目客户端"
            self.table.heading(key, text=caption + arrow)
        self._filtered_rows = self._sort_rows(rows)
        keep = {r.key for r in self._selection()}
        self.table.delete(*self.table.get_children())
        self._row_by_iid = {}
        for idx, row in enumerate(self._filtered_rows):
            iid = f"r{idx}"
            self._row_by_iid[iid] = row
            tags = [f"sev_{row.severity}", "odd" if idx % 2 else "even"]
            self.table.insert("", "end", iid=iid, values=(row.name, "", row.purpose,
                              row.kind_label, row.source, row.visible, row.health_label), tags=tags)
        self._cell_sizes = None
        self._fit_cells()
        if not self._filtered_rows:
            self.empty_label.place(relx=.5, y=138, anchor="center")
            if self.hide_builtin.get() and any(r.kind == "protected" and (not self.category or self.category in filter_tags(r))
                                               for r in self.engine.filter_rows(self._all_rows, self.search_query, self.status_filter)):
                self.empty_label.configure(text="内置技能已隐藏。取消勾选「隐藏内置」即可查看。")
            elif self.category:
                self.empty_label.configure(text="当前条件下无此类技能。请选择「全部分类」或调整筛选。")
            else:
                self.empty_label.configure(text="没有匹配的记录。可清空搜索或切换状态筛选（Esc 清空搜索）。" if (self.search_query or self.status_filter != "all") else "该范围下没有入口。")
        else:
            self.empty_label.place_forget()
        self._update_status()
        # 保持或清空详情
        if self._filtered_rows:
            # 优先保持原选中行
            if len(keep) > 1:
                items = [iid for iid, row in self._row_by_iid.items() if row.key in keep]
                if items:
                    self.table.selection_set(items)
                    self._on_table_select()
                    return
            selected_key = self._selected_row.key if self._selected_row else None
            for iid, row in self._row_by_iid.items():
                if row.key == selected_key:
                    self.table.selection_set(iid)
                    self.table.focus(iid)
                    self.table.see(iid)
                    self._selected_row = row
                    self._show_detail(row)
                    return
            self._selected_row = None
            self._clear_detail()
        else:
            self._selected_row = None
            self._clear_detail()

    def _selection(self):
        return [self._row_by_iid[i] for i in self.table.selection() if i in self._row_by_iid]

    def _select_all_tags(self, _event):
        self.table.selection_set(self.table.get_children())
        self._on_table_select()
        return "break"

    def _edit_tags(self):
        rows = self._selection()
        if rows and all(r.package_id for r in rows):
            return TagDialog(self, rows)

    def _tags_saved(self, count):
        self._reload_rows()
        self._populate_table()
        self._update_status(f"已更新 {count} 个技能的标签")

    def _on_table_select(self, _event=None) -> None:
        rows = self._selection()
        if len(rows) == 1:
            self._selected_row = rows[0]
            self._show_detail(rows[0])
            return
        self._selected_row = None
        self._clear_detail()
        if rows:
            self._protect_actions(True)
            valid = all(r.package_id for r in rows)
            self.tag_btn.configure(text="批量编辑标签", state="normal" if valid else "disabled")
            self.menu_btn.configure(state="normal")
            count = len({r.package_id for r in rows})
            title = f"已选 {len(rows)} 项"
            if valid and count < len(rows):
                title = f"{len(rows)} 个入口 · {count} 个技能"
            self.detail_title.configure(text=title)
            note = "点击「批量编辑标签」追加、移除标签或恢复自动分类。" if valid else "请取消选择断链或未识别的入口后再编辑标签。"
            if self.current_scope == "managed":
                note = "操作 → 批量分配客户端。请选择全局技能，项目技能请单独分配。\n\n" + note
            if self.current_scope == "public":
                note = "操作 → 迁移到独立原件库。迁移后可按客户端分配。\n\n" + note
            if self._can_unbind(rows):
                note = "操作 → 批量解除入口。只删除选中的链接，保留原件和其他入口。\n\n" + note
            elif self._can_move(rows):
                note = "操作 → 批量迁移到项目。相同原件只迁移一次，关联链接一并处理。\n\n" + note
                rows = list({r.package_id: r for r in rows}.values())
            if self._can_delete_owned(self._selection()):
                note = "操作 → 批量删除独立原件。可整批归档，公共库同名原件不受影响。\n\n" + note
            self._set_text(self.info_text, note + "\n\n" + "\n".join(
                f"{r.name}  ·  {'、'.join(r.categories)}" for r in rows))
            self._set_text(self.preview_text, "")
            self.preview_title.configure(text="多选时不显示单个文件预览")

    def _update_status(self, extra: str = "") -> None:
        s = self.engine.scan.stats
        shown = len(self._filtered_rows)
        total = len(self._all_rows)
        left = (
            f"{getattr(self, 'scope_note', '')}　显示 {shown} / {total}　|　"
            f"公共库 {s.get('public_packages', 0)} · 包 {s.get('packages_total', 0)} · 入口 {s.get('entries_total', 0)} · 链接 {s.get('links', 0)} · "
            f"断链 {s.get('broken_links', 0)} · 冲突 {s.get('target_conflict', 0)} · 重名 {s.get('duplicate_name', 0)} · 同名独立 {s.get('same_name_other', 0)}"
        )
        if extra:
            left = extra + "　|　" + left
        self.status_left.configure(text=self.engine.tag_error or left)
        self.center_note.configure(text=f"{shown} 项")
        scan = self.engine.scan
        theme_txt = preferences.theme_label(self.theme_mode)
        self.status_right.configure(text=f"主题 {theme_txt} · 扫描 {scan.generated_at.replace('T', ' ')[:19]} · 耗时 {scan.scan_seconds:.2f}s")

    # ------------------------------------------------------------------
    # 详情面板
    # ------------------------------------------------------------------
    def _protect_actions(self, protected: bool) -> None:
        for button in (self.btn_bind, self.btn_unbind, self.btn_delete_owned,
                       self.btn_delete_public, self.btn_promote, self.btn_share):
            button.state(["disabled" if protected else "!disabled"])

    def _clear_detail(self) -> None:
        self._tab(0)
        self.menu_btn.configure(state="disabled")
        self._protect_actions(False)
        self.tag_btn.configure(text="编辑标签", state="disabled")
        self.detail_title.configure(text="详情")
        for w in self.detail_chips.winfo_children():
            w.destroy()
        self._set_text(self.info_text, "在左侧选择范围，在表格中选择一行查看详情。\n\n· 右键技能或打开「操作」查看可用动作。\n· 按住 Ctrl 或 Shift 多选，批量编辑标签。\n· 暂时归档的技能可在「归档与恢复」中找回。")
        self._set_text(self.preview_text, "")
        self.preview_title.configure(text="SKILL.md 只读预览")

    @staticmethod
    def _set_text(widget: tk.Text, content: str, tags: tuple[str, ...] | None = None) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", content)
        widget.configure(state="disabled")

    def _chip(self, parent: tk.Misc, text: str, severity: str = "info") -> tk.Label:
        fg, bg = SEVERITY_COLORS.get(severity, (PALETTE["info"], PALETTE["info_soft"]))
        lbl = tk.Label(parent, text=text, bg=bg, fg=fg, font=FONT_TINY, padx=8, pady=2)
        lbl.pack(side="left", padx=(0, 6))
        return lbl

    def _show_detail(self, row: Row) -> None:
        d = self.engine.detail(row)
        self.tag_btn.configure(text="编辑标签", state="normal" if row.package_id else "disabled")
        self.detail_title.configure(text=d["name"])
        for w in self.detail_chips.winfo_children():
            w.destroy()
        protected = row.kind == "protected" or d["codex_builtin"]
        self.menu_btn.configure(state="disabled" if protected else "normal")
        self._protect_actions(protected)
        self._chip(self.detail_chips, "Codex 系统内置" if d["codex_builtin"] else d["kind_label"], "info")
        self._chip(self.detail_chips, d["health_label"], d["severity"])
        if d["project_local"]:
            self._chip(self.detail_chips, "项目专属", "info")
        if protected:
            self._chip(self.detail_chips, "原件只读", "warn")

        t = self.info_text
        t.configure(state="normal")
        t.delete("1.0", "end")

        def head(title: str) -> None:
            t.insert("end", f"{title}\n", ("h",))

        def kv(label: str, value: str, tag: str = "value") -> None:
            t.insert("end", f"{label}  ", ("label",))
            t.insert("end", f"{value}\n", (tag,))

        kv("主分类", row.categories[0] + ("  ·  手动标签" if self.engine.manual_tags(row.package_id) else "  ·  自动"))
        if len(row.categories) > 1:
            kv("辅助标签", " · ".join(row.categories[1:]))
        if d["usage_text"]:
            purpose, example, source = d["usage_text"]
            head("技能用途")
            if d["same_names"]:
                t.insert("end", "存在同名独立副本，请以当前技能原文为准。\n", ("warn",))
            if d["codex_builtin"]:
                t.insert("end", purpose + "\n", ("value",))
                t.insert("end", "由 Codex 管理，SkillDock 不允许删除、移动或共享。\n", ("warn",))
            elif row.description and row.description == purpose:
                t.insert("end", purpose + "\n", ("value",))
            if not d["codex_builtin"] and purpose != row.description:
                kv("按名称匹配的参考" if row.description else "用途", purpose)
            head("使用示例")
            t.insert("end", example + "\n", ("value",))
            self.example = example
            t.insert("end", "复制示例    ", ("copy",))
            t.insert("end", source + "\n", ("muted",))


        head("项目入口" if d["project_local"] else "可见 Agent")
        for v in d["visible"]:
            t.insert("end", v["agent_name"]+"\t", ("value",))
            t.insert("end", v["mode"]+"\n", ("ok",))
        if not d["visible"] and d["project_local"]:
            for client, kind in d["project_entries"]:
                t.insert("end", client+"\t", ("value",))
                t.insert("end", kind+"\n", ("ok" if kind == "实体" else "muted",))
            if len(d["project_entries"]) > 1:
                t.insert("end", "链接共用同一原件。", ("muted",))
            t.insert("end", "请在项目中新开会话验证。\n", ("muted",))
        elif not d["visible"]:
            t.insert("end", "未发现可见客户端\n", ("muted",))
        if any("原生" in v["mode"] for v in d["visible"]):
            t.insert("end", "原生发现由客户端管理，无法单独解绑。\n", ("muted",))
        head("基本信息")
        for label, value in d["fields"]:
            kv(label, value, "err" if "只读" in value and "真实" in value else "value")
        if d["notes"]:
            for n in d["notes"]:
                t.insert("end", f"· {n}\n", ("muted",))

        if row.description and (not d["usage_text"] or row.description != purpose):
            kv("原始描述", row.description)
        if d["health_details"] or d["severity"] != "ok":
            head("健康与说明")
            sev_tag = {"error": "err", "warn": "warn", "info": "muted", "ok": "ok"}.get(d["severity"], "value")
            t.insert("end", f"状态：{d['health_label']}\n", (sev_tag,))
            if d["health_details"]:
                for item in d["health_details"]:
                    t.insert("end", f"· {item}\n", ("value" if d["severity"] in ("error", "warn") else "muted",))
        if any(a["tool_constraints"] or a["notes"] or a["future_adaptation"] or "未评估" not in a["support_label"] for a in d["adaptations"]):
            head("客户端适配")
            for a in d["adaptations"]:
                t.insert("end", f"· {a['agent_name']}：{a['support_label']}\n", ("value",))
                if a["tool_constraints"]:
                    t.insert("end", f"    工具约束：{'；'.join(a['tool_constraints'])}\n", ("muted",))
                if a["notes"]:
                    t.insert("end", f"    说明：{a['notes']}\n", ("muted",))
                if a["future_adaptation"]:
                    t.insert("end", f"    后续适配：{a['future_adaptation']}\n", ("muted",))

        if d["links"]:
            head(f"关联入口（指向该技能包 · {len(d['links'])} 个）")
            for l in d["links"][:10]:
                t.insert("end", f"· {l['scope']} / {l['name']}　{l['kind_label']} · {l['health_label']}\n", ("value" if l["severity"] in ("ok", "info") else "warn",))
                t.insert("end", f"    {l['path']}\n", ("mono",))
                t.insert("end", f"    → {l['target']}\n", ("mono",))
            if len(d["links"]) > 10:
                t.insert("end", f"    … 其余 {len(d['links']) - 10} 个入口（见左侧对应 Agent 视图）\n", ("muted",))

        if d["same_names"]:
            head("同名独立副本（不按同名合并）")
            for s in d["same_names"]:
                t.insert("end", f"· {s['owner']} / {s['name']} · {s['health_label']}\n", ("value",))
                t.insert("end", f"    {s['path']}\n", ("mono",))

        if d["usages"]:
            u = d["usages"]
            head("说明书引用")
            kv("分区", u["section"])
            kv("可见端", u["ends"])
            t.insert("end", f"来源：{u['source']}\n", ("muted",))
            t.insert("end", "说明：说明书只描述用途与调用示例，不是安装状态真值。\n", ("muted",))

        if d["references"]:
            head("文本关联（文本提及 / frontmatter 声明，非运行依赖真值）")
            for r in d["references"]:
                t.insert("end", f"· {r['skill']}　〔{r['kind_label']}〕{r['detail']}\n", ("value",))

        t.configure(state="disabled")
        t.yview_moveto(0.0)

        preview = d["preview"]
        if d["preview_truncated"]:
            preview += "\n\n…（内容过长，预览已截断）"
        self._set_text(self.preview_text, preview)
        self.preview_text.yview_moveto(0.0)
        self.preview_title.configure(text=f"SKILL.md 只读预览\n{d['preview_path'] or '（无）'}")
    # ------------------------------------------------------------------
    # 操作：预演
    # ------------------------------------------------------------------
    def _selected(self) -> Row | None:
        return self._selected_row

    def _notify(self, title: str, message: str) -> None:
        messagebox.showinfo(title, message, parent=self.root)

    def _open_plan(self, req: OperationRequest) -> None:
        try:
            plan = self.engine.plan(req)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("无法获取操作详情", f"{type(exc).__name__}: {exc}", parent=self.root)
            return
        self.open_plan_dialog(plan)

    def open_plan_dialog(self, plan: OperationPlan) -> PlanDialog:
        self.last_plan = plan
        dlg = PlanDialog(self.root, self, plan)
        self.last_plan_dialog = dlg
        return dlg

    def _can_move(self, rows):
        for row in rows:
            pkg = self.engine.scan.packages.get(row.package_id)
            if (not pkg or pkg.protected or pkg.origin not in ("public", "project")
                    or row.kind not in ("entity", "link", "native")):
                return False
        return bool(rows)

    def _to_project(self, row, project_id=None):
        rows = row if isinstance(row, list) else [row]
        if not self._can_move(rows):
            self._notify("无法迁移", "请选择公共库或项目中的普通技能，取消选择断链、保护项及客户端独立技能。")
            return
        ids = tuple(dict.fromkeys(r.package_id for r in rows))
        pkgs = [self.engine.scan.packages[pid] for pid in ids]
        sources = {p.owner_id for p in pkgs if p.origin == "project"}
        skill = pkgs[0].name if len(ids) == 1 else f"{len(ids)} 个技能"
        dlg = ProjectPickerDialog(self.root, self.engine, skill, project_id,
                                  sources=sources, selection_count=len(rows), package_count=len(ids))
        self.root.wait_window(dlg)
        if dlg.projects_changed:
            self._refresh_all(select_key=self.current_scope)
        if dlg.result:
            pid, aid = dlg.result
            self._open_plan(OperationRequest("to_project", package_ids=ids,
                                             project_id=pid, agent_id=aid))

    def show_project_skill(self, project_id, dst):
        self.category = ""
        self.set_search("")
        self.set_status_filter("all")
        self._refresh_all("project:" + project_id)
        for iid, row in self._row_by_iid.items():
            if os.path.normcase(row.path) == os.path.normcase(dst):
                self.table.selection_set(iid)
                self.table.focus(iid)
                self.table.see(iid)
                self._on_table_select()
                break

    def _act_bind(self) -> None:
        row = self._selected()
        if row is None or not row.package_id:
            self._notify("绑定到 Agent", "请先选择公共库中的实体技能（或指向公共原件的行）。")
            return
        pkg = self.engine.scan.packages.get(row.package_id)
        if pkg is None or pkg.origin != "public":
            self._notify("绑定到 Agent", "只能把公共库原件绑定到支持逐技能链接的 Agent。")
            return
        agent_id = pick_agent(self.root, self.engine.scan, "绑定到 Agent", f"选择要绑定 {pkg.name} 的客户端")
        if not agent_id:
            return
        self._open_plan(OperationRequest(op="bind", package_id=pkg.id, agent_id=agent_id))

    def _entity_entry_id(self, row: Row | None) -> str | None:
        """取得行对应的实体入口 id（总览的包行没有 entry_id，需要回溯到实体入口）。"""
        if row is None:
            return None
        if row.entry_id:
            return row.entry_id
        if not row.package_id:
            return None
        for e in self.engine.scan.entries_for_package(row.package_id):
            if e.kind == "entity":
                return e.id
        return None

    def _can_unbind(self, rows):
        return bool(rows) and all(r.kind == "link" and r.entry_id and
            getattr(self.engine.scan.packages.get(r.package_id), "origin", "") != "managed" for r in rows)

    def _act_unbind(self) -> None:
        rows = self._selection()
        if len(rows) > 1:
            if not self._can_unbind(rows):
                self._notify("批量解除入口", "请仅选择链接行。项目中可勾选「展开入口」查看链接。")
                return
            self._open_plan(OperationRequest("unbind", entry_ids=tuple(r.entry_id for r in rows)))
            return
        row = self._selected()
        if row is None or row.entry_id is None or row.kind != "link":
            self._notify("解除入口", "请先选择一个链接入口行（原生发现/实体/保护项没有可解除的链接）。")
            return
        self._open_plan(OperationRequest(op="unbind", entry_id=row.entry_id))

    def _can_delete_owned(self, rows):
        owners = set()
        for row in rows:
            pkg = self.engine.scan.packages.get(row.package_id)
            if (row.kind != "entity" or not pkg or pkg.origin not in ("agent", "project")
                    or pkg.protected or not self._entity_entry_id(row)):
                return False
            owners.add((pkg.origin, pkg.owner_id))
        return len(owners) == 1

    def _act_delete_owned(self) -> None:
        rows = self._selection()
        if len(rows) > 1:
            if not self._can_delete_owned(rows):
                self._notify("批量删除独立原件", "请只选择同一客户端或项目内的独立原件。")
                return
            ids = tuple(self._entity_entry_id(row) for row in rows)
            self._open_plan(OperationRequest("delete_owned", entry_ids=ids))
            return
        row = self._selected()
        eid = self._entity_entry_id(row)
        if row is None or eid is None or row.kind not in ("entity",):
            self._notify("删除独立原件", "请先选择一个独立实体原件（Agent 自有或项目内实体）。")
            return
        self._open_plan(OperationRequest(op="delete_owned", entry_id=eid))

    def _act_delete_public(self) -> None:
        row = self._selected()
        if row is None or not row.package_id:
            self._notify("删除公共原件", "请先选择一个公共库技能（或指向公共原件的入口行）。")
            return
        pkg = self.engine.scan.packages.get(row.package_id)
        if pkg is None or pkg.origin != "public":
            self._notify("删除公共原件", "只能删除公共库原件；独立原件请使用“删除独立原件”。")
            return
        self._open_plan(OperationRequest(op="delete_public", package_id=pkg.id))

    def _act_promote(self) -> None:
        row = self._selected()
        eid = self._entity_entry_id(row)
        if row is None or eid is None or row.kind != "entity":
            self._notify("提升到公共库", "请先选择 Agent 自有实体原件。")
            return
        self._open_plan(OperationRequest(op="promote", entry_id=eid))

    def _act_share_or_migrate(self) -> None:
        row = self._selected()
        if row is None or self._entity_entry_id(row) is None or row.kind != "entity":
            self._notify("共享 / 迁移", "请先选择 Agent 自有实体原件。")
            return
        self._start_agent_to_agent(row)

    def _start_agent_to_agent(self, row: Row) -> None:
        pkg = self.engine.scan.packages.get(row.package_id or "")
        eid = self._entity_entry_id(row)
        if pkg is None or row.kind != "entity" or pkg.origin != "agent" or eid is None:
            self._notify("共享 / 迁移", "源必须是 Agent 自有实体原件；链接入口请使用“绑定/解除”，项目技能不跨 Agent。")
            return
        source_agent = self.engine.scan.agent(pkg.owner_id)
        agent_id = pick_agent(
            self.root,
            self.engine.scan,
            "共享 / 迁移到 Agent",
            f"把 {source_agent.name if source_agent else ''} 的 {pkg.name} 共享或迁移到哪个客户端？",
            exclude_agent_id=pkg.owner_id,
        )
        if not agent_id:
            return
        target_agent = self.engine.scan.agent(agent_id)
        mode = pick_direction(self.root, pkg.name, source_agent.name if source_agent else "", target_agent.name if target_agent else agent_id)
        if not mode:
            return
        self._open_plan(OperationRequest(op=mode, entry_id=eid, agent_id=agent_id, mode=mode))

    # ------------------------------------------------------------------
    # 右键菜单
    # ------------------------------------------------------------------
    def _on_table_context(self, event) -> None:
        iid = self.table.identify_row(event.y)
        if not iid:
            return
        if iid not in self.table.selection():
            self.table.selection_set(iid)
        self.table.focus(iid)
        row = self._row_by_iid.get(iid)
        if row is None:
            return
        self._on_table_select()
        menu = self._build_row_menu(row)
        # ThemedMenu 自行管理 grab / 点击外部或 Esc 关闭，这里不要立刻 grab_release
        menu.tk_popup(event.x_root, event.y_root)

    def _build_row_menu(self, row: Row) -> ThemedMenu:
        menu = ThemedMenu(self.root)
        self._batch_options(menu, self._selection() if len(self.table.selection()) > 1 else [row])
        if len(self.table.selection()) > 1:
            rows = self._selection()
            menu.add_command(label="批量删除独立原件…", command=self._act_delete_owned,
                             state="normal" if self._can_delete_owned(rows) else "disabled")
            menu.add_command(label="批量解除入口（只删除链接）…", command=self._act_unbind,
                             state="normal" if self._can_unbind(rows) else "disabled")
            menu.add_command(label="批量迁移到项目…", command=lambda: self._to_project(self._selection()))
            menu.add_command(label="批量编辑标签…", command=self._edit_tags,
                             state="normal" if all(r.package_id for r in self._selection()) else "disabled")
            return menu
        if row.package_id:
            menu.add_command(label="编辑标签…", command=self._edit_tags)
            menu.add_separator()
        pkg = self.engine.scan.packages.get(row.package_id or "")
        eid = self._entity_entry_id(row)
        added = False
        if pkg and pkg.origin == "managed":
            pid = "" if pkg.owner_id == "library" else pkg.owner_id
            menu.add_command(label="管理客户端分配…", command=lambda: self._install(pkg.name, pid))
            return menu
        if row.kind == "link":
            menu.add_command(label="解除入口（保留原件）", command=lambda r=row: self._open_plan(OperationRequest(op="unbind", entry_id=r.entry_id)))
            added = True
        if self._can_move([row]):
            menu.add_command(label="迁移到项目…", command=lambda: self._to_project(row))
        if pkg is not None and pkg.origin == "public" and row.kind in ("entity", "link"):
            menu.add_command(label="绑定到 Agent…", command=self._act_bind)
            menu.add_command(label="删除公共原件…（列出受影响 Agent）", command=lambda p=pkg: self._open_plan(OperationRequest(op="delete_public", package_id=p.id)))
            added = True
        if row.kind == "entity" and pkg is not None and pkg.origin == "agent":
            menu.add_command(label="纳入独立原件库…", command=lambda: self._install(adopt=pkg.id))
            menu.add_command(label="提升到公共库…（原位置保留链接）", command=lambda e=eid: self._open_plan(OperationRequest(op="promote", entry_id=e)))
            menu.add_command(label="共享到其他 Agent…（不移动原件）", command=lambda r=row: self._start_agent_to_agent(r))
            menu.add_command(label="迁移到其他 Agent…（原位置保留链接）", command=lambda r=row: self._start_agent_to_agent(r))
            menu.add_command(label="删除独立原件…（先解除全部指向入口）", command=lambda e=eid: self._open_plan(OperationRequest(op="delete_owned", entry_id=e)))
            added = True
        if row.kind == "entity" and pkg is not None and pkg.origin == "project":
            menu.add_command(label="删除独立原件…（仅项目内，先解除指向入口）", command=lambda e=eid: self._open_plan(OperationRequest(op="delete_owned", entry_id=e)))
            added = True
        if row.kind == "native":
            if pkg and pkg.origin == "public":
                menu.add_command(label="绑定到其他客户端…", command=self._act_bind)
            menu.add_command(label="直接读取公共库，无法单独解绑", state="disabled")
            added = True
        if row.kind == "protected":
            menu.add_command(label="保护项：只读，不纳入可写管理", state="disabled")
            added = True
        if row.kind == "unknown":
            menu.add_command(label="未知 / 缺失项：只读，不纳入可写管理", state="disabled")
            added = True
        if added:
            menu.add_separator()
        menu.add_command(label="复制入口路径", command=lambda: self._copy(row.path))
        if row.target:
            menu.add_command(label="复制链接目标", command=lambda: self._copy(row.target))
        return menu

    def _on_nav_context(self, event) -> None:
        iid = self.nav.identify_row(event.y)
        if iid in ("public", "managed") and self.engine.guard is not None:
            menu = ThemedMenu(self.root)
            if iid == "public":
                names = [r.name for r in self.engine.rows("public") if r.kind == "entity"]
                menu.add_command(label=f"迁移全部原件到独立原件库（{len(names)}）…",
                                 command=lambda: self._batch_library("move", names))
            else:
                names = [p.name for p in self.engine.scan.packages.values()
                         if p.origin == "managed" and p.owner_id == "library"]
                menu.add_command(label=f"批量分配全局技能（{len(names)}）…",
                                 command=lambda: self._batch_library("assign", names))
            menu.add_command(label="恢复公共库整批迁移…", command=lambda: self._batch_library("restore"))
            menu.tk_popup(event.x_root, event.y_root)
            return
        if not iid or not iid.startswith("project:"):
            return
        self.nav.selection_set(iid)
        pid = iid.split(":", 1)[1]
        menu = ThemedMenu(self.root)
        menu.add_command(label="移除项目扫描根目录（不删除文件）", command=lambda p=pid: self._remove_project(p))
        menu.tk_popup(event.x_root, event.y_root)

    def _copy(self, text: str) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self._update_status(extra="已复制到剪贴板")
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # 项目添加 / 移除
    # ------------------------------------------------------------------
    def _on_add_project(self) -> None:
        root_dir = filedialog.askdirectory(parent=self.root, title="选择项目根目录（只读扫描 .agents/skills、.workbuddy/skills、.claude/skills）")
        if not root_dir:
            return
        try:
            proj = self.engine.add_project(root_dir)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("添加项目失败", str(exc), parent=self.root)
            return
        self._refresh_all(select_key=f"project:{proj.id}")
        self._update_status(extra=f"已添加项目扫描根：{proj.name}（只保存配置，未改动任何技能文件）")

    def _on_remove_project(self) -> None:
        sel = self.nav.selection()
        if not sel or not sel[0].startswith("project:"):
            self._notify("移除项目", "请先在左侧选择一个项目节点。")
            return
        self._remove_project(sel[0].split(":", 1)[1])

    def _remove_project(self, pid: str) -> None:
        proj = self.engine.scan.project(pid)
        if proj is None:
            return
        if not messagebox.askyesno("移除项目扫描根", f"从项目列表中移除“{proj.name}”？\n\n只移除扫描根配置，不删除任何文件；内置项目可再次添加/恢复。", parent=self.root):
            return
        try:
            self.engine.remove_project(pid)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("移除项目失败", str(exc), parent=self.root)
            return
        self._refresh_all(select_key="overview")
        self._update_status(extra=f"已移除项目扫描根：{proj.name}（未删除任何文件）")

    # ------------------------------------------------------------------
    # 归档与恢复
    # ------------------------------------------------------------------
    def _open_archive(self) -> None:
        self.last_archive_dialog = ArchiveDialog(self.root, self)

    def after_execution(self, _result: Any) -> None:
        self._selected_row = None
        self._refresh_all(select_key=self.current_scope)

    # ------------------------------------------------------------------
    # 拖拽（基础）：表格行拖到左侧树节点
    # ------------------------------------------------------------------
    def _on_drag_press(self, event) -> None:
        iid = self.table.identify_row(event.y)
        if not iid:
            self._drag = None
            return
        row = self._row_by_iid.get(iid)
        if row is None or row.kind == "protected" or event.state & 5 or len(self.table.selection()) > 1:
            self._drag = None
            return
        self._drag = {"iid": iid, "row": row, "x0": event.x_root, "y0": event.y_root, "active": False}

    def _on_drag_motion(self, event) -> None:
        d = self._drag
        if not d:
            return
        if not d["active"] and (abs(event.x_root - d["x0"]) > 8 or abs(event.y_root - d["y0"]) > 8):
            d["active"] = True
            self._update_status(extra="拖到左侧公共库或客户端，松开后核对操作详情。")
        if d["active"]:
            target = self._scope_under_pointer(event.x_root, event.y_root)
            if target and self.nav.exists(target):
                self.nav.selection_set(target)
                self.nav.see(target)

    def _on_drag_release(self, event) -> None:
        d = self._drag
        self._drag = None
        if not d or not d["active"]:
            return
        target = self._scope_under_pointer(event.x_root, event.y_root)
        # 恢复左侧选中到当前范围
        if self.nav.exists(self.current_scope):
            self.nav.selection_set(self.current_scope)
        if not target:
            self._update_status(extra="请拖到左侧的公共库或客户端。")
            return
        self._handle_drop(d["row"], target)

    def _scope_under_pointer(self, x_root: int, y_root: int) -> str | None:
        nav_x, nav_y = self.nav.winfo_rootx(), self.nav.winfo_rooty()
        nav_w, nav_h = self.nav.winfo_width(), self.nav.winfo_height()
        if not (nav_x <= x_root <= nav_x + nav_w and nav_y <= y_root <= nav_y + nav_h):
            return None
        iid = self.nav.identify_row(y_root - nav_y)
        if not iid or iid.startswith("sec:"):
            return None
        return iid

    def _handle_drop(self, row: Row, target_scope: str) -> None:
        pkg = self.engine.scan.packages.get(row.package_id or "")
        eid = self._entity_entry_id(row)
        if target_scope.startswith("project:"):
            if self._can_move([row]):
                self._to_project(row, target_scope.split(":", 1)[1])
            else:
                self._update_status(extra="请选择公共库或项目中的普通技能")
            return
        if target_scope == "public":
            if row.kind == "entity" and eid and pkg is not None and pkg.origin in ("agent",):
                self._open_plan(OperationRequest(op="promote", entry_id=eid))
                return
            if pkg is not None and pkg.origin == "public":
                self._update_status(extra="该行已属于公共库，无需拖入")
                return
            self._update_status(extra="只有客户端自有的技能原件可以拖到公共库。")
            return
        if target_scope.startswith("agent:"):
            agent_id = target_scope.split(":", 1)[1]
            if pkg is None:
                self._update_status(extra="该行没有可绑定的技能包（未知/缺失项只读）")
                return
            if pkg.origin == "public":
                self._open_plan(OperationRequest(op="bind", package_id=pkg.id, agent_id=agent_id))
                return
            if row.kind == "entity" and eid and pkg.origin == "agent":
                if agent_id == pkg.owner_id:
                    self._update_status(extra="源与目标是同一个 Agent")
                    return
                target_agent = self.engine.scan.agent(agent_id)
                source_agent = self.engine.scan.agent(pkg.owner_id)
                mode = pick_direction(self.root, pkg.name, source_agent.name if source_agent else "", target_agent.name if target_agent else agent_id)
                if mode:
                    self._open_plan(OperationRequest(op=mode, entry_id=eid, agent_id=agent_id, mode=mode))
                return
            if pkg.origin == "project":
                self._update_status(extra="项目技能不跨 Agent 共享/迁移（项目边界）")
                return
            self._update_status(extra="该行不支持拖到 Agent 节点（链接请使用右键解除/绑定）")
            return
        self._update_status(extra="该节点没有对应的拖拽操作；请使用右键菜单或详情区的「操作」")


def enable_dpi_awareness() -> None:
    """让 Tk 以物理像素工作，避免高 DPI 缩放下窗口被屏幕裁切。"""
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def launch(cfg: AppConfig, theme: str | None = None) -> int:
    enable_dpi_awareness()
    root = tk.Tk()
    engine = Engine(cfg, manage=not cfg.is_sandbox)
    app = SkillDockApp(root, engine, theme=theme)
    root._skilldock_app = app  # 保留引用，便于调试/截图脚本
    root.mainloop()
    return 0
