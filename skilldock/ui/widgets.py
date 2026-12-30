"""自绘主题化弹出菜单（ThemedMenu）。

原因：Windows 上原生 tk.Menu 会忽略背景/前景配色（系统菜单绘制），在深色模式下会突兀地
保持浅色。这里用无边框 Toplevel + Label 实现轻量弹出菜单，颜色全部取自 PALETTE，
与右键菜单、预演/归档对话框保持一致。API 兼容本项目用到的 tk.Menu 子集：
add_command / add_separator / index("end") / tk_popup / grab_release / destroy。
"""
from __future__ import annotations

import time
import tkinter as tk
from typing import Any, Callable

from .theme import FONT_SMALL, PALETTE


class ThemedMenu(tk.Toplevel):
    def __init__(self, parent: tk.Misc, font: Any = FONT_SMALL):
        super().__init__(parent)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=PALETTE["border"])
        self._font = font
        self._items: list[tk.Widget] = []
        self._last_index = -1
        self._closed = False
        self._opened_at = 0.0
        self._frame = tk.Frame(self, bg=PALETTE["menu_bg"], padx=4, pady=4)
        self._frame.pack(fill="both", expand=True, padx=1, pady=1)
        self.bind("<Escape>", lambda _e: self._dismiss())
        self.bind("<ButtonPress-1>", self._on_click)
        self.bind("<FocusOut>", self._on_focus_out)

    # ---- 构建 ----
    def add_command(self, label: str, command: Callable[[], None] | None = None, state: str = "normal") -> int:
        self._last_index += 1
        p = PALETTE
        disabled = state == "disabled" or command is None
        fg = p["menu_disabled_fg"] if disabled else p["menu_fg"]
        item = tk.Label(
            self._frame,
            text=label,
            anchor="w",
            justify="left",
            padx=14,
            pady=6,
            bg=p["menu_bg"],
            fg=fg,
            font=self._font,
        )
        item.pack(fill="x")
        if not disabled:
            item.configure(cursor="hand2")
            item.bind("<Enter>", lambda _e, w=item: w.configure(bg=p["menu_active_bg"], fg=p["menu_active_fg"]))
            item.bind("<Leave>", lambda _e, w=item: w.configure(bg=p["menu_bg"], fg=p["menu_fg"]))
            item.bind("<ButtonRelease-1>", lambda _e, c=command: self._invoke(c))
        self._items.append(item)
        return self._last_index

    def add_separator(self) -> int:
        self._last_index += 1
        sep = tk.Frame(self._frame, bg=PALETTE["border"], height=1)
        sep.pack(fill="x", padx=6, pady=4)
        self._items.append(sep)
        return self._last_index

    def index(self, index: Any) -> int:
        if index == "end":
            return self._last_index
        if isinstance(index, int) and -len(self._items) <= index < len(self._items):
            return index
        raise tk.TclError(f"bad menu index {index!r}")

    # ---- 交互 ----
    def tk_popup(self, x: int, y: int, entry: str = "") -> None:
        self.update_idletasks()
        try:
            self._frame.update_idletasks()
            req_w = max(self.winfo_reqwidth(), self._frame.winfo_reqwidth() + 2)
            req_h = max(self.winfo_reqheight(), self._frame.winfo_reqheight() + 2)
        except tk.TclError:
            req_w, req_h = 220, 8
        width = max(req_w, 220)
        height = max(req_h, 18 * max(1, self._last_index + 1) + 8)
        try:
            screen_w = self.winfo_screenwidth()
            screen_h = self.winfo_screenheight()
        except tk.TclError:
            screen_w, screen_h = 1920, 1080
        x = min(max(0, int(x)), max(0, screen_w - width - 8))
        y = min(max(0, int(y)), max(0, screen_h - height - 60))
        self.geometry(f"{width}x{height}+{x}+{y}")
        self._opened_at = time.monotonic()
        self.deiconify()
        self.lift()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        try:
            self.focus_force()
        except tk.TclError:
            pass

    def _invoke(self, command: Callable[[], None]) -> None:
        self._dismiss()
        command()

    def _on_click(self, event: Any) -> None:
        # 点击落在菜单外（grab 会把外部点击送到本窗口）→ 关闭
        try:
            x0, y0 = self.winfo_rootx(), self.winfo_rooty()
            w, h = self.winfo_width(), self.winfo_height()
            if not (x0 <= event.x_root <= x0 + w and y0 <= event.y_root <= y0 + h):
                self._dismiss()
        except tk.TclError:
            self._dismiss()

    def _on_focus_out(self, _event: Any = None) -> None:
        # 刚弹出时的焦点切换可能触发一次 FocusOut，忽略 200ms 内的瞬时失焦
        if time.monotonic() - self._opened_at > 0.2:
            self._dismiss()

    def _dismiss(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.grab_release()
        try:
            self.destroy()
        except tk.TclError:
            pass

    def grab_release(self) -> None:
        try:
            super().grab_release()
        except Exception:
            pass

    def destroy(self) -> None:
        self._closed = True
        try:
            super().destroy()
        except tk.TclError:
            pass
