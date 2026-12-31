"""对话框：操作确认、归档与恢复、Agent 选择、共享/迁移选择。"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from ..executor import DELETIONS
from ..domain.models import ArchiveRecord, OperationPlan, ScanResult
from .theme import apply_window_frame, FONT_BOLD, FONT_DETAIL_TITLE, FONT_MONO, FONT_SECTION, FONT_SMALL, FONT_TINY, PALETTE, SEVERITY_COLORS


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
        self.bind("<Map>", lambda e: apply_window_frame(self) if e.widget is self else None, add="+")
        _center(self, parent.winfo_toplevel(), width, height)
        apply_window_frame(self)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.result: Any = None

    def close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class TagDialog(BaseDialog):
    def __init__(self, app, rows):
        self.app = app
        self.rows = list({r.package_id: r for r in rows}.values())
        self.batch = len(self.rows) > 1
        super().__init__(app.root, "批量编辑标签" if self.batch else "编辑标签", 600, 450)
        p = PALETTE
        box = tk.Frame(self, bg=p["panel"], padx=20, pady=16)
        box.pack(fill="both", expand=True)
        def label(text, font=FONT_SMALL, color="muted"):
            tk.Label(box, text=text, font=font, bg=p["panel"], fg=p[color],
                     anchor="w", justify="left", wraplength=515).pack(fill="x", pady=(0, 7))
        label(f"已选 {len(self.rows)} 个技能" if self.batch else self.rows[0].name, FONT_SECTION, "text")
        if self.batch:
            label("、".join(r.name for r in self.rows)[:86] + ("…" if len("、".join(r.name for r in self.rows)) > 86 else ""))
        else:
            auto = app.engine._automatic[self.rows[0].package_id]
            label("建议主分类  " + auto[0] + ("      辅助标签  " + " · ".join(auto[1:]) if len(auto)>1 else ""))
        footer = tk.Frame(box, bg=p["panel"])
        footer.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(footer, text="恢复自动分类", command=self.reset).pack(side="left")
        ttk.Button(footer, text="保存", style="Accent.TButton", command=self.save).pack(side="right")
        ttk.Button(footer, text="取消", command=self.close).pack(side="right", padx=8)
        self.action = tk.StringVar(self, "add" if self.batch else "set")
        if self.batch:
            line = tk.Frame(box, bg=p["panel"])
            line.pack(fill="x", pady=(0, 8))
            for value, title in (("add", "追加标签"), ("remove", "移除标签")):
                tk.Radiobutton(line, text=title, value=value, variable=self.action, font=FONT_SMALL,
                               bg=p["panel"], fg=p["text"], selectcolor=p["input_bg"],
                               activebackground=p["panel"], activeforeground=p["text"]).pack(side="left", padx=(0,16))
        label("用逗号分隔多个标签。移除主分类后，下一项会成为主分类。" if self.batch else "首项为主分类，其余为辅助标签。用逗号分隔，可调整顺序。")
        self.value = tk.StringVar(self, "" if self.batch else "，".join(self.rows[0].categories))
        entry = tk.Entry(box, textvariable=self.value, bg=p["input_bg"], fg=p["input_fg"],
                         insertbackground=p["input_fg"], font=FONT_SMALL, relief="flat", highlightthickness=1,
                         highlightbackground=p["input_border"], highlightcolor=p["input_focus"])
        entry.pack(fill="x", ipady=7, pady=(0, 10))
        label("仅保存在本机，同一原件的各入口共用。恢复自动分类会清除手动标签。")
        self.buttons = {}
        pane = tk.Frame(box, bg=p["panel"])
        pane.pack(fill="both", expand=True)
        canvas = tk.Canvas(pane, bg=p["panel"], highlightthickness=0, height=120)
        scroll = ttk.Scrollbar(pane, orient="vertical", command=canvas.yview)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.configure(yscrollcommand=scroll.set)
        grid = tk.Frame(canvas, bg=p["panel"])
        canvas.create_window(0, 0, window=grid, anchor="nw")
        grid.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        choices = dict.fromkeys((*app.engine.tag_choices, "常用", "待研究", "公司专用", "观远 BI"))
        for i, tag in enumerate(choices):
            button = tk.Button(grid, text=tag, command=lambda t=tag: self.toggle(t), relief="flat",
                               font=FONT_SMALL, width=13, wraplength=110, pady=4, cursor="hand2",
                               activebackground=p["accent_soft"], activeforeground=p["accent_soft_fg"])
            button.grid(row=i//4, column=i%4, padx=(0,6), pady=3, sticky="nsew")
            self.buttons[tag] = button
        self.value.trace_add("write", self.paint)
        self.paint()
        self.bind("<Escape>", lambda e: self.close())
        entry.bind("<Return>", lambda e: self.save())
        self.grab_set()
        entry.focus_set()
        entry.icursor("end")

    def paint(self, *_):
        from ..tags import parse_tags
        try:
            selected = parse_tags(self.value.get(), self.buttons)
        except ValueError:
            selected = ()
        for name, btn in self.buttons.items():
            btn.configure(bg=PALETTE["accent_soft" if name in selected else "input_bg"],
                          fg=PALETTE["accent_soft_fg" if name in selected else "text"])

    def toggle(self, tag):
        from ..tags import parse_tags
        try:
            values = list(parse_tags(self.value.get(), self.buttons))
        except ValueError as exc:
            messagebox.showwarning("标签格式", str(exc), parent=self)
            return
        if tag in values:
            values.remove(tag)
        else:
            values.append(tag)
        self.value.set("，".join(values))

    def reset(self):
        if messagebox.askyesno("恢复自动分类", f"清除所选 {len(self.rows)} 个技能的手动标签？", default="no", parent=self):
            self.save("reset")

    def save(self, action=None):
        try:
            self.app.engine.edit_tags([r.package_id for r in self.rows], action or self.action.get(), self.value.get() if not action else "")
        except Exception as exc:
            messagebox.showerror("无法保存标签", str(exc), parent=self)
            return
        self.close()
        self.app._tags_saved(len(self.rows))


class PlanDialog(BaseDialog):
    """操作确认对话框：展示步骤、冲突、受影响入口；本机执行需二次确认。"""

    def __init__(self, parent: tk.Misc, app: Any, plan: OperationPlan):
        super().__init__(parent, f"确认操作 · {plan.title}", 840, 740)
        self.minsize(720, 600)
        self.app = app
        self.plan = plan
        self.exec_btn: ttk.Button | None = None
        self._build()
        self.grab_set()
        self.lift()
        self.focus_force()

    def _build(self) -> None:
        p = self.plan
        deleting = p.op in DELETIONS
        pcol = PALETTE
        # 头部
        header = tk.Frame(self, bg=pcol["panel"], padx=18, pady=14)
        header.pack(fill="x")
        top = tk.Frame(header, bg=pcol["panel"])
        top.pack(fill="x")
        tk.Label(top, text=p.title, bg=pcol["panel"], fg=pcol["text"], font=FONT_DETAIL_TITLE, anchor="w").pack(side="left")
        is_sandbox = p.environment == "sandbox"
        if not self.app.engine.managing:
            badge_bg = pcol["ok_soft"] if is_sandbox else pcol["warn_soft"]
            badge_fg = pcol["ok"] if is_sandbox else pcol["warn"]
            badge_text = ("模拟环境" if is_sandbox else "只读模式")
            tk.Label(top, text=badge_text, bg=badge_bg, fg=badge_fg, font=FONT_TINY, padx=8, pady=3).pack(side="right")
        tk.Label(header, text=("以下步骤适用于暂时归档。选择彻底删除将清除本次归档，无法恢复。\n" + p.summary if deleting else p.summary), bg=pcol["panel"], fg=pcol["text"], font=FONT_SMALL, anchor="w", justify="left", wraplength=790).pack(fill="x", pady=(8, 0))

        footer = tk.Frame(self, bg=pcol["panel"], padx=18, pady=12)
        footer.pack(side="bottom", fill="x")
        body = tk.Frame(self, bg=pcol["panel"], padx=14, pady=10)
        body.pack(fill="both", expand=True)

        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1, minsize=80)
        conf_frame = tk.Frame(body, bg=pcol["panel"])
        conf_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        def read_only_area(parent, lines, height):
            area = tk.Text(parent, bg=pcol["panel"], fg=pcol["muted"], font=FONT_SMALL,
                           relief="flat", wrap="char", padx=10, pady=3, width=1, height=height,
                           highlightthickness=0, selectbackground=pcol["select_bg"], selectforeground=pcol["select_fg"])
            bar = ttk.Scrollbar(parent, orient="vertical", command=area.yview)
            area.configure(yscrollcommand=bar.set)
            bar.pack(side="right", fill="y")
            area.pack(side="left", fill="both", expand=True)
            for index, (line, color) in enumerate(lines):
                area.tag_configure(color, foreground=pcol[color])
                area.insert("end", ("\n" if index else "") + line, (color,))
            area.configure(state="disabled")
            return area

        if p.conflicts:
            labels = {"block": ("无法继续", "danger"), "warn": ("警告", "warn"), "info": ("提示", "info")}
            messages = [(labels[c.severity][0] + "  " + c.message, labels[c.severity][1]) for c in p.conflicts]
            read_only_area(conf_frame, messages, min(4, len(messages) + 1))
        else:
            tk.Label(conf_frame, text="检查通过，未发现冲突。", bg=pcol["panel"], fg=pcol["ok"], font=FONT_SMALL, anchor="w").pack(fill="x", padx=12)

        # 步骤与受影响项（左右分栏）
        mid = tk.Frame(body, bg=pcol["panel"])
        mid.grid(row=1, column=0, sticky="nsew")
        mid.columnconfigure(0, weight=3, uniform="steps")
        mid.columnconfigure(1, weight=2, uniform="steps")
        mid.rowconfigure(0, weight=1)

        steps_frame = tk.Frame(mid, bg=pcol["panel"])
        steps_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(steps_frame, text=("暂时归档步骤" if deleting else "执行步骤") + f"（{len(p.steps)} 步）", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x", padx=12, pady=(8, 2))
        steps_text = tk.Text(steps_frame, bg=pcol["panel"], fg=pcol["text"], font=FONT_SMALL, relief="flat", wrap="char", padx=10, pady=4, height=11, highlightthickness=0, state="normal", selectbackground=pcol["select_bg"], selectforeground=pcol["select_fg"])
        steps_vs = ttk.Scrollbar(steps_frame, orient="vertical", command=steps_text.yview)
        steps_text.configure(yscrollcommand=steps_vs.set)
        steps_vs.pack(side="right", fill="y", pady=(0, 8))
        steps_text.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=(0, 8))
        if p.steps:
            for s in p.steps:
                steps_text.insert("end", f"{s.index + 1}. {s.description}\n")
                steps_text.insert("end", "\n")
        else:
            steps_text.insert("end", "（无可执行步骤）\n", ("muted",))
        steps_text.tag_configure("mono", foreground=pcol["muted"], font=FONT_MONO)
        steps_text.tag_configure("muted", foreground=pcol["muted"])
        steps_text.configure(state="disabled")

        aff_frame = tk.Frame(mid, bg=pcol["panel"])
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
            notes_frame.grid(row=2, column=0, sticky="ew", pady=(6, 0))
            tk.Label(notes_frame, text="说明", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x", padx=12, pady=(4, 0))
            lines = [("· " + note, "muted") for note in p.notes]
            if p.manifest_path:
                lines.append(("归档清单  " + p.manifest_path, "muted"))
            self.notes_text = read_only_area(notes_frame, lines, 4)

        # 底部（已在布局开始时预留，确保按钮不被内容挤出）
        if not is_sandbox and not self.app.engine.managing:
            hint = "当前会话只读，无法修改文件。"
            hint_color = pcol["warn"]
        elif p.blocking():
            hint = "请先处理上方问题，再重新确认操作。"
            hint_color = pcol["danger"]
        elif not p.steps and p.infos():
            hint = "无需执行：" + p.infos()[0].message
            hint_color = pcol["info"]
        elif deleting:
            hint = ("仅移除链接，保留原件。" if p.op == "unbind" else "将移除原件和列出的关联入口。") + "暂时归档可恢复，彻底删除不可恢复。"
            hint_color = pcol["warn"]
        elif self.app.engine.managing:
            hint = "操作后请重开客户端或新建会话。"
            hint_color = pcol["warn"]
        else:
            hint = "仅修改模拟环境中的文件。"
            hint_color = pcol["ok"]
        tk.Label(footer, text=hint, bg=pcol["panel"], fg=hint_color, font=FONT_SMALL, anchor="w", justify="left", wraplength=310 if deleting else 400).pack(side="left")
        close_btn = ttk.Button(footer, text="关闭", command=self.close)
        close_btn.pack(side="right")
        self.purge_btn = None
        if deleting:
            self.purge_btn = ttk.Button(footer, text="彻底删除", style="Danger.TButton",
                                        command=lambda: self._execute(permanent=True))
            self.purge_btn.pack(side="right", padx=(0, 8))
            if not p.executable:
                self.purge_btn.state(["disabled"])
        self.exec_btn = ttk.Button(footer, text="在模拟环境执行", style="Accent.TButton", command=self._execute)
        self.exec_btn.pack(side="right", padx=(0, 8))
        if not p.executable:
            self.exec_btn.state(["disabled"])
            self.exec_btn.configure(text="暂不可用")
        elif deleting:
            self.exec_btn.configure(text="暂时归档")
        elif self.app.engine.managing:
            self.exec_btn.configure(text="确认执行")

    def _execute(self, *, permanent=False) -> None:
        if not self.plan.executable:
            return
        if permanent:
            links = [s.params["path"] for s in self.plan.steps if s.action in ("archive_link", "project_link")]
            originals = [s.params["path"] for s in self.plan.steps if s.action in ("archive_entity", "project_entity")]
            warning = ("仅删除链接，保留目标原件。" if not originals else
                       f"将删除 {len(originals)} 个技能原件及其中的全部文件，并移除 {len(links)} 个关联链接。")
            targets = originals or links
            detail = "\n".join(targets[:6])
            if len(targets) > 6:
                detail += f"\n… 共 {len(targets)} 项，完整列表见确认窗口。"
            if not messagebox.askyesno("确认彻底删除", f"{self.plan.title}\n\n{warning}\n{detail}\n\n不保留恢复记录，无法撤销。确定彻底删除？",
                                       icon="warning", default="no", parent=self):
                return
        elif self.app.engine.managing and not messagebox.askyesno(
            "确认暂时归档" if self.plan.op in DELETIONS else "确认执行", f"{self.plan.title}\n\n{self.plan.summary}\n\n归档：{self.plan.archive_dir}\n确认现在执行？",
            icon="warning", default="no", parent=self):
            return
        if self.exec_btn is not None:
            self.exec_btn.state(["disabled"])
        try:
            if self.purge_btn:
                self.purge_btn.state(["disabled"])
            res = self.app.engine.execute(self.plan, permanent=permanent)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("无法完成操作", f"{type(exc).__name__}: {exc}", parent=self)
            if self.exec_btn is not None:
                self.exec_btn.state(["!disabled"])
            if self.purge_btn:
                self.purge_btn.state(["!disabled"])
            return
        self.result = res
        if res.status == "cleanup_failed":
            messagebox.showerror("清理未完成", res.errors[0], parent=self)
        elif res.status == "committed" and permanent:
            messagebox.showinfo("彻底删除完成", "链接已删除，原件保留。" if self.plan.op == "unbind" else "技能原件及列出的关联入口已删除。", parent=self)
        elif res.status == "committed":
            messagebox.showinfo(
                "操作完成",
                f"{self.plan.title}\n\n可在「归档与恢复」中撤销本次操作。",
                parent=self,
            )
        else:
            msg = "操作失败，已恢复到操作前的状态。" if res.status == "rolled_back" else "部分更改未能撤销，请检查以下文件和归档。"
            detail = "\n".join(res.errors[:6])
            (messagebox.showwarning if res.status == "rolled_back" else messagebox.showerror)("执行结果", f"{msg}\n\n{detail}", parent=self)
        self.close()
        self.app.after_execution(res)
        if self.plan.op == "to_project" and res.status == "committed":
            step = next(s for s in self.plan.steps if s.action == "rename")
            self.app.show_project_skill(step.params["project_id"], step.params["dst"])


OP_LABELS = {
    "bind": "绑定技能", "unbind": "解除入口", "delete_owned": "删除独立原件",
    "delete_public": "删除公共原件", "promote": "提升到公共库", "share": "共享技能",
    "migrate": "迁移技能", "to_project": "迁移到项目",
}


class ArchiveDialog(BaseDialog):
    def __init__(self, parent: tk.Misc, app: Any):
        super().__init__(parent, "归档与恢复", 900, 540)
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
        if not self.app.engine.managing:
            tk.Label(
                head,
                text=("模拟环境" if is_sandbox else "只读模式"),
                bg=pcol["ok_soft"] if is_sandbox else pcol["warn_soft"],
                fg=pcol["ok"] if is_sandbox else pcol["warn"],
                font=FONT_TINY,
                padx=8,
                pady=3,
            ).pack(side="right")
        tk.Label(
            self,
            text="选择记录可撤销整次操作。同一技能有多次变更时，请先撤销最近一次。彻底删除的内容无法恢复。",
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
        self.tree = ttk.Treeview(frame, columns=cols, displaycolumns=("created", "op", "title", "archived", "created_n", "status"), show="headings", selectmode="browse")
        headers = {"txn": ("记录编号", 215), "op": ("操作", 115), "created": ("时间", 172), "status": ("状态", 64), "archived": ("归档", 46), "created_n": ("新建", 46), "title": ("操作内容", 240)}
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
        ttk.Button(footer, text="关闭", command=self.close).pack(side="right")
        self.restore_btn = ttk.Button(footer, text="确认恢复", style="Accent.TButton", command=self._restore)
        self.restore_btn.pack(side="right", padx=(0, 8))
        ttk.Button(footer, text="刷新", command=self.reload).pack(side="right", padx=(0, 8))
        self.info_label.pack(side="left", fill="x", expand=True)

    def reload(self) -> None:
        assert self.tree is not None
        self.records: list[ArchiveRecord] = self.app.engine.archive_records()
        self.tree.delete(*self.tree.get_children())
        self._map: dict[str, ArchiveRecord] = {}
        for i, rec in enumerate(self.records):
            iid = f"a{i}"
            self._map[iid] = rec
            status_txt = {"committed": "可恢复", "restored": "已恢复"}.get(rec.status, rec.status)
            self.tree.insert("", "end", iid=iid, values=(rec.txn_id, OP_LABELS.get(rec.op, "其他操作"), rec.created_at.replace("T", " ")[:19], status_txt, rec.archived_count, rec.created_count, rec.title))
        if self.records:
            first = self.tree.get_children()[0]
            self.tree.selection_set(first)
            self.tree.focus(first)
        else:
            self.info_label.configure(text="暂无归档记录。")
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
        self.info_label.configure(text=f"记录编号  {rec.txn_id}")
        can = self.app.engine.guard is not None and rec.status == "committed"
        if self.restore_btn:
            if can:
                self.restore_btn.state(["!disabled"])
            else:
                self.restore_btn.state(["disabled"])
                if self.app.engine.guard is None:
                    self.info_label.configure(text="当前为只读模式，无法恢复。")

    def _restore(self) -> None:
        rec = self._selected()
        if rec is None:
            return
        if self.app.engine.guard is None:
            messagebox.showinfo("只读模式", "当前会话只读，无法执行恢复。", parent=self)
            return
        impact = ("\n将移除未修改的项目副本，恢复原件及原客户端链接。"
                  if rec.op == "to_project" else "")
        if not messagebox.askyesno("确认恢复", f"{rec.title}{impact}\n确定撤销这次操作并恢复到原来的状态吗？", default="no", parent=self):
            return
        try:
            res = self.app.engine.restore(rec.txn_id)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("恢复被拒绝", f"{type(exc).__name__}: {exc}", parent=self)
            return
        if res.status == "committed":
            notices = [line for line in res.log if "需检查暂存目录" in line]
            if notices:
                messagebox.showwarning("恢复完成，请检查暂存目录", "\n".join(notices), parent=self)
            else:
                messagebox.showinfo("恢复成功", f"已撤销「{rec.title}」。", parent=self)
        else:
            messagebox.showerror("恢复失败", ("恢复失败，已撤销本次更改：\n" if res.status == "rolled_back" else "部分更改未能撤销，请检查归档：\n") + "\n".join(res.errors[:5]), parent=self)
        self.reload()
        self.app.after_execution(res)


class ProjectPickerDialog(BaseDialog):
    def __init__(self, parent, engine, skill, project_id=None, *, sources=(), selection_count=1, package_count=1):
        super().__init__(parent, "迁移到项目", 660, 465)
        p = PALETTE
        self.sources = sources
        self.package_count = package_count
        self.skill = skill
        self.targets = {}
        self.engine = engine
        self.projects_changed = False
        self.agents = {a.id: a.name for a in engine.scan.agents}
        body = tk.Frame(self, bg=p["panel"], padx=22, pady=16)
        body.pack(fill="both", expand=True)
        def label(text, font=FONT_SMALL, color="text"):
            w = tk.Label(body, text=text, font=font, bg=p["panel"], fg=p[color],
                         anchor="w", justify="left", wraplength=600)
            w.pack(fill="x", pady=(0, 8))
            return w
        label(f"迁移 {skill}" + (f"    已选 {selection_count} 项，按原件去重后 {package_count} 个技能" if selection_count > 1 else ""), FONT_SECTION)
        label("添加项目会保存到本机项目列表。只有确认执行迁移后，才会移动技能。", color="muted")
        line = tk.Frame(body, bg=p["panel"])
        line.pack(fill="x", pady=(3, 12))
        self.add_btn = ttk.Button(line, text="＋ 添加项目…", command=self._add_project)
        self.add_btn.pack(side="right", padx=(10, 0))
        self.project = ttk.Combobox(line, state="readonly", font=FONT_SMALL)
        self.project.pack(side="left", fill="x", expand=True, ipady=3)
        self.tree = ttk.Treeview(body, columns=("client", "folder"), show="headings",
                                 selectmode="browse", height=3)
        for key, title in (("client", "客户端"), ("folder", "项目内目录")):
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=220, anchor="w")
        self.tree.pack(fill="x")
        self.path = label("", color="accent")
        label("将归档原件并解除全部旧链接。目标只建立所选入口，不会自动重建其他客户端链接。", color="warn")
        footer = tk.Frame(body, bg=p["panel"])
        footer.pack(side="bottom", fill="x")
        self.ok = ttk.Button(footer, text="下一步", command=self._ok, style="Accent.TButton")
        self.ok.pack(side="right")
        ttk.Button(footer, text="取消", command=self.close).pack(side="right", padx=10)
        self.tree.bind("<<TreeviewSelect>>", self._preview)
        self.tree.bind("<Return>", self._ok)
        self.bind("<Escape>", lambda e: self.close())
        self.project.bind("<<ComboboxSelected>>", self._load)
        self._set_projects(project_id)
        self.grab_set()

    def _set_projects(self, project_id):
        self.projects = [p for p in self.engine.scan.projects if p.exists and p.id not in self.sources]
        self.project.configure(values=[f"{p.name}    {p.root}" for p in self.projects])
        if self.projects:
            self.project.configure(state="readonly")
            self.project.current(next((i for i, p in enumerate(self.projects) if p.id == project_id), 0))
        else:
            self.project.set("暂无项目，点击右侧添加")
            self.project.configure(state="disabled")
            self.add_btn.focus_set()
        self._load()

    def _add_project(self):
        folder = filedialog.askdirectory(parent=self, title="选择项目根目录", mustexist=True)
        if not folder:
            return
        try:
            project = self.engine.project_for_migration(folder)
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror("添加项目失败", str(exc), parent=self)
            return
        if project.id in self.sources:
            messagebox.showinfo("请选择其他项目", "目标项目不能与来源项目相同。", parent=self)
            return
        self.projects_changed = True
        self._set_projects(project.id)
        self.tree.focus_set()

    def _load(self, event=None):
        self.tree.delete(*self.tree.get_children())
        self.targets.clear()
        if self.project.current() >= 0:
            project = self.projects[self.project.current()]
            for entry in project.entry_dirs:
                iid = self.tree.insert("", "end", values=(self.agents.get(entry.agent_id, entry.agent_id), entry.rel_path))
                self.targets[iid] = (project.id, entry)
        self._preview()

    def _preview(self, event=None):
        selected = self.tree.selection()
        if not selected:
            self.ok.state(["disabled"])
            self.path.configure(text="请选择客户端入口" if self.targets else "没有可用入口，请先添加项目")
            return
        self.ok.state(["!disabled"])
        root = self.targets[selected[0]][1].abs_path
        self.path.configure(text=os.path.join(root, self.skill) if self.package_count == 1 else root)

    def _ok(self, event=None):
        if self.tree.selection():
            pid, entry = self.targets[self.tree.selection()[0]]
            self.result = (pid, entry.agent_id)
            self.close()


class AgentPickerDialog(BaseDialog):
    def __init__(self, parent: tk.Misc, scan: ScanResult, title: str, prompt: str, *, exclude_agent_id: str | None = None, only_link_targets: bool = False):
        super().__init__(parent, title, 520, 420)
        self.scan = scan
        self.agents = [a for a in scan.agents if a.id != exclude_agent_id and (not only_link_targets or (a.link_support and not a.discovery == "native_public" and a.dir_exists))]
        if not self.agents:
            self.agents = [a for a in scan.agents if a.id != exclude_agent_id]
        pcol = PALETTE
        footer = tk.Frame(self, bg=pcol["panel"], padx=14, pady=10)
        footer.pack(side="bottom", fill="x")
        self.cancel_btn = ttk.Button(footer, text="取消", command=self.close)
        self.cancel_btn.pack(side="right")
        self.preview_btn = ttk.Button(footer, text="下一步", style="Accent.TButton", command=self._ok)
        self.preview_btn.pack(side="right", padx=(0, 8))
        self.hint = tk.Label(footer, text="下一步确认绑定信息" if title == "绑定到 Agent" else "下一步选择共享或迁移", bg=pcol["panel"], fg=pcol["muted"],
                             font=FONT_TINY, anchor="w", justify="left", wraplength=220)
        self.hint.pack(side="left", fill="x", expand=True)
        head = tk.Frame(self, bg=pcol["panel"], padx=16, pady=12)
        head.pack(fill="x")
        tk.Label(head, text=prompt, bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w", justify="left", wraplength=470).pack(fill="x")
        body = tk.Frame(self, bg=pcol["bg"], padx=14, pady=10)
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("name", "cap", "status"), show="headings", selectmode="browse", height=1)
        for c, t, w in (("name", "Agent", 130), ("cap", "能力", 150), ("status", "状态", 170)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "status"))
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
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
        self.bind("<Escape>", lambda _e: self.close())
        self.tree.bind("<Return>", lambda _e: self._ok())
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
        super().__init__(parent, f"共享还是迁移 · {skill_name}", 560, 440)
        pcol = PALETTE
        head = tk.Frame(self, bg=pcol["panel"], padx=18, pady=14)
        head.pack(fill="x")
        tk.Label(head, text=f"从 {source_name} 到 {target_name} · {skill_name}", bg=pcol["panel"], fg=pcol["text"], font=FONT_DETAIL_TITLE, anchor="w").pack(fill="x")
        tk.Label(head, text="选择共享或迁移，下一步确认操作详情。", bg=pcol["panel"], fg=pcol["muted"], font=FONT_SMALL, anchor="w").pack(fill="x", pady=(4, 0))
        body = tk.Frame(self, bg=pcol["bg"], padx=18, pady=14)
        body.pack(fill="both", expand=True)
        card1 = tk.Frame(body, bg=pcol["panel"], highlightbackground=pcol["border"], highlightthickness=1, padx=14, pady=12)
        card1.pack(fill="x", pady=(0, 10))
        tk.Label(card1, text="共享（不移动原件）", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x")
        tk.Label(card1, text=f"在 {target_name} 创建链接。两个客户端共用 {source_name} 中的原件。", bg=pcol["panel"], fg=pcol["muted"], font=FONT_SMALL, anchor="w", justify="left", wraplength=480).pack(fill="x", pady=(2, 8))
        ttk.Button(card1, text="共享并保留原件", command=lambda: self._choose("share")).pack(anchor="e")
        card2 = tk.Frame(body, bg=pcol["panel"], highlightbackground=pcol["border"], highlightthickness=1, padx=14, pady=12)
        card2.pack(fill="x")
        tk.Label(card2, text="迁移（移动原件）", bg=pcol["panel"], fg=pcol["text"], font=FONT_SECTION, anchor="w").pack(fill="x")
        tk.Label(card2, text=f"将原件移到 {target_name}，在 {source_name} 的原位置保留链接。", bg=pcol["panel"], fg=pcol["muted"], font=FONT_SMALL, anchor="w", justify="left", wraplength=480).pack(fill="x", pady=(2, 8))
        ttk.Button(card2, text="迁移并保留链接", command=lambda: self._choose("migrate")).pack(anchor="e")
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
