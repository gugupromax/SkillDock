"""对话框：操作预演计划、归档与恢复、Agent 选择、共享/迁移选择。"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from ..domain.models import ArchiveRecord, OperationPlan, ScanResult
from .theme import FONT_BOLD, FONT_DETAIL_TITLE, FONT_MONO, FONT_SECTION, FONT_SMALL, FONT_TINY, PALETTE, SEVERITY_COLORS


def _center(win: tk.Toplevel, parent: tk.Misc, width: int, height: int) -> None:
    win.update_idletasks()
    try:
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        x = px + max(20, (pw - width) // 2)
        y = py + max(20, (ph - height) // 3)
    except tk.TclError:
        x = y = 120
    win.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")


class BaseDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, title: str, width: int, height: int):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=PALETTE["bg"])
        self.resizable(True, True)
        self.minsize(min(width, 560), min(height, 420))
        self.transient(parent.winfo_toplevel())
        _center(self, parent.winfo_toplevel(), width, height)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.result: Any = None

    def close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class PlanDialog(BaseDialog):
    """操作预演对话框：展示步骤、冲突、受影响入口；仅模拟沙箱可执行。"""

    def __init__(self, parent: tk.Misc, app: Any, plan: OperationPlan):
        super().__init__(parent, f"操作预演 · {plan.title}", 840, 740)
        self.app = app
        self.plan = plan
        self.exec_btn: ttk.Button | None = None
        self._build()
        self.grab_set()
        self.lift()
        self.focus_force()

    def _build(self) -> None:
        p = self.plan
        pcol = PALETTE
        # 头部
        header = tk.Frame(self, bg=pcol["panel"], padx=18, pady=14)
        header.pack(fill="x")
        top = tk.Frame(header, bg=pcol["panel"])
        top.pack(fill="x")
        tk.Label(top, text=p.title, bg=pcol["panel"], fg=pcol["text"], font=FONT_DETAIL_TITLE, anchor="w").pack(side="left")
        is_sandbox = p.environment == "sandbox"
        badge_bg = pcol["ok_soft"] if is_sandbox else pcol["warn_soft"]
        badge_fg = pcol["ok"] if is_sandbox else pcol["warn"]
        badge_text = "模拟沙箱 · 可执行" if is_sandbox else "真实环境 · 仅预演"
        tk.Label(top, text=badge_text, bg=badge_bg, fg=badge_fg, font=FONT_TINY, padx=8, pady=3).pack(side="right")
        meta = f"操作：{p.op}　事务：{p.txn_id}　计划：{p.plan_id}"
        tk.Label(header, text=meta, bg=pcol["panel"], fg=pcol["muted"], font=FONT_TINY, anchor="w").pack(fill="x", pady=(4, 0))
        tk.Label(header, text=p.summary, bg=pcol["panel"], fg=pcol["text"], font=FONT_SMALL, anchor="w", justify="left", wraplength=790).pack(fill="x", pady=(8, 0))

        footer = tk.Frame(self, bg=pcol["panel"], padx=18, pady=12)
        footer.pack(side="bottom", fill="x")
        body = tk.Frame(self, bg=pcol["bg"], padx=14, pady=10)
        body.pack(fill="both", expand=True)

        # 冲突与提示
        conf_frame = tk.Frame(body, bg=pcol["panel"], highlightbackground=pcol["border"], highlightthickness=1)
        conf_frame.pack(fill="x", pady=(0, 8))
        tk.Label(conf_frame, text="冲突与提示", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x", padx=12, pady=(8, 2))
        sev_label = {"block": "阻塞", "warn": "警告", "info": "提示"}
        if not p.conflicts:
            tk.Label(conf_frame, text="无冲突，步骤可执行。", bg=pcol["panel"], fg=pcol["ok"], font=FONT_SMALL, anchor="w").pack(fill="x", padx=12, pady=(0, 8))
        else:
            for c in p.conflicts:
                row = tk.Frame(conf_frame, bg=pcol["panel"])
                row.pack(fill="x", padx=12, pady=2)
                chip_bg = {"block": pcol["danger_soft"], "warn": pcol["warn_soft"], "info": pcol["info_soft"]}.get(c.severity, pcol["info_soft"])
                chip_fg = {"block": pcol["danger"], "warn": pcol["warn"], "info": pcol["info"]}.get(c.severity, pcol["info"])
                tk.Label(row, text=sev_label.get(c.severity, c.severity), bg=chip_bg, fg=chip_fg, font=FONT_TINY, padx=6, pady=1, width=4).pack(side="left", anchor="n")
                tk.Label(row, text=c.message, bg=pcol["panel"], fg=pcol["text"], font=FONT_SMALL, anchor="w", justify="left", wraplength=710).pack(side="left", padx=(8, 0))
            tk.Frame(conf_frame, bg=pcol["panel"], height=6).pack(fill="x")

        # 步骤与受影响项（左右分栏）
        mid = tk.Frame(body, bg=pcol["bg"])
        mid.pack(fill="both", expand=True)
        mid.columnconfigure(0, weight=3)
        mid.columnconfigure(1, weight=2)
        mid.rowconfigure(0, weight=1)

        steps_frame = tk.Frame(mid, bg=pcol["panel"], highlightbackground=pcol["border"], highlightthickness=1)
        steps_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(steps_frame, text=f"执行步骤（{len(p.steps)} 步）", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x", padx=12, pady=(8, 2))
        steps_text = tk.Text(steps_frame, bg=pcol["panel"], fg=pcol["text"], font=FONT_SMALL, relief="flat", wrap="char", padx=10, pady=4, height=11, highlightthickness=0, state="normal", selectbackground=pcol["select_bg"], selectforeground=pcol["select_fg"])
        steps_vs = ttk.Scrollbar(steps_frame, orient="vertical", command=steps_text.yview)
        steps_text.configure(yscrollcommand=steps_vs.set)
        steps_vs.pack(side="right", fill="y", pady=(0, 8))
        steps_text.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=(0, 8))
        if p.steps:
            for s in p.steps:
                steps_text.insert("end", f"{s.index + 1}. {s.description}\n")
                steps_text.insert("end", f"    [{s.action}]\n", ("mono",))
        else:
            steps_text.insert("end", "（无可执行步骤）\n", ("muted",))
        steps_text.tag_configure("mono", foreground=pcol["muted"], font=FONT_MONO)
        steps_text.tag_configure("muted", foreground=pcol["muted"])
        steps_text.configure(state="disabled")

        aff_frame = tk.Frame(mid, bg=pcol["panel"], highlightbackground=pcol["border"], highlightthickness=1)
        aff_frame.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        tk.Label(aff_frame, text="受影响入口 / Agent", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x", padx=12, pady=(8, 2))
        aff_text = tk.Text(aff_frame, bg=pcol["panel"], fg=pcol["text"], font=FONT_SMALL, relief="flat", wrap="char", padx=10, pady=4, height=11, highlightthickness=0, state="normal", selectbackground=pcol["select_bg"], selectforeground=pcol["select_fg"])
        aff_vs = ttk.Scrollbar(aff_frame, orient="vertical", command=aff_text.yview)
        aff_text.configure(yscrollcommand=aff_vs.set)
        aff_vs.pack(side="right", fill="y", pady=(0, 8))
        aff_text.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=(0, 8))
        if not p.affected_entries and not p.affected_agents:
            aff_text.insert("end", "（无）\n", ("muted",))
        for e in p.affected_entries:
            aff_text.insert("end", f"- {e.get('scope', '')} / {e.get('name', '')}\n")
            aff_text.insert("end", f"  {e.get('action', '')}\n", ("muted",))
            if e.get("path"):
                aff_text.insert("end", f"  {e['path']}\n", ("mono",))
            if e.get("target"):
                aff_text.insert("end", f"  → {e['target']}\n", ("mono",))
        if p.affected_agents:
            aff_text.insert("end", "\n受影响 Agent：\n", ("section",))
            for a in p.affected_agents:
                aff_text.insert("end", f"- {a.get('agent_name', '')}：{a.get('action', '')}\n")
        aff_text.tag_configure("mono", foreground=pcol["muted"], font=FONT_MONO)
        aff_text.tag_configure("muted", foreground=pcol["muted"])
        aff_text.tag_configure("section", font=FONT_BOLD, foreground=pcol["text"])
        aff_text.configure(state="disabled")

        # 备注
        if p.notes or p.manifest_path:
            notes_frame = tk.Frame(body, bg=pcol["panel"], highlightbackground=pcol["border"], highlightthickness=1)
            notes_frame.pack(fill="x", pady=(8, 0))
            tk.Label(notes_frame, text="说明", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x", padx=12, pady=(8, 2))
            for n in p.notes:
                tk.Label(notes_frame, text=f"· {n}", bg=pcol["panel"], fg=pcol["muted"], font=FONT_SMALL, anchor="w", justify="left", wraplength=770).pack(fill="x", padx=12)
            if p.manifest_path:
                tk.Label(notes_frame, text=f"归档/事务清单：{p.manifest_path}", bg=pcol["panel"], fg=pcol["subtle"], font=FONT_TINY, anchor="w", justify="left", wraplength=770).pack(fill="x", padx=12, pady=(2, 8))
            else:
                tk.Frame(notes_frame, bg=pcol["panel"], height=4).pack(fill="x")

        # 底部（已在布局开始时预留，确保按钮不被内容挤出）
        if p.environment != "sandbox":
            hint = "真实环境只读：所有变更仅生成预演计划，执行被强制禁用（改由 --sim-root 模拟沙箱演练）。"
            hint_color = pcol["warn"]
        elif p.blocking():
            hint = "存在阻塞冲突：请先按上方提示处理后再预演。"
            hint_color = pcol["danger"]
        elif not p.steps and p.infos():
            hint = "无需执行：" + p.infos()[0].message
            hint_color = pcol["info"]
        else:
            hint = "模拟沙箱：点击右侧按钮将在隔离沙箱内执行，可回滚/恢复。"
            hint_color = pcol["ok"]
        tk.Label(footer, text=hint, bg=pcol["panel"], fg=hint_color, font=FONT_SMALL, anchor="w", justify="left", wraplength=470).pack(side="left")
        close_btn = ttk.Button(footer, text="关闭", command=self.close)
        close_btn.pack(side="right")
        self.exec_btn = ttk.Button(footer, text="在模拟沙箱中执行", style="Accent.TButton", command=self._execute)
        self.exec_btn.pack(side="right", padx=(0, 8))
        if not (p.environment == "sandbox" and p.executable):
            self.exec_btn.state(["disabled"])
            if p.environment != "sandbox":
                self.exec_btn.configure(text="真实环境：仅预演（已禁用执行）")
            else:
                self.exec_btn.configure(text="不可执行")

    def _execute(self) -> None:
        if self.exec_btn is not None:
            self.exec_btn.state(["disabled"])
        try:
            res = self.app.engine.execute(self.plan)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("执行被拒绝", f"{type(exc).__name__}: {exc}", parent=self)
            if self.exec_btn is not None:
                self.exec_btn.state(["!disabled"])
            return
        self.result = res
        if res.status == "committed":
            messagebox.showinfo(
                "执行成功",
                f"事务 {res.txn_id} 已提交。\n\n归档/事务清单：{res.manifest_path}\n\n可在“归档与恢复”中还原。",
                parent=self,
            )
        else:
            msg = "执行失败，已回滚，未丢失文件。" if res.status == "rolled_back" else "执行失败且回滚不完整，请立即人工检查！"
            detail = "\n".join(res.errors[:6])
            (messagebox.showwarning if res.status == "rolled_back" else messagebox.showerror)("执行结果", f"{msg}\n\n{detail}", parent=self)
        self.close()
        self.app.after_execution(res)


class ArchiveDialog(BaseDialog):
    def __init__(self, parent: tk.Misc, app: Any):
        super().__init__(parent, "归档与恢复（回收区）", 900, 540)
        self.app = app
        self.tree: ttk.Treeview | None = None
        self.restore_btn: ttk.Button | None = None
        self._build()
        self.reload()
        self.grab_set()
        self.lift()

    def _build(self) -> None:
        pcol = PALETTE
        head = tk.Frame(self, bg=pcol["panel"], padx=16, pady=12)
        head.pack(fill="x")
        tk.Label(head, text="归档与恢复", bg=pcol["panel"], fg=pcol["text"], font=FONT_DETAIL_TITLE, anchor="w").pack(side="left")
        is_sandbox = self.app.engine.is_sandbox
        tk.Label(
            head,
            text="模拟沙箱 · 可恢复" if is_sandbox else "真实环境 · 只读预演（不可恢复）",
            bg=pcol["ok_soft"] if is_sandbox else pcol["warn_soft"],
            fg=pcol["ok"] if is_sandbox else pcol["warn"],
            font=FONT_TINY,
            padx=8,
            pady=3,
        ).pack(side="right")
        tk.Label(
            self,
            text="删除/解绑/迁移/提升不会直接销毁内容：链接与原件移入受控归档区（不在任何扫描或 Agent 目录内），可在此按事务逆序恢复。",
            bg=pcol["bg"],
            fg=pcol["muted"],
            font=FONT_SMALL,
            anchor="w",
            justify="left",
            wraplength=780,
        ).pack(fill="x", padx=16, pady=(8, 4))
        frame = tk.Frame(self, bg=pcol["panel"], highlightbackground=pcol["border"], highlightthickness=1)
        footer = tk.Frame(self, bg=pcol["panel"], padx=16, pady=12)
        footer.pack(side="bottom", fill="x")
        frame.pack(fill="both", expand=True, padx=14, pady=6)
        cols = ("txn", "op", "created", "status", "archived", "created_n", "title")
        self.tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="browse")
        headers = {"txn": ("事务号", 215), "op": ("操作", 100), "created": ("时间", 150), "status": ("状态", 64), "archived": ("归档", 46), "created_n": ("新建", 46), "title": ("标题", 200)}
        for c in cols:
            text, w = headers[c]
            self.tree.heading(c, text=text)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "title"))
        vs = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vs.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        vs.pack(side="right", fill="y", pady=6)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())
        self.info_label = tk.Label(footer, text="", bg=pcol["panel"], fg=pcol["muted"], font=FONT_SMALL, anchor="w")
        self.info_label.pack(side="left")
        ttk.Button(footer, text="关闭", command=self.close).pack(side="right")
        self.restore_btn = ttk.Button(footer, text="恢复到原位置", style="Accent.TButton", command=self._restore)
        self.restore_btn.pack(side="right", padx=(0, 8))
        ttk.Button(footer, text="刷新", command=self.reload).pack(side="right", padx=(0, 8))

    def reload(self) -> None:
        assert self.tree is not None
        self.records: list[ArchiveRecord] = self.app.engine.archive_records()
        self.tree.delete(*self.tree.get_children())
        self._map: dict[str, ArchiveRecord] = {}
        for i, rec in enumerate(self.records):
            iid = f"a{i}"
            self._map[iid] = rec
            status_txt = {"committed": "可恢复", "restored": "已恢复"}.get(rec.status, rec.status)
            self.tree.insert("", "end", iid=iid, values=(rec.txn_id, rec.op, rec.created_at.replace("T", " ")[:19], status_txt, rec.archived_count, rec.created_count, rec.title))
        if self.records:
            first = self.tree.get_children()[0]
            self.tree.selection_set(first)
            self.tree.focus(first)
        else:
            self.info_label.configure(text="暂无归档记录（真实环境不会产生写入；可在模拟沙箱中演练）。" if not self.app.engine.is_sandbox else "暂无归档记录。")
        self._update_buttons()

    def _selected(self) -> ArchiveRecord | None:
        if not self.tree:
            return None
        sel = self.tree.selection()
        if not sel:
            return None
        return self._map.get(sel[0])

    def _update_buttons(self) -> None:
        rec = self._selected()
        if rec is None:
            if self.restore_btn:
                self.restore_btn.state(["disabled"])
            return
        if self.records and self.info_label.cget("text").startswith("暂无"):
            self.info_label.configure(text="")
        can = self.app.engine.is_sandbox and rec.status == "committed"
        if self.restore_btn:
            if can:
                self.restore_btn.state(["!disabled"])
            else:
                self.restore_btn.state(["disabled"])
                if not self.app.engine.is_sandbox:
                    self.info_label.configure(text="真实环境只读：不能在真实目录执行恢复。")

    def _restore(self) -> None:
        rec = self._selected()
        if rec is None:
            return
        if not self.app.engine.is_sandbox:
            messagebox.showinfo("真实环境只读", "真实环境只读：不能在真实目录执行恢复；仅模拟沙箱允许恢复。", parent=self)
            return
        if not messagebox.askyesno("确认恢复", f"将事务 {rec.txn_id}（{rec.op}）逆序恢复到原位置？", parent=self):
            return
        try:
            res = self.app.engine.restore(rec.txn_id)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("恢复被拒绝", f"{type(exc).__name__}: {exc}", parent=self)
            return
        if res.status == "committed":
            messagebox.showinfo("恢复成功", f"事务 {rec.txn_id} 已恢复。", parent=self)
        else:
            messagebox.showerror("恢复失败", "恢复失败并已回滚：\n" + "\n".join(res.errors[:5]), parent=self)
        self.reload()
        self.app.after_execution(res)


class AgentPickerDialog(BaseDialog):
    def __init__(self, parent: tk.Misc, scan: ScanResult, title: str, prompt: str, *, exclude_agent_id: str | None = None, only_link_targets: bool = False):
        super().__init__(parent, title, 520, 420)
        self.scan = scan
        self.agents = [a for a in scan.agents if a.id != exclude_agent_id and (not only_link_targets or (a.link_support and not a.discovery == "native_public" and a.dir_exists))]
        if not self.agents:
            self.agents = [a for a in scan.agents if a.id != exclude_agent_id]
        pcol = PALETTE
        head = tk.Frame(self, bg=pcol["panel"], padx=16, pady=12)
        head.pack(fill="x")
        tk.Label(head, text=prompt, bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w", justify="left", wraplength=470).pack(fill="x")
        body = tk.Frame(self, bg=pcol["bg"], padx=14, pady=10)
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("name", "cap", "status"), show="headings", selectmode="browse", height=8)
        for c, t, w in (("name", "Agent", 130), ("cap", "能力", 150), ("status", "状态", 170)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "status"))
        self.tree.pack(fill="both", expand=True)
        self._map: dict[str, str] = {}
        for i, a in enumerate(self.agents):
            iid = f"ag{i}"
            self._map[iid] = a.id
            cap = "原生发现公共库" if a.discovery == "native_public" else ("逐技能链接" if a.link_support else "不支持链接")
            self.tree.insert("", "end", iid=iid, values=(a.name, cap, a.status_label))
        if self.agents:
            self.tree.selection_set("ag0")
            self.tree.focus("ag0")
        self.tree.bind("<Double-1>", lambda _e: self._ok())
        footer = tk.Frame(self, bg=pcol["panel"], padx=16, pady=12)
        footer.pack(fill="x")
        tk.Label(footer, text="原生发现客户端会给出阻塞说明；不会伪造逐技能解绑。", bg=pcol["panel"], fg=pcol["muted"], font=FONT_TINY).pack(side="left")
        ttk.Button(footer, text="取消", command=self.close).pack(side="right")
        ttk.Button(footer, text="生成预演计划", style="Accent.TButton", command=self._ok).pack(side="right", padx=(0, 8))
        self.grab_set()
        self.lift()

    def _ok(self) -> None:
        sel = self.tree.selection()
        if sel:
            self.result = self._map.get(sel[0])
            self.close()


class DirectionDialog(BaseDialog):
    """Agent -> Agent：明确选择 共享 还是 迁移。"""

    def __init__(self, parent: tk.Misc, skill_name: str, source_name: str, target_name: str):
        super().__init__(parent, f"共享还是迁移 · {skill_name}", 560, 330)
        pcol = PALETTE
        head = tk.Frame(self, bg=pcol["panel"], padx=18, pady=14)
        head.pack(fill="x")
        tk.Label(head, text=f"把 {source_name} 的 {skill_name} 给 {target_name}", bg=pcol["panel"], fg=pcol["text"], font=FONT_DETAIL_TITLE, anchor="w").pack(fill="x")
        tk.Label(head, text="请选择操作语义（两者都会先生成预演计划，不会直接改动）。", bg=pcol["panel"], fg=pcol["muted"], font=FONT_SMALL, anchor="w").pack(fill="x", pady=(4, 0))
        body = tk.Frame(self, bg=pcol["bg"], padx=18, pady=14)
        body.pack(fill="both", expand=True)
        card1 = tk.Frame(body, bg=pcol["panel"], highlightbackground=pcol["border"], highlightthickness=1, padx=14, pady=12)
        card1.pack(fill="x", pady=(0, 10))
        tk.Label(card1, text="共享（不移动原件）", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x")
        tk.Label(card1, text=f"在 {target_name} 创建 Junction 指向 {source_name} 的原件；原件留在原地，目标为只读共享。", bg=pcol["panel"], fg=pcol["muted"], font=FONT_SMALL, anchor="w", justify="left", wraplength=480).pack(fill="x", pady=(2, 8))
        ttk.Button(card1, text="共享：仅创建链接", command=lambda: self._choose("share")).pack(anchor="e")
        card2 = tk.Frame(body, bg=pcol["panel"], highlightbackground=pcol["border"], highlightthickness=1, padx=14, pady=12)
        card2.pack(fill="x")
        tk.Label(card2, text="迁移（移动原件）", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x")
        tk.Label(card2, text=f"把原件目录从 {source_name} 整体移到 {target_name}，并在 {source_name} 原位置回填 Junction；中断会回滚不丢文件。", bg=pcol["panel"], fg=pcol["muted"], font=FONT_SMALL, anchor="w", justify="left", wraplength=480).pack(fill="x", pady=(2, 8))
        ttk.Button(card2, text="迁移：移动原件并回填链接", command=lambda: self._choose("migrate")).pack(anchor="e")
        footer = tk.Frame(self, bg=pcol["panel"], padx=18, pady=10)
        footer.pack(fill="x")
        ttk.Button(footer, text="取消", command=self.close).pack(side="right")
        self.grab_set()
        self.lift()

    def _choose(self, mode: str) -> None:
        self.result = mode
        self.close()


def pick_agent(parent: tk.Misc, scan: ScanResult, title: str, prompt: str, *, exclude_agent_id: str | None = None, only_link_targets: bool = False) -> str | None:
    dlg = AgentPickerDialog(parent, scan, title, prompt, exclude_agent_id=exclude_agent_id, only_link_targets=only_link_targets)
    parent.wait_window(dlg)
    return dlg.result


def pick_direction(parent: tk.Misc, skill_name: str, source_name: str, target_name: str) -> str | None:
    dlg = DirectionDialog(parent, skill_name, source_name, target_name)
    parent.wait_window(dlg)
    return dlg.result


def open_archive_dialog(parent: tk.Misc, app: Any) -> ArchiveDialog:
    return ArchiveDialog(parent, app)
