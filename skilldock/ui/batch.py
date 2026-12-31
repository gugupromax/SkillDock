"""Choose individual or per-column destinations before moving any files."""
import tkinter as tk
from tkinter import ttk, messagebox
from concurrent.futures import ThreadPoolExecutor

from .dialogs import BaseDialog
from .theme import PALETTE, FONT_SMALL, FONT_DETAIL_TITLE


class BatchDialog(BaseDialog):
    def __init__(self, parent, batch, mode, names=()):
        self.batch = batch
        self.mode = mode
        self.busy = False
        self.names = sorted(names)
        self.labels = batch.labels
        self.groups = batch.groups()
        self.choices = batch.initial(self.names, mode) if mode != "restore" else {}
        titles = {"move": "迁移到独立原件库", "assign": "批量分配客户端", "restore": "恢复公共库"}
        super().__init__(parent, titles[mode], 945, 660)
        self.minsize(820, 520)
        p = PALETTE
        head = tk.Frame(self, bg=p["panel"], padx=18, pady=12)
        head.pack(fill="x")
        tk.Label(head, text=titles[mode], bg=p["panel"], fg=p["text"], font=FONT_DETAIL_TITLE).pack(anchor="w")
        help_text = {
            "move": "默认保留原有链接，并为 Codex、DSH 建立各自的入口。迁走后，其他直接读取公共库的工具可能找不到这些技能。",
            "assign": "只调整所选技能的链接。清空一行的所有客户端后，原件仍保留在独立原件库。",
            "restore": "按批次恢复到公共库及迁移前的链接状态。之后的分配将被撤销，已改动的原件不会被覆盖。",
        }
        tk.Label(head, text=help_text[mode], wraplength=760, justify="left", bg=p["panel"],
                 fg=p["warn"], font=FONT_SMALL).pack(anchor="w", pady=(7,0))
        footer = tk.Frame(self, bg=p["panel"], padx=18, pady=12)
        footer.pack(side="bottom", fill="x")
        self.go = ttk.Button(footer, text="下一步", command=self.next, style="Accent.TButton")
        self.go.pack(side="right")
        self.back = ttk.Button(footer, text="取消", command=self.close)
        self.back.pack(side="right", padx=8)
        self.status = tk.Label(footer, bg=p["panel"], fg=p["muted"], font=FONT_SMALL)
        self.status.pack(side="left")
        self.editor = tk.Frame(self, bg=p["bg"], padx=12, pady=10)
        self.editor.pack(fill="both", expand=True)
        self.review = tk.Frame(self, bg=p["bg"], padx=14, pady=8)
        self.details = tk.Text(self.review, wrap="char", bg=p["panel"], fg=p["text"], font=FONT_SMALL,
                               relief="flat", padx=12, pady=8, selectbackground=p["select_bg"])
        scroll = ttk.Scrollbar(self.review, command=self.details.yview)
        self.details.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.details.pack(fill="both", expand=True)
        if mode == "restore":
            self.picker = ttk.Combobox(self.editor, state="readonly", font=FONT_SMALL,
                values=[f"{len(v)} 个技能  ·  {', '.join(v[:3])}   {k[:8]}" for k,v in self.groups.items()])
            self.picker.pack(fill="x")
            self.picker.current(len(self.groups)-1)
            self.picker.bind("<<ComboboxSelected>>", lambda _: self.draw())
        else:
            tk.Label(self.editor, text="单击单元格切换分配，点击客户端列标题可全选或清空整列。所有列均为空的技能只入库。",
                     font=FONT_SMALL, bg=p["bg"], fg=p["muted"]).pack(anchor="w", pady=(0,8))
        cols = ["skill"] + ([] if mode == "restore" else list(self.labels))
        self.tree = ttk.Treeview(self.editor, show="headings", columns=cols, selectmode="browse")
        self.tree.heading("skill", text="技能名称", anchor="w")
        self.tree.column("skill", width=235, minwidth=150)
        if mode != "restore":
            for aid in self.labels:
                self.tree.column(aid, width=122, minwidth=106, anchor="center")
                self.tree.heading(aid, command=lambda a=aid: self.column(a))
            self.tree.bind("<Button-1>", self.toggle)
        vs = ttk.Scrollbar(self.editor, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.draw()
        self.grab_set()

    def draw(self):
        if self.mode == "restore":
            self.key = list(self.groups)[self.picker.current()]
            self.names = self.groups[self.key]
            self.tree.delete(*self.tree.get_children())
        for name in self.names:
            values = [name] + (["✓" if a in self.choices[name] else "·" for a in self.labels] if self.choices else [])
            if self.tree.exists(name):
                self.tree.item(name, values=values)
            else:
                self.tree.insert("", "end", iid=name, values=values)
        if self.choices:
            for aid, label in self.labels.items():
                count = sum(aid in selected for selected in self.choices.values())
                self.tree.heading(aid, text=f"{label} ({count})")
        self.status.configure(text=f"共 {len(self.names)} 个技能" +
            (f"   仅入库 {sum(not s for s in self.choices.values())} 个" if self.choices else ""))

    def column(self, aid):
        clear = all(aid in s for s in self.choices.values())
        for selected in self.choices.values():
            (selected.discard if clear else selected.add)(aid)
        self.draw()

    def toggle(self, event):
        row = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)
        if row and col and int(col[1:]) >= 2 and self.tree.identify_region(event.x,event.y) == "cell":
            self.choices[row].symmetric_difference_update([list(self.labels)[int(col[1:])-2]])
            self.draw()
            self.tree.selection_set(row)
            return "break"

    def close(self):
        if not self.busy:
            super().close()

    def work(self, call, finished):
        self.busy = True
        self.attributes("-disabled", True)
        pool = ThreadPoolExecutor(max_workers=1)
        task = pool.submit(call)
        def done():
            if not task.done():
                self.after(120, done)
                return
            pool.shutdown(wait=False)
            self.attributes("-disabled", False)
            self.busy = False
            try:
                finished(task.result())
            except Exception as exc:
                self.status.configure(text="操作未完成，请核对提示")
                messagebox.showerror("操作未完成", str(exc), parent=self)
        self.after(120, done)

    def next(self):
        self.status.configure(text="正在检查原件、目标和链接…")
        self.work(lambda: self.batch.restore_plan(self.key) if self.mode=="restore"
                  else self.batch.plan(self.mode,self.choices), self.confirm)

    def confirm(self, plan):
        self.plan = plan
        self.editor.pack_forget()
        self.review.pack(fill="both", expand=True)
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("end", plan.summary(self.labels))
        self.details.configure(state="disabled")
        self.back.configure(text="上一步", command=self.edit)
        self.go.configure(text={"move":"备份并迁移","assign":"确认分配","restore":"确认恢复"}[self.mode], command=self.apply)
        self.status.configure(text="请核对所有技能及客户端。确认前不会修改文件。")

    def edit(self):
        self.review.pack_forget()
        self.editor.pack(fill="both", expand=True)
        self.back.configure(text="取消", command=self.close)
        self.go.configure(text="下一步", command=self.next)
        self.draw()

    def apply(self):
        if not messagebox.askyesno("确认操作", f"{self.title()} · {len(self.plan.items)} 个技能\n\n"
                                  "请暂停对这些技能的编辑，执行期间不要关闭程序。确定继续吗？",
                                  parent=self, default="no", icon="warning"):
            return
        self.status.configure(text="正在校验并处理，请勿关闭程序…")
        self.work(lambda: self.batch.apply(self.plan), self.finish)

    def finish(self, _):
        self.result = True
        messagebox.showinfo("已完成", f"已处理 {len(self.names)} 个技能。请在客户端新建会话确认加载。", parent=self)
        self.close()
