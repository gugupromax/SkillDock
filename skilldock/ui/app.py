"""SkillDock 桌面主窗口（tkinter/ttk）。

界面只通过 Engine 读取扫描结果与生成计划；不直接操作文件系统。
真实环境所有变更控件只生成预演计划；执行按钮禁用且 Engine/Executor 双重拒绝。
"""
from __future__ import annotations

import copy
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any

from ..config import AppConfig
from ..domain.models import OperationPlan, OperationRequest, Row
from ..engine import Engine
from . import preferences
from .dialogs import ArchiveDialog, PlanDialog, pick_agent, pick_direction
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
    get_theme,
    set_theme,
)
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
    ("name", "名称", 138, "w"),
    ("purpose", "中文用途 / 原描述", 212, "w"),
    ("kind", "类型", 66, "center"),
    ("source", "来源", 112, "w"),
    ("visible", "可见 Agent", 142, "w"),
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

        # 主题偏好：显式参数（--theme）> 已保存偏好 > 默认浅色
        self.preferences_path = preferences_path or preferences.preferences_path(engine)
        initial = preferences.resolve_initial_theme(self.preferences_path, theme)
        set_theme(initial)
        self.theme_mode = get_theme()
        if theme is not None and preferences.normalize_theme(theme) is not None:
            try:
                preferences.save_theme_preference(self.preferences_path, self.theme_mode)
            except Exception:
                pass

        root.title("SkillDock · 跨 Agent 技能管理器")
        root.geometry("1500x880")
        root.minsize(1200, 720)
        self._build_all()
        self._refresh_all(select_key="overview")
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
        self.container = tk.Frame(self.root, bg=p["bg"])
        self.container.pack(fill="both", expand=True)
        self._build_header()
        self._build_toolbar()
        self._build_main()
        self._build_statusbar()

    # ------------------------------------------------------------------
    # 布局构建
    # ------------------------------------------------------------------
    def _build_header(self) -> None:
        p = PALETTE
        header = tk.Frame(self.container, bg=p["header_bg"], height=64)
        header.pack(fill="x")
        header.pack_propagate(False)
        left = tk.Frame(header, bg=p["header_bg"])
        left.pack(side="left", padx=(18, 0), pady=8)
        tk.Label(left, text="SkillDock", bg=p["header_bg"], fg=p["header_fg"], font=FONT_TITLE).pack(side="left")
        tk.Label(left, text="  跨 Agent 技能管理器 · 文件管理器式盘点与预演", bg=p["header_bg"], fg=p["header_sub"], font=FONT_SMALL).pack(side="left", pady=(8, 0))

        right = tk.Frame(header, bg=p["header_bg"])
        right.pack(side="right", padx=(0, 18), pady=8)
        is_sb = self.engine.is_sandbox
        badge_bg = p["mode_sandbox_bg"] if is_sb else p["mode_real_bg"]
        badge_fg = p["mode_sandbox_fg"] if is_sb else p["mode_real_fg"]
        mode_text = "模拟沙箱 · 可在沙箱内执行" if is_sb else "真实环境 · 只读预演"
        tk.Label(right, text=mode_text, bg=badge_bg, fg=badge_fg, font=FONT_SMALL, padx=10, pady=4).pack(side="right", padx=(8, 0))
        self.theme_btn = tk.Button(
            right,
            text=preferences.toggle_button_text(self.theme_mode),
            command=self.toggle_theme,
            bg=p["header_btn_bg"],
            fg=p["header_btn_fg"],
            activebackground=p["header_btn_hover"],
            activeforeground=p["header_btn_fg"],
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=FONT_SMALL,
            padx=10,
            pady=3,
            cursor="hand2",
        )
        self.theme_btn.pack(side="right", padx=(0, 8))
        root_text = self.engine.cfg.sim_root if is_sb else self.engine.cfg.home
        tk.Label(right, text=f"扫描根 {root_text}", bg=p["header_bg"], fg=p["header_sub"], font=FONT_TINY).pack(side="right", padx=(0, 8))
        # 深色模式下为顶栏加一条低饱和青绿分隔线；浅色模式下与顶栏同色（视觉不可见）
        tk.Frame(self.container, bg=p["header_line"], height=2).pack(fill="x")

    def _build_toolbar(self) -> None:
        p = PALETTE
        bar = tk.Frame(self.container, bg=p["panel"], height=48)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        tk.Frame(bar, bg=p["panel"], width=12).pack(side="left")

        self.search_entry = SearchEntry(
            bar,
            "搜索名称 / 用途 / 路径…",
            self._on_search_change,
            width=24,
            relief="flat",
            bg=p["input_bg"],
            fg=p["input_fg"],
            insertbackground=p["input_fg"],
            selectbackground=p["select_bg"],
            selectforeground=p["select_fg"],
            font=FONT_SMALL,
            highlightthickness=1,
            highlightbackground=p["input_border"],
            highlightcolor=p["input_focus"],
        )
        self.search_entry.pack(side="left", ipady=5, padx=(4, 10))

        current_label = next((lbl for lbl, code in STATUS_OPTIONS if code == self.status_filter), STATUS_OPTIONS[0][0])
        self.status_var = tk.StringVar(value=current_label)
        self.status_combo = ttk.Combobox(bar, textvariable=self.status_var, values=[x[0] for x in STATUS_OPTIONS], state="readonly", width=10, font=FONT_SMALL)
        self.status_combo.pack(side="left", padx=(0, 10), ipady=2)
        self.status_combo.bind("<<ComboboxSelected>>", self._on_status_selected)

        tk.Frame(bar, bg=p["border"], width=1, height=26).pack(side="left", padx=(2, 10))

        def btn(text: str, command, width: int | None = None) -> ttk.Button:
            b = ttk.Button(bar, text=text, command=command, width=width)
            b.pack(side="left", padx=3)
            return b

        self.btn_bind = btn("绑定到 Agent…", self._act_bind)
        self.btn_unbind = btn("解除入口", self._act_unbind)
        self.btn_delete_owned = btn("删除独立…", self._act_delete_owned)
        self.btn_delete_public = btn("删除公共…", self._act_delete_public)
        self.btn_promote = btn("提升到公共库…", self._act_promote)
        self.btn_share = btn("共享/迁移…", self._act_share_or_migrate)

        self.btn_archive = ttk.Button(bar, text="归档与恢复", command=self._open_archive)
        self.btn_archive.pack(side="right", padx=(4, 10))
        self.btn_refresh = ttk.Button(bar, text="刷新 F5", command=self._on_refresh)
        self.btn_refresh.pack(side="right", padx=4)

        tk.Frame(self.container, bg=p["border"], height=1).pack(fill="x")

    def _build_main(self) -> None:
        p = PALETTE
        self.paned = ttk.Panedwindow(self.container, orient="horizontal")
        self.paned.pack(fill="both", expand=True, padx=10, pady=(8, 6))

        # ---- 左栏：树 ----
        left = tk.Frame(self.paned, bg=p["panel"], highlightbackground=p["border"], highlightthickness=1)
        self.paned.add(left, weight=0)
        lhead = tk.Frame(left, bg=p["panel"])
        lhead.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(lhead, text="导航", bg=p["panel"], fg=p["text"], font=FONT_SECTION).pack(side="left")
        tk.Label(lhead, text="公共库 / Agent / 项目", bg=p["panel"], fg=p["subtle"], font=FONT_TINY).pack(side="right")
        tree_wrap = tk.Frame(left, bg=p["panel"])
        tree_wrap.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        self.nav = ttk.Treeview(tree_wrap, show="tree", selectmode="browse")
        self.nav.column("#0", width=240, minwidth=180, stretch=True)
        nav_vs = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.nav.yview)
        self.nav.configure(yscrollcommand=nav_vs.set)
        self.nav.pack(side="left", fill="both", expand=True)
        nav_vs.pack(side="right", fill="y")
        self.nav.tag_configure("section", font=FONT_BOLD, foreground=p["muted"])
        self.nav.tag_configure("warn", foreground=p["warn"])
        self.nav.tag_configure("error", foreground=p["danger"])
        self.nav.bind("<<TreeviewSelect>>", self._on_nav_select)
        self.nav.bind("<Button-3>", self._on_nav_context)
        lfoot = tk.Frame(left, bg=p["panel"])
        lfoot.pack(fill="x", padx=8, pady=(2, 8))
        ttk.Button(lfoot, text="添加项目…", command=self._on_add_project).pack(side="left", padx=(0, 4))
        ttk.Button(lfoot, text="移除项目", command=self._on_remove_project).pack(side="left")

        # ---- 中栏：表格 ----
        center = tk.Frame(self.paned, bg=p["panel"], highlightbackground=p["border"], highlightthickness=1)
        self.paned.add(center, weight=1)
        chead = tk.Frame(center, bg=p["panel"])
        chead.pack(fill="x", padx=12, pady=(10, 4))
        self.center_title = tk.Label(chead, text="总览", bg=p["panel"], fg=p["text"], font=FONT_SECTION)
        self.center_title.pack(side="left")
        self.center_note = tk.Label(chead, text="", bg=p["panel"], fg=p["muted"], font=FONT_TINY)
        self.center_note.pack(side="left", padx=(10, 0))
        table_wrap = tk.Frame(center, bg=p["panel"])
        table_wrap.pack(fill="both", expand=True, padx=2, pady=(0, 4))
        self.table = ttk.Treeview(table_wrap, columns=[c[0] for c in TABLE_COLUMNS], show="headings", selectmode="browse")
        for cid, text, width, anchor in TABLE_COLUMNS:
            self.table.heading(cid, text=text, command=lambda c=cid: self._on_heading_click(c))
            self.table.column(cid, width=width, minwidth=60, anchor=anchor, stretch=(cid == "purpose"))
        vs = ttk.Scrollbar(table_wrap, orient="vertical", command=self.table.yview)
        hs = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.table.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        table_wrap.rowconfigure(0, weight=1)
        table_wrap.columnconfigure(0, weight=1)
        self.table.tag_configure("sev_error", foreground=p["danger"])
        self.table.tag_configure("sev_warn", foreground=p["warn"])
        self.table.tag_configure("sev_info", foreground=p["muted"])
        self.table.tag_configure("sev_ok", foreground=p["text"])
        self.table.tag_configure("odd", background=p["row_odd"])
        self.table.tag_configure("even", background=p["row_even"])
        self.table.bind("<<TreeviewSelect>>", self._on_table_select)
        self.table.bind("<Button-3>", self._on_table_context)
        self.table.bind("<ButtonPress-1>", self._on_drag_press, add="+")
        self.table.bind("<B1-Motion>", self._on_drag_motion, add="+")
        self.table.bind("<ButtonRelease-1>", self._on_drag_release, add="+")
        self.empty_label = tk.Label(center, text="", bg=p["panel"], fg=p["subtle"], font=FONT_SMALL)
        self.empty_label.pack(pady=(0, 6))

        # ---- 右栏：详情 ----
        right = tk.Frame(self.paned, bg=p["panel"], highlightbackground=p["border"], highlightthickness=1)
        self.paned.add(right, weight=0)
        rhead = tk.Frame(right, bg=p["panel"])
        rhead.pack(fill="x", padx=14, pady=(10, 2))
        self.detail_title = tk.Label(rhead, text="详情", bg=p["panel"], fg=p["text"], font=FONT_DETAIL_TITLE, anchor="w")
        self.detail_title.pack(side="left")
        self.detail_chips = tk.Frame(right, bg=p["panel"])
        self.detail_chips.pack(fill="x", padx=14, pady=(2, 6))
        self.detail_paned = ttk.Panedwindow(right, orient="vertical")
        self.detail_paned.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        info_wrap = tk.Frame(self.detail_paned, bg=p["panel"])
        self.detail_paned.add(info_wrap, weight=3)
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
        self.info_text.tag_configure("h", font=FONT_BOLD, foreground=p["heading"], spacing1=8, spacing3=3)
        self.info_text.tag_configure("label", foreground=p["muted"])
        self.info_text.tag_configure("value", foreground=p["text"])
        self.info_text.tag_configure("mono", foreground=p["muted"], font=FONT_MONO)
        self.info_text.tag_configure("muted", foreground=p["muted"])
        self.info_text.tag_configure("err", foreground=p["danger"])
        self.info_text.tag_configure("warn", foreground=p["warn"])
        self.info_text.tag_configure("ok", foreground=p["ok"])

        prev_wrap = tk.Frame(self.detail_paned, bg=p["panel"])
        self.detail_paned.add(prev_wrap, weight=2)
        self.preview_title = tk.Label(prev_wrap, text="SKILL.md 只读预览", bg=p["panel"], fg=p["muted"], font=FONT_TINY, anchor="w")
        self.preview_title.pack(fill="x", padx=4, pady=(4, 2))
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

    def _build_statusbar(self) -> None:
        p = PALETTE
        tk.Frame(self.container, bg=p["border"], height=1).pack(fill="x")
        bar = tk.Frame(self.container, bg=p["panel_alt"], height=28)
        bar.pack(fill="x")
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
            left_w = 258
            right_w = 414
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

    def _on_refresh(self) -> None:
        self.engine.refresh()
        self._refresh_all(select_key=self.current_scope)

    def _refresh_tree(self) -> None:
        scopes = self.engine.scopes()
        self._scope_meta = {}
        self.nav.delete(*self.nav.get_children())
        for s in scopes:
            self._scope_meta[s.key] = {"label": s.label, "kind": s.kind, "note": s.note or ""}
        # 总览
        ov = next((s for s in scopes if s.key == "overview"), None)
        if ov:
            self.nav.insert("", "end", iid="overview", text=ov.label)
        # 公共库
        pub = next((s for s in scopes if s.key == "public"), None)
        if pub:
            self.nav.insert("", "end", iid="public", text=pub.label, tags=("error",) if pub.status == "error" else ())
        # 按 Agent
        agents = [s for s in scopes if s.kind == "agent"]
        self.nav.insert("", "end", iid="sec:agents", text="按 Agent", open=True, tags=("section",))
        short_note = {"absent": "未创建", "needs_verification": "待核实", "empty": "空目录"}
        for s in agents:
            agent_id = s.key.split(":", 1)[1]
            info = self.engine.scan.agent(agent_id)
            text = s.label
            if info and info.status in short_note:
                note = short_note[info.status]
                if info.status == "absent" and info.discovery == "native_public":
                    note = "无自有目录"
                text = f"{s.label} · {note}"
            tags = ("warn",) if s.status == "warn" else ()
            self.nav.insert("sec:agents", "end", iid=s.key, text=text, tags=tags)
        # 项目
        project_scopes = [s for s in scopes if s.kind == "project"]
        self.nav.insert("", "end", iid="sec:projects", text="项目（可添加 / 移除）", open=True, tags=("section",))
        for s in project_scopes:
            tags = ("warn",) if s.status == "warn" else ()
            self.nav.insert("sec:projects", "end", iid=s.key, text=s.label, tags=tags)
        # 保护项
        prot = next((s for s in scopes if s.key == "protected"), None)
        if prot:
            self.nav.insert("", "end", iid="protected", text=prot.label)

    def _on_nav_select(self, _event=None) -> None:
        sel = self.nav.selection()
        if not sel:
            return
        key = sel[0]
        if key.startswith("sec:"):
            return
        if key != self.current_scope:
            self.select_scope(key)

    def select_scope(self, key: str) -> None:
        if key not in self._scope_meta and key != "overview":
            key = "overview"
        self.current_scope = key
        self._all_rows = self.engine.rows(key)
        meta = self._scope_meta.get(key, {"label": "总览", "note": ""})
        self.center_title.configure(text=meta["label"].split("（")[0] if "（" in meta["label"] else meta["label"])
        note = meta.get("note") or ""
        if key.startswith("agent:"):
            info = self.engine.scan.agent(key.split(":", 1)[1])
            if info:
                note = f"{info.status_label} · {info.dir_exists and '目录存在' or '目录不存在'} · 可见/自有入口 {info.entry_count}"
        self.center_note.configure(text=note)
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
            "purpose": lambda r: (r.purpose.casefold(), r.name.casefold()),
            "kind": lambda r: (r.kind_label, r.name.casefold()),
            "source": lambda r: (r.source.casefold(), r.name.casefold()),
            "visible": lambda r: (r.visible.casefold(), r.name.casefold()),
            "health": lambda r: (r.severity, r.health_label, r.name.casefold()),
        }
        fn = keymap.get(self.sort_column, keymap["name"])
        return sorted(rows, key=fn, reverse=self.sort_reverse)

    def _populate_table(self) -> None:
        rows = self.engine.filter_rows(self._all_rows, self.search_query, self.status_filter)
        self._filtered_rows = self._sort_rows(rows)
        self.table.delete(*self.table.get_children())
        self._row_by_iid = {}
        for idx, row in enumerate(self._filtered_rows):
            iid = f"r{idx}"
            self._row_by_iid[iid] = row
            tags = [f"sev_{row.severity}", "odd" if idx % 2 else "even"]
            self.table.insert("", "end", iid=iid, values=(row.name, row.purpose, row.kind_label, row.source, row.visible, row.health_label), tags=tags)
        if not self._filtered_rows:
            self.empty_label.configure(text="没有匹配的记录。可清空搜索或切换状态筛选（Esc 清空搜索）。" if (self.search_query or self.status_filter != "all") else "该范围下没有入口。")
        else:
            self.empty_label.configure(text="")
        self._update_status()
        # 保持或清空详情
        if self._filtered_rows:
            # 优先保持原选中行
            selected_key = self._selected_row.key if self._selected_row else None
            for iid, row in self._row_by_iid.items():
                if row.key == selected_key:
                    self.table.selection_set(iid)
                    self.table.focus(iid)
                    self.table.see(iid)
                    self._show_detail(row)
                    return
            self._selected_row = None
            self._clear_detail()
        else:
            self._selected_row = None
            self._clear_detail()

    def _on_table_select(self, _event=None) -> None:
        sel = self.table.selection()
        if not sel:
            return
        row = self._row_by_iid.get(sel[0])
        if row is not None:
            self._selected_row = row
            self._show_detail(row)

    def _update_status(self, extra: str = "") -> None:
        s = self.engine.scan.stats
        shown = len(self._filtered_rows)
        total = len(self._all_rows)
        left = (
            f"当前视图：{self._scope_meta.get(self.current_scope, {}).get('label', '')} · 显示 {shown}/{total}　|　"
            f"公共库 {s.get('public_packages', 0)} · 包 {s.get('packages_total', 0)} · 入口 {s.get('entries_total', 0)} · 链接 {s.get('links', 0)} · "
            f"断链 {s.get('broken_links', 0)} · 冲突 {s.get('target_conflict', 0)} · 重名 {s.get('duplicate_name', 0)} · 同名独立 {s.get('same_name_other', 0)}"
        )
        if extra:
            left = extra + "　|　" + left
        self.status_left.configure(text=left)
        scan = self.engine.scan
        mode = "模拟沙箱（可执行，可回滚）" if self.engine.is_sandbox else "真实环境只读（强制禁用写入）"
        theme_txt = preferences.theme_label(self.theme_mode)
        self.status_right.configure(text=f"主题 {theme_txt} · {mode} · 扫描 {scan.generated_at.replace('T', ' ')[:19]} · 耗时 {scan.scan_seconds:.2f}s")

    # ------------------------------------------------------------------
    # 详情面板
    # ------------------------------------------------------------------
    def _clear_detail(self) -> None:
        self.detail_title.configure(text="详情")
        for w in self.detail_chips.winfo_children():
            w.destroy()
        self._set_text(self.info_text, "在左侧选择范围，在表格中选择一行查看详情。\n\n· 右键表格行或使用工具栏按钮生成操作预演。\n· 真实环境只读：只生成计划，不执行写入。\n· 可用 --sim-root sandbox/demo 启动模拟沙箱演练。")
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
        self.detail_title.configure(text=d["name"])
        for w in self.detail_chips.winfo_children():
            w.destroy()
        self._chip(self.detail_chips, d["kind_label"], "info")
        self._chip(self.detail_chips, d["health_label"], d["severity"])
        self._chip(self.detail_chips, "模拟沙箱" if self.engine.is_sandbox else "真实环境只读", "ok" if self.engine.is_sandbox else "warn")

        t = self.info_text
        t.configure(state="normal")
        t.delete("1.0", "end")

        def head(title: str) -> None:
            t.insert("end", f"── {title} ──\n", ("h",))

        def kv(label: str, value: str, tag: str = "value") -> None:
            t.insert("end", f"{label}  ", ("label",))
            t.insert("end", f"{value}\n", (tag,))

        head("基本信息")
        for label, value in d["fields"]:
            kv(label, value, "err" if "只读" in value and "真实" in value else "value")
        if d["notes"]:
            for n in d["notes"]:
                t.insert("end", f"· {n}\n", ("muted",))

        head("健康与说明")
        sev_tag = {"error": "err", "warn": "warn", "info": "muted", "ok": "ok"}.get(d["severity"], "value")
        t.insert("end", f"状态：{d['health_label']}\n", (sev_tag,))
        if d["health_details"]:
            for item in d["health_details"]:
                t.insert("end", f"· {item}\n", ("value" if d["severity"] in ("error", "warn") else "muted",))
        else:
            t.insert("end", "· 未发现异常。\n", ("muted",))

        if d["visible"]:
            head("可见 Agent（逻辑可见性）")
            for v in d["visible"]:
                t.insert("end", f"· {v['agent_name']} —— {v['mode']}\n", ("value",))
            t.insert("end", "原生发现为逻辑可见，不是逐技能链接；不支持伪造单独解绑开关。\n", ("muted",))

        if d["adaptations"]:
            head("适配元数据（预留：skillId × agentId）")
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
            head("已知用途与引用（Codex 使用说明书，仅参考）")
            kv("分区", u["section"])
            kv("可见端", u["ends"])
            t.insert("end", "适合做什么  ", ("label",))
            t.insert("end", f"{u['suitable']}\n", ("value",))
            t.insert("end", "示例  ", ("label",))
            t.insert("end", f"{u['example']}\n", ("value",))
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
        self.preview_title.configure(text=f"SKILL.md 只读预览 · {d['preview_path'] or '（无）'}")
        # 调整右侧垂直分栏
        try:
            self.detail_paned.sashpos(0, 400)
        except tk.TclError:
            pass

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
            messagebox.showerror("无法生成计划", f"{type(exc).__name__}: {exc}", parent=self.root)
            return
        self.open_plan_dialog(plan)

    def open_plan_dialog(self, plan: OperationPlan) -> PlanDialog:
        self.last_plan = plan
        dlg = PlanDialog(self.root, self, plan)
        self.last_plan_dialog = dlg
        return dlg

    def _act_bind(self) -> None:
        row = self._selected()
        if row is None or not row.package_id:
            self._notify("绑定到 Agent", "请先选择公共库中的实体技能（或指向公共原件的行）。")
            return
        pkg = self.engine.scan.packages.get(row.package_id)
        if pkg is None or pkg.origin != "public":
            self._notify("绑定到 Agent", "只能把公共库原件绑定到支持逐技能链接的 Agent。")
            return
        agent_id = pick_agent(self.root, self.engine.scan, "绑定到 Agent", f"把公共原件 {pkg.name} 绑定到哪个 Agent？（将创建 Junction，不复制文件）")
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

    def _act_unbind(self) -> None:
        row = self._selected()
        if row is None or row.entry_id is None or row.kind != "link":
            self._notify("解除入口", "请先选择一个链接入口行（原生发现/实体/保护项没有可解除的链接）。")
            return
        self._open_plan(OperationRequest(op="unbind", entry_id=row.entry_id))

    def _act_delete_owned(self) -> None:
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
            f"把 {source_agent.name if source_agent else ''} 的 {pkg.name} 给哪个 Agent？",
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
        self.table.selection_set(iid)
        self.table.focus(iid)
        row = self._row_by_iid.get(iid)
        if row is None:
            return
        self._selected_row = row
        self._show_detail(row)
        menu = self._build_row_menu(row)
        # ThemedMenu 自行管理 grab / 点击外部或 Esc 关闭，这里不要立刻 grab_release
        menu.tk_popup(event.x_root, event.y_root)

    def _build_row_menu(self, row: Row) -> ThemedMenu:
        menu = ThemedMenu(self.root)
        pkg = self.engine.scan.packages.get(row.package_id or "")
        eid = self._entity_entry_id(row)
        added = False
        if row.kind == "link":
            menu.add_command(label="解除入口（只移动链接，不删目标）", command=lambda r=row: self._open_plan(OperationRequest(op="unbind", entry_id=r.entry_id)))
            added = True
        if pkg is not None and pkg.origin == "public" and row.kind in ("entity", "link"):
            menu.add_command(label=f"绑定到 Agent…（预演：为 {pkg.name} 创建 Junction）", command=self._act_bind)
            menu.add_command(label="删除公共原件…（列出受影响 Agent）", command=lambda p=pkg: self._open_plan(OperationRequest(op="delete_public", package_id=p.id)))
            added = True
        if row.kind == "entity" and pkg is not None and pkg.origin == "agent":
            menu.add_command(label="提升到公共库…（复制 + 校验哈希 + 回填链接）", command=lambda e=eid: self._open_plan(OperationRequest(op="promote", entry_id=e)))
            menu.add_command(label="共享到其他 Agent…（不移动原件）", command=lambda r=row: self._start_agent_to_agent(r))
            menu.add_command(label="迁移到其他 Agent…（移动原件 + 回填）", command=lambda r=row: self._start_agent_to_agent(r))
            menu.add_command(label="删除独立原件…（先解除全部指向入口）", command=lambda e=eid: self._open_plan(OperationRequest(op="delete_owned", entry_id=e)))
            added = True
        if row.kind == "entity" and pkg is not None and pkg.origin == "project":
            menu.add_command(label="删除独立原件…（仅项目内，先解除指向入口）", command=lambda e=eid: self._open_plan(OperationRequest(op="delete_owned", entry_id=e)))
            added = True
        if row.kind == "native":
            menu.add_command(label="原生发现：仅逻辑可见，不支持逐技能解绑", state="disabled")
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
        if row is None:
            self._drag = None
            return
        self._drag = {"iid": iid, "row": row, "x0": event.x_root, "y0": event.y_root, "active": False}

    def _on_drag_motion(self, event) -> None:
        d = self._drag
        if not d:
            return
        if not d["active"] and (abs(event.x_root - d["x0"]) > 8 or abs(event.y_root - d["y0"]) > 8):
            d["active"] = True
            self._update_status(extra="正在拖拽：松开到左侧“公共库 / 某 Agent”节点以生成操作预演（也可使用右键菜单）")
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
            self._update_status(extra="拖拽未落在有效目标上，未生成计划")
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
        if target_scope == "public":
            if row.kind == "entity" and eid and pkg is not None and pkg.origin in ("agent",):
                self._open_plan(OperationRequest(op="promote", entry_id=eid))
                return
            if pkg is not None and pkg.origin == "public":
                self._update_status(extra="该行已属于公共库，无需拖入")
                return
            self._update_status(extra="只有 Agent 自有实体可以拖到“公共库”进行提升预演（项目技能保持在项目内）")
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
        self._update_status(extra="该节点没有对应的拖拽操作；请使用右键菜单或工具栏按钮")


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
    engine = Engine(cfg)
    app = SkillDockApp(root, engine, theme=theme)
    root._skilldock_app = app  # 保留引用，便于调试/截图脚本
    root.mainloop()
    return 0
