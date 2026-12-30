"""启动真实界面并截图（用于交付证据）。

用法：
  python scripts/capture_screenshots.py            # 浅色主题 01~09（原有交付截图）
  python scripts/capture_screenshots.py --dark     # 额外截取深色主题 dark_01~dark_09
  python scripts/capture_screenshots.py --dark-only

说明：
- 需要可用的桌面会话；会打开前台窗口并抓屏，请勿在游戏/全屏长测占用屏幕时运行。
- 本脚本使用系统临时目录里的独立偏好文件与显式 theme 参数，不读取也不修改真实 data/ui_preferences.json。
- 真实环境窗口只做只读盘点与预演计划截图，不执行任何写入。
- 模拟沙箱窗口会在 sandbox/demo 内执行一次 delete_public 演示并截图（可恢复，可丢弃）。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PIL import ImageGrab  # type: ignore

import tkinter as tk

from skilldock.config import load_config
from skilldock.domain.models import OperationRequest
from skilldock.engine import Engine
from skilldock.sandbox import seed_sandbox
from skilldock.ui import dialogs as ui_dialogs
from skilldock.ui.app import SkillDockApp, enable_dpi_awareness

SHOTS = os.path.join(ROOT, "docs", "screenshots")
os.makedirs(SHOTS, exist_ok=True)
enable_dpi_awareness()
CAPTURE_PREFS = os.path.join(tempfile.gettempdir(), "skilldock-capture-ui-preferences.json")


def grab_window(win: tk.Misc, filename: str, pad: int = 3) -> None:
    import ctypes

    win.update_idletasks()
    win.update()
    time.sleep(0.45)
    win.update()
    x, y = win.winfo_rootx(), win.winfo_rooty()
    w, h = win.winfo_width(), win.winfo_height()
    full = ImageGrab.grab(all_screens=True)
    vx = ctypes.windll.user32.GetSystemMetrics(76)
    vy = ctypes.windll.user32.GetSystemMetrics(77)
    left = max(0, x - pad - vx)
    top = max(0, y - pad - vy)
    right = min(full.width, x + w + pad - vx)
    bottom = min(full.height, y + h + pad - vy)
    if right <= left or bottom <= top:
        right, bottom = left + 1, top + 1
    img = full.crop((left, top, right, bottom))
    path = os.path.join(SHOTS, filename)
    img.save(path)
    print("saved", path, img.size, "win", (x, y, w, h), "virtual", (vx, vy, full.width, full.height))


def select_row(app: SkillDockApp, predicate) -> None:
    row = next(r for r in app._all_rows if predicate(r))
    iid = next(i for i, r in app._row_by_iid.items() if r.key == row.key)
    app.table.selection_set(iid)
    app.table.focus(iid)
    app.table.see(iid)
    app._on_table_select()
    app.root.update()


def capture_real(theme: str = "light", prefix: str = "") -> None:
    root = tk.Tk()
    eng = Engine(load_config())
    app = SkillDockApp(root, eng, theme=theme, preferences_path=CAPTURE_PREFS)
    root.update()
    root.lift()
    root.attributes("-topmost", True)
    app._init_sashes()
    root.update()
    grab_window(root, f"{prefix}01_real_overview.png")

    app.select_scope("public")
    root.update()
    select_row(app, lambda r: r.name == "demo-skill" and r.kind == "entity")
    grab_window(root, f"{prefix}02_real_public_detail_demo-skill.png")

    app.select_scope("agent:workbuddy")
    root.update()
    select_row(app, lambda r: r.kind == "link")
    grab_window(root, f"{prefix}03_real_workbuddy_links.png")

    # 真实环境预演：Codex 自有实体提升到公共库（只读预演，执行按钮禁用）
    app.select_scope("agent:codex")
    root.update()
    select_row(app, lambda r: r.kind == "entity" and r.name == "demo-own-skill")
    own_row = app._selected_row
    assert own_row is not None
    plan = eng.plan(OperationRequest(op="promote", entry_id=own_row.entry_id))
    dlg = app.open_plan_dialog(plan)
    root.update()
    dlg.lift()
    dlg.attributes("-topmost", True)
    grab_window(dlg, f"{prefix}04_real_promote_preview_readonly.png")
    dlg.close()
    root.update()
    root.attributes("-topmost", False)
    root.destroy()


def capture_sim(theme: str = "light", prefix: str = "") -> None:
    sim = os.path.join(ROOT, "sandbox", "demo")
    seed_sandbox(sim, reset=True)
    root = tk.Tk()
    eng = Engine(load_config(sim_root=sim))
    app = SkillDockApp(root, eng, theme=theme, preferences_path=CAPTURE_PREFS)
    root.update()
    root.lift()
    root.attributes("-topmost", True)
    app._init_sashes()
    root.update()
    grab_window(root, f"{prefix}05_sim_overview.png")

    app.select_scope("agent:workbuddy")
    root.update()
    select_row(app, lambda r: r.name == "broken-demo")
    grab_window(root, f"{prefix}06_sim_workbuddy_broken_link.png")

    # 模拟沙箱：删除公共原件 alpha 的预演计划（列出受影响 Agent 原生发现）
    alpha = next(r for r in eng.rows("public") if r.name == "alpha")
    plan = eng.plan(OperationRequest(op="delete_public", package_id=alpha.package_id))
    dlg = app.open_plan_dialog(plan)
    root.update()
    dlg.lift()
    dlg.attributes("-topmost", True)
    grab_window(dlg, f"{prefix}07_sim_delete_public_plan.png")

    # 在沙箱内执行（屏蔽弹窗以便截图）
    orig_info, orig_warn, orig_err = ui_dialogs.messagebox.showinfo, ui_dialogs.messagebox.showwarning, ui_dialogs.messagebox.showerror
    ui_dialogs.messagebox.showinfo = lambda *a, **k: "ok"  # type: ignore[assignment]
    ui_dialogs.messagebox.showwarning = lambda *a, **k: "ok"  # type: ignore[assignment]
    ui_dialogs.messagebox.showerror = lambda *a, **k: "ok"  # type: ignore[assignment]
    try:
        dlg._execute()
    finally:
        ui_dialogs.messagebox.showinfo, ui_dialogs.messagebox.showwarning, ui_dialogs.messagebox.showerror = orig_info, orig_warn, orig_err  # type: ignore[assignment]
    root.update()
    app.select_scope("overview")
    app.set_search("alpha")
    root.update()
    app.set_search("")
    app._init_sashes()
    root.update()
    grab_window(root, f"{prefix}08_sim_after_delete_public.png")

    # 归档与恢复对话框
    arch = ui_dialogs.open_archive_dialog(root, app)
    root.update()
    arch.lift()
    arch.attributes("-topmost", True)
    grab_window(arch, f"{prefix}09_sim_archive_dialog.png")
    arch.close()
    root.attributes("-topmost", False)
    root.destroy()


if __name__ == "__main__":
    args = [a.lower() for a in sys.argv[1:]]
    dark_only = "--dark-only" in args
    with_dark = "--dark" in args or dark_only
    if not dark_only:
        capture_real("light", "")
        capture_sim("light", "")
    if with_dark:
        capture_real("dark", "dark_")
        capture_sim("dark", "dark_")
    print("done")
