"""Install and change the links of one managed skill."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from concurrent.futures import ThreadPoolExecutor

from .dialogs import BaseDialog
from .theme import PALETTE, FONT_SMALL, FONT_SECTION, FONT_DETAIL_TITLE


class InstallDialog(BaseDialog):
    def __init__(self, parent, app, name="", project="", adopt=""):
        super().__init__(parent, "安装与分配技能", 735, 580)
        self.minsize(705, 545)
        self.engine = app.engine
        self.busy = False
        self.custom = ""
        self.source = tk.StringVar(self)
        self.subdir = tk.StringVar(self)
        self.pids = [""] + [pr.id for pr in self.engine.cfg.projects]
        self.checks = {}
        p = PALETTE
        footer = tk.Frame(self, bg=p["panel"], padx=18, pady=12)
        footer.pack(side="bottom", fill="x")
        self.next = ttk.Button(footer, text="下一步", style="Accent.TButton", command=self.prepare)
        self.next.pack(side="right")
        ttk.Button(footer, text="关闭", command=self.close).pack(side="right", padx=8)
        self.status = tk.Label(footer, text="", wraplength=430, bg=p["panel"], fg=p["muted"],
                               font=FONT_SMALL, anchor="w", justify="left")
        self.status.pack(side="left")
        box = tk.Frame(self, bg=p["panel"], padx=22, pady=16)
        box.pack(fill="both", expand=True)
        def line():
            f = tk.Frame(box, bg=p["panel"])
            f.pack(fill="x", pady=5)
            return f

        def label(f, text, font=FONT_SMALL, color="text"):
            w = tk.Label(f, text=text, font=font, bg=p["panel"], fg=p[color], anchor="w", justify="left", wraplength=650)
            w.pack(side="left", padx=(0, 8))
            return w

        label(line(), "安装与分配技能", FONT_DETAIL_TITLE)
        row = line()
        label(row, "操作")
        self.mode = ttk.Combobox(row, state="readonly", width=18, font=FONT_SMALL,
                                 values=("安装新技能", "已安装 · 调整分配", "纳入管理", "已忽略"))
        self.mode.pack(side="left", padx=(0, 16))
        self.mode.current(2 if adopt else 1 if name else 0)
        label(row, "位置")
        self.scope = ttk.Combobox(row, state="readonly", font=FONT_SMALL,
                                  values=["独立原件库"] + ["项目 · " + pr.name for pr in self.engine.cfg.projects])
        self.scope.pack(side="left", fill="x", expand=True)
        self.scope.current(self.pids.index(project))
        row = line()
        self.choose = ttk.Button(row, text="选择库位置…", command=self.choose_root)
        self.choose.pack(side="right")
        self.root_label = label(row, "", color="muted")
        self.root_label.configure(wraplength=525)
        label(line(), "技能来源", FONT_SECTION)
        self.input = line()
        self.files = tk.Frame(self.input, bg=p["panel"])
        ttk.Entry(self.files, textvariable=self.source, font=FONT_SMALL).pack(side="left", expand=True, fill="x")
        ttk.Button(self.files, text="目录…", command=self.folder).pack(side="left", padx=6)
        ttk.Button(self.files, text="ZIP…", command=self.zip).pack(side="left")
        self.selection = ttk.Combobox(self.input, state="readonly", font=FONT_SMALL)
        self.selection.bind("<<ComboboxSelected>>", lambda e: self.selected())
        self.options = line()
        self.subline = tk.Frame(self.options, bg=p["panel"])
        label(self.subline, "子目录（可选）")
        ttk.Entry(self.subline, textvariable=self.subdir, font=FONT_SMALL).pack(fill="x", expand=True)
        self.ignore_btn = ttk.Button(self.options, command=self.ignore)
        self.restore_btn = ttk.Button(self.options, text="恢复独立原件…", command=self.restore)
        self.detail = label(line(), "", color="muted")
        label(line(), "分配客户端", FONT_SECTION)
        self.clients = line()
        self.note = label(line(), "", color="warn")
        self.scope.bind("<<ComboboxSelected>>", lambda e: self.reload())
        self.mode.bind("<<ComboboxSelected>>", lambda e: self.reload())
        self.reload(name, adopt)
        self.grab_set()

    def close(self):
        if not self.busy:
            super().close()

    def choose_root(self):
        value = filedialog.askdirectory(parent=self, title="选择空文件夹作为独立原件库")
        if value:
            self.custom = value
            self.reload()

    def folder(self):
        value = filedialog.askdirectory(parent=self, title="选择含 SKILL.md 的文件夹")
        if value:
            self.source.set(value)
            self.subdir.set("")

    def zip(self):
        value = filedialog.askopenfilename(parent=self, filetypes=[("ZIP", "*.zip")])
        if value:
            self.source.set(value)
            self.subdir.set("")

    def reload(self, name="", adopt=""):
        mode = self.mode.current()
        if mode >= 2:
            self.scope.current(0)
        pid = self.pids[self.scope.current()]
        self.scope.configure(state="disabled" if mode >= 2 else "readonly")
        self.files.pack_forget()
        self.selection.pack_forget()
        self.subline.pack_forget()
        self.ignore_btn.pack_forget()
        self.restore_btn.pack_forget()
        self.next.configure(state="disabled")
        self.choose.configure(state="disabled" if pid else "normal")
        for child in self.clients.winfo_children():
            child.destroy()
        self.checks.clear()
        try:
            self.lib = self.engine.library(pid, self.custom)
            self.root_label.configure(text=str(self.lib.root))
            self.records = self.lib.records()
            if self.records:
                self.choose.configure(state="disabled")
            self.items = self.lib.candidates(mode == 3) if mode >= 2 else self.records
        except Exception as exc:
            self.custom = ""
            self.status.configure(text=str(exc))
            return
        if mode == 0:
            self.files.pack(fill="x")
            self.subline.pack(fill="x")
        else:
            names = sorted(self.items)
            self.selection.configure(values=names)
            self.selection.pack(fill="x")
            if adopt:
                name = next((k for k, v in self.items.items() if v.id == adopt), "")
            self.selection.set(name if name in names else names[0] if names and not (adopt or name) else "")
            if mode >= 2:
                self.ignore_btn.configure(text="取消忽略" if mode == 3 else "忽略此技能")
                self.ignore_btn.pack(side="left")
        p = PALETTE
        for i, (aid, label) in enumerate(self.lib.destinations().items()):
            var = self.checks[aid] = tk.BooleanVar(self)
            tk.Checkbutton(self.clients, text=label, variable=var, font=FONT_SMALL, bg=p["panel"],
                           fg=p["text"], selectcolor=p["input_bg"], activebackground=p["panel"],
                           activeforeground=p["text"], highlightthickness=0, anchor="w").grid(
                               row=i//3, column=i%3, sticky="w", padx=(0, 25), pady=3)
        self.selected()

    def selected(self):
        mode = self.mode.current()
        item = self.items.get(self.selection.get()) if mode else None
        self.restore_btn.pack_forget()
        active = []
        if not mode:
            text = "粘贴公开 GitHub 地址，或选择文件夹、ZIP。多技能仓库可填写子目录。"
        elif not item:
            text = "当前没有符合条件的技能。"
        elif mode == 1:
            active = item["agents"]
            if item.get("adopted"):
                self.restore_btn.pack(side="left")
            text = f"版本 {item.get('version') or '未标注'}  ·  来源 {item.get('origin', '')}"
        else:
            active = [item.owner_id]
            text = "原件将备份并替换为链接。关闭窗口即可保持独立。" if mode == 2 else "忽略只隐藏导入候选，不修改客户端文件。"
        self.detail.configure(text=text[:145])
        self.ignore_btn.configure(state="normal" if item else "disabled")
        for aid, var in self.checks.items():
            var.set(aid in active)
        self.next.configure(state="normal" if mode == 0 or (item and mode != 3) else "disabled")
        self.note.configure(text=("项目 .agents/skills 可能被多个客户端读取。" if self.lib.project else
                                  "全局分配只建立客户端目录链接，不修改公共库。"))
        self.status.configure(text="未勾选时仅入库。调整分配会解除取消勾选的入口。" if mode < 2 else "仅处理你确认的独立原件。")

    def restore(self):
        name = self.selection.get()
        if not messagebox.askyesno("恢复独立原件", f"将 {name} 恢复到原客户端，并把库内副本留在备份目录。确定继续吗？",
                                   default="no", parent=self):
            return
        try:
            retained = self.lib.restore_independent(name)
            self.result = True
            messagebox.showinfo("原件已恢复", f"保留的副本位于 {retained}", parent=self)
            self.close()
        except Exception as exc:
            messagebox.showerror("无法恢复", str(exc), parent=self)

    def ignore(self):
        try:
            self.lib.ignore(self.items[self.selection.get()], self.mode.current() == 2)
            self.reload()
        except Exception as exc:
            messagebox.showerror("无法保存", str(exc), parent=self)

    def prepare(self):
        if self.busy:
            return
        mode = self.mode.current()
        lib = self.lib
        source = self.source.get() if mode == 0 else self.selection.get()
        adopt = ""
        if mode == 2:
            item = self.items[source]
            source, adopt = item.canonical_path, item.owner_id
        agents = [a for a, v in self.checks.items() if v.get()]
        self.busy = True
        self.attributes("-disabled", True)
        self.status.configure(text="正在读取来源并校验文件…")
        pool = ThreadPoolExecutor(max_workers=1)
        task = pool.submit(lib.prepare, "assign" if mode == 1 else "install", source,
                           self.subdir.get() if mode == 0 else "", agents, adopt)
        def done():
            if not task.done():
                self.after(100, done)
                return
            pool.shutdown(wait=False)
            self.attributes("-disabled", False)
            self.busy = False
            try:
                stack, plan = task.result()
                with stack:
                    if not messagebox.askyesno("确认分配" if mode == 1 else "确认安装",
                            plan.summary() + "\n\n仅安装可信来源。客户端可能执行技能附带的脚本。\n确定继续吗？",
                            icon="warning", default="no", parent=self):
                        return
                    lib.apply(plan)
                self.result = True
                messagebox.showinfo("已完成", f"{plan.name} 已保存。请在目标客户端新建会话，确认是否加载。", parent=self)
                self.close()
            except Exception as exc:
                messagebox.showerror("操作未完成", str(exc), parent=self)
            finally:
                if self.winfo_exists():
                    self.status.configure(text="请核对来源、安装位置和客户端。")
        self.after(100, done)
