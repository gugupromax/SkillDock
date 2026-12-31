"""界面主题：浅色 / 深色两套完整调色板与 ttk 样式。

设计约定：
- 深色模式不是简单反相：深灰层级背景（bg < panel_alt < panel < panel_hover / row_odd）、
  青绿（teal）主强调、琥珀（amber）状态提示，所有控件只使用 PALETTE 语义 token。
- PALETTE / SEVERITY_COLORS 是“同一字典对象被原地更新”，因此其他模块 `from .theme import PALETTE`
  持有的引用在切换主题后依然有效；界面通过重建主容器来应用新颜色。
- 字体不随主题变化；所有颜色均来自下方两套调色板，UI 代码中不写死十六进制颜色。
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

# ---------------------------------------------------------------------------
# 调色板（浅色 / 深色必须保持相同 key 集合；tests/test_theme.py 会校验）
# ---------------------------------------------------------------------------

LIGHT_PALETTE: dict[str, str] = {
    # 基础层级
    "bg": "#E7EBEF",
    "panel": "#FFFFFF",
    "panel_alt": "#F5F7F8",
    "panel_hover": "#F0F5F6",
    "border": "#E5E7EB",
    "border_strong": "#DCE2E6",
    # 文本
    "text": "#111827",
    "muted": "#5F6B7A",
    "subtle": "#657580",
    # 强调色（浅色沿用蓝色）
    "accent": "#007262",
    "accent_hover": "#005C50",
    "accent_fill": "#007262",
    "accent_fill_hover": "#005C50",
    "on_accent": "#FFFFFF",
    "accent_soft": "#DDF3EF",
    "accent_soft_fg": "#006455",
    "heading": "#006D61",
    # 顶栏
    "header_bg": "#F8FAFB",
    "header_fg": "#182429",
    "header_sub": "#51636B",
    "header_line": "#0F172A",
    "header_btn_bg": "#F8FAFB",
    "header_btn_fg": "#34474F",
    "header_btn_hover": "#E5ECF0",
    # 输入 / 下拉
    "input_bg": "#FFFFFF",
    "input_fg": "#111827",
    "input_border": "#D1D5DB",
    "input_focus": "#007262",
    "placeholder": "#5D6C75",
    # 菜单（自绘 ThemedMenu）
    "menu_bg": "#FFFFFF",
    "menu_fg": "#111827",
    "menu_active_bg": "#DBEAFE",
    "menu_active_fg": "#111827",
    "menu_disabled_fg": "#9CA3AF",
    # 只读预览
    "preview_bg": "#FBFCFD",
    "preview_border": "#E5E7EB",
    # 表格 / 选择
    "select_bg": "#D8EFEA",
    "select_fg": "#064B43",
    "row_odd": "#FFFFFF",
    "row_even": "#FFFFFF",
    "table_head_bg": "#F6F8F9",
    "table_head_fg": "#53616B",
    "table_head_hover": "#E5E7EB",
    # 滚动条
    "scroll_bg": "#E5E7EB",
    "scroll_trough": "#FFFFFF",
    "scroll_arrow": "#6B7280",
    # 按钮
    "btn_bg": "#F4F6F7",
    "btn_fg": "#111827",
    "btn_hover": "#E6ECEE",
    "btn_disabled_bg": "#F9FAFB",
    "btn_disabled_fg": "#9CA3AF",
    # 语义状态（琥珀/红/绿/蓝）
    "danger": "#B91C1C",
    "danger_soft": "#FEE2E2",
    "danger_fill": "#DC2626",
    "danger_fill_hover": "#B91C1C",
    "on_danger": "#FFFFFF",
    "warn": "#A84B06",
    "warn_soft": "#FEF3C7",
    "ok": "#047857",
    "ok_soft": "#D1FAE5",
    "info": "#005C50",
    "info_soft": "#DBEAFE",
    # 严重度标签（胶囊）
    "severity_ok_fg": "#047857",
    "severity_ok_bg": "#D1FAE5",
    "severity_warn_fg": "#B45309",
    "severity_warn_bg": "#FEF3C7",
    "severity_error_fg": "#B91C1C",
    "severity_error_bg": "#FEE2E2",
    "severity_info_fg": "#005C50",
    "severity_info_bg": "#DBEAFE",
    # 顶栏模式徽章
    "mode_sandbox_bg": "#065F46",
    "mode_sandbox_fg": "#D1FAE5",
    "mode_real_bg": "#92400E",
    "mode_real_fg": "#FEF3C7",
}

DARK_PALETTE: dict[str, str] = {
    # 深灰层级：窗口底 < 状态栏 < 面板 < 悬停/奇数行
    "bg": "#2A2D32",
    "panel": "#191B20",
    "panel_alt": "#14161A",
    "panel_hover": "#23272D",
    "border": "#2B2F35",
    "border_strong": "#373D43",
    # 文本：主文本偏冷白，次文本保持足够对比度
    "text": "#E0E4E9",
    "muted": "#ADB5C0",
    "subtle": "#959FAA",
    # 青绿强调
    "accent": "#57D7BB",
    "accent_hover": "#5EEAD4",
    "accent_fill": "#116C5E",
    "accent_fill_hover": "#115E59",
    "on_accent": "#F0FDFA",
    "accent_soft": "#203F3B",
    "accent_soft_fg": "#81E1C9",
    "heading": "#88DDCB",
    # 顶栏：比窗口更深，底边一条低饱和青绿线作为强调
    "header_bg": "#121418",
    "header_fg": "#F2F4F6",
    "header_sub": "#A6AEB7",
    "header_line": "#115E59",
    "header_btn_bg": "#121418",
    "header_btn_fg": "#C2C9D2",
    "header_btn_hover": "#2A2E35",
    # 输入 / 下拉
    "input_bg": "#202329",
    "input_fg": "#EFF2F6",
    "input_border": "#34393F",
    "input_focus": "#2DD4BF",
    "placeholder": "#99A3AF",
    # 菜单：自绘深色弹出层，悬停为深青绿
    "menu_bg": "#202329",
    "menu_fg": "#EBEFF1",
    "menu_active_bg": "#134E4A",
    "menu_active_fg": "#F0FDFA",
    "menu_disabled_fg": "#6F7F8F",
    # 只读预览（比面板更深一档，像代码查看器）
    "preview_bg": "#15171B",
    "preview_border": "#2A3340",
    # 表格 / 选择：选中态用深青绿而不是亮蓝
    "select_bg": "#20423F",
    "select_fg": "#E5FFF8",
    "row_odd": "#191B20",
    "row_even": "#191B20",
    "table_head_bg": "#1F2228",
    "table_head_fg": "#B3BBC5",
    "table_head_hover": "#26303C",
    # 滚动条
    "scroll_bg": "#393D45",
    "scroll_trough": "#191B20",
    "scroll_arrow": "#9BAAB8",
    # 按钮
    "btn_bg": "#25282E",
    "btn_fg": "#E7EEF5",
    "btn_hover": "#30353D",
    "btn_disabled_bg": "#191B20",
    "btn_disabled_fg": "#8893A2",
    # 语义状态：琥珀色提示、柔和红、青绿成功、青绿信息
    "danger": "#F87171",
    "danger_soft": "#3A1A1E",
    "danger_fill": "#B91C1C",
    "danger_fill_hover": "#991B1B",
    "on_danger": "#FEE2E2",
    "warn": "#EAC17A",
    "warn_soft": "#3A2A0E",
    "ok": "#34D399",
    "ok_soft": "#0F2F26",
    "info": "#9DC1E7",
    "info_soft": "#0E3B36",
    # 严重度标签（胶囊）
    "severity_ok_fg": "#34D399",
    "severity_ok_bg": "#0F2F26",
    "severity_warn_fg": "#FBBF24",
    "severity_warn_bg": "#3A2A0E",
    "severity_error_fg": "#F87171",
    "severity_error_bg": "#3A1A1E",
    "severity_info_fg": "#5EEAD4",
    "severity_info_bg": "#0E3B36",
    # 顶栏模式徽章
    "mode_sandbox_bg": "#0F3D33",
    "mode_sandbox_fg": "#A7F3D0",
    "mode_real_bg": "#3A2A0E",
    "mode_real_fg": "#FCD34D",
}

THEMES: dict[str, dict[str, str]] = {"light": LIGHT_PALETTE, "dark": DARK_PALETTE}
THEME_LABELS: dict[str, str] = {"light": "浅色", "dark": "深色"}
DEFAULT_THEME = "dark"

# 这两个字典对象必须保持不变（原地更新），外部模块按引用导入。
PALETTE: dict[str, str] = {}
SEVERITY_COLORS: dict[str, tuple[str, str]] = {}
_current_theme: str = DEFAULT_THEME


def _refresh_derived() -> None:
    SEVERITY_COLORS.clear()
    SEVERITY_COLORS.update(
        {
            "ok": (PALETTE["severity_ok_fg"], PALETTE["severity_ok_bg"]),
            "error": (PALETTE["severity_error_fg"], PALETTE["severity_error_bg"]),
            "warn": (PALETTE["severity_warn_fg"], PALETTE["severity_warn_bg"]),
            "info": (PALETTE["severity_info_fg"], PALETTE["severity_info_bg"]),
        }
    )


def set_theme(name: str) -> str:
    """切换当前主题（light / dark），原地更新共享调色板。未知名称退回默认主题。"""
    global _current_theme
    key = name if name in THEMES else DEFAULT_THEME
    _current_theme = key
    PALETTE.clear()
    PALETTE.update(THEMES[key])
    _refresh_derived()
    return key


def get_theme() -> str:
    return _current_theme


def is_dark() -> bool:
    return _current_theme == "dark"


# ---------------------------------------------------------------------------
# 字体
# ---------------------------------------------------------------------------

FONT_FAMILY = "Microsoft YaHei UI"
FONT_UI = (FONT_FAMILY, 10)
FONT_SMALL = (FONT_FAMILY, -14)
FONT_TINY = (FONT_FAMILY, -12)
FONT_BOLD = (FONT_FAMILY, -14, "bold")
FONT_TITLE = ("Segoe UI", -20, "bold")
FONT_SECTION = (FONT_FAMILY, -16, "bold")
FONT_DETAIL_TITLE = ("Microsoft YaHei UI", -18, "bold")
FONT_MONO = ("Consolas", -14)

# 初始化默认（浅色）调色板
set_theme(DEFAULT_THEME)


# ---------------------------------------------------------------------------
# ttk 样式（每次切换主题后重新调用）
# ---------------------------------------------------------------------------

def apply_theme(root: tk.Misc) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    p = PALETTE
    root.configure(bg=p["bg"])

    # 下拉框弹出列表（Tk Listbox）与任何仍使用原生 Menu 的地方尽量跟随主题
    try:
        root.option_add("*TCombobox*Listbox.background", p["menu_bg"])
        root.option_add("*TCombobox*Listbox.foreground", p["menu_fg"])
        root.option_add("*TCombobox*Listbox.selectBackground", p["menu_active_bg"])
        root.option_add("*TCombobox*Listbox.selectForeground", p["menu_active_fg"])
        root.option_add("*TCombobox*Listbox.font", FONT_SMALL)
        root.option_add("*Menu.background", p["menu_bg"])
        root.option_add("*Menu.foreground", p["menu_fg"])
        root.option_add("*Menu.activeBackground", p["menu_active_bg"])
        root.option_add("*Menu.activeForeground", p["menu_active_fg"])
        root.option_add("*Menu.disabledForeground", p["menu_disabled_fg"])
    except tk.TclError:
        pass

    style.configure(".", font=FONT_SMALL, background=p["bg"], foreground=p["text"])
    style.configure("TFrame", background=p["bg"])
    style.configure("Panel.TFrame", background=p["panel"])
    style.configure("Alt.TFrame", background=p["panel_alt"])
    style.configure("TLabel", background=p["bg"], foreground=p["text"], font=FONT_SMALL)
    style.configure("Panel.TLabel", background=p["panel"], foreground=p["text"], font=FONT_SMALL)
    style.configure("PanelMuted.TLabel", background=p["panel"], foreground=p["muted"], font=FONT_SMALL)
    style.configure("PanelTitle.TLabel", background=p["panel"], foreground=p["text"], font=FONT_BOLD)
    style.configure("Muted.TLabel", background=p["bg"], foreground=p["muted"], font=FONT_SMALL)

    style.configure(
        "TButton",
        font=FONT_SMALL,
        padding=(8, 5), width=0,
        background=p["btn_bg"],
        foreground=p["btn_fg"],
        bordercolor=p["border_strong"],
        lightcolor=p["btn_bg"],
        darkcolor=p["btn_bg"],
        focuscolor=p["btn_bg"],
        relief="flat",
    )
    style.map(
        "TButton",
        background=[("active", p["btn_hover"]), ("disabled", p["btn_disabled_bg"])],
        foreground=[("disabled", p["btn_disabled_fg"])],
        bordercolor=[("disabled", p["border"])],
    )
    style.configure(
        "Accent.TButton",
        font=FONT_SMALL,
        padding=(10, 5), width=0,
        background=p["accent_fill"],
        foreground=p["on_accent"],
        bordercolor=p["accent_fill"],
        lightcolor=p["accent_fill"],
        darkcolor=p["accent_fill"],
        focuscolor=p["accent_fill"],
    )
    style.map(
        "Accent.TButton",
        background=[("active", p["accent_fill_hover"]), ("disabled", p["accent_soft"])],
        foreground=[("disabled", p["muted"])],
        bordercolor=[("disabled", p["border"])],
    )
    style.configure(
        "Danger.TButton",
        font=FONT_SMALL,
        padding=(10, 5), width=0,
        background=p["danger_fill"],
        foreground=p["on_danger"],
        bordercolor=p["danger_fill"],
        lightcolor=p["danger_fill"],
        darkcolor=p["danger_fill"],
        focuscolor=p["danger_fill"],
    )
    style.map(
        "Danger.TButton",
        background=[("active", p["danger_fill_hover"]), ("disabled", p["danger_soft"])],
        foreground=[("disabled", p["muted"])],
    )

    style.configure(
        "Treeview",
        background=p["panel"],
        fieldbackground=p["panel"],
        foreground=p["text"],
        rowheight=33,
        font=FONT_SMALL,
        borderwidth=0,
        relief="flat",
    )
    style.map(
        "Treeview",
        background=[("selected", p["select_bg"])],
        foreground=[("selected", p["select_fg"])],
    )
    style.configure(
        "Treeview.Heading",
        background=p["table_head_bg"],
        foreground=p["table_head_fg"],
        font=FONT_TINY,
        relief="flat",
        padding=(6, 8),
        bordercolor=p["border"],
    )
    style.map("Treeview.Heading", background=[("active", p["table_head_hover"])])

    style.configure(
        "TEntry",
        fieldbackground=p["input_bg"],
        foreground=p["input_fg"],
        bordercolor=p["input_border"],
        lightcolor=p["input_border"],
        darkcolor=p["input_border"],
        padding=(6, 5), arrowsize=12,
        font=FONT_SMALL,
    )
    style.map("TEntry", fieldbackground=[("readonly", p["input_bg"])], foreground=[("readonly", p["input_fg"])])

    style.configure(
        "TCombobox",
        fieldbackground=p["input_bg"],
        background=p["btn_bg"],
        foreground=p["input_fg"],
        arrowcolor=p["scroll_arrow"],
        bordercolor=p["input_border"],
        lightcolor=p["input_border"],
        darkcolor=p["input_border"],
        padding=4,
        font=FONT_SMALL,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", p["input_bg"]), ("disabled", p["btn_disabled_bg"])],
        foreground=[("readonly", p["input_fg"]), ("disabled", p["btn_disabled_fg"])],
        selectbackground=[("readonly", p["select_bg"])],
        selectforeground=[("readonly", p["select_fg"])],
        background=[("active", p["btn_hover"]), ("readonly", p["btn_bg"])],
        bordercolor=[("focus", p["input_focus"])],
    )

    style.configure("TPanedwindow", background=p["bg"])
    style.configure("Sash", sashthickness=2, gripcount=0, background=p["border"])
    for orient in ("Vertical", "Horizontal"):
        style.configure(
            f"{orient}.TScrollbar",
            arrowsize=9, gripcount=0, width=9,
            background=p["scroll_bg"],
            troughcolor=p["scroll_trough"],
            bordercolor=p["scroll_trough"],
            lightcolor=p["scroll_bg"],
            darkcolor=p["scroll_bg"],
            arrowcolor=p["scroll_arrow"],
        )
        style.map(f"{orient}.TScrollbar", background=[("active", p["border_strong"])])
    try:
        style.configure("TSeparator", background=p["border"])
    except tk.TclError:
        pass
    style.layout("Treeview", [("Treeview.treearea", {"sticky":"nswe"})])
    style.layout("Treeview.Heading", [("Treeheading.cell", {"sticky":"nswe"}),
                  ("Treeheading.padding", {"sticky":"nswe","children":[("Treeheading.text", {"sticky":"we"})]})])
    style.configure("Nav.Treeview", background=p["panel_alt"], fieldbackground=p["panel_alt"],
                    foreground=p["text"], rowheight=36, indent=9, font=FONT_SMALL)
    style.map("Nav.Treeview", background=[("selected",p["accent_soft"])],
              foreground=[("selected",p["accent_soft_fg"])])
    for orient in ("Vertical","Horizontal"):
        style.layout(f"{orient}.TScrollbar", [(f"{orient}.Scrollbar.trough", {
            "sticky":"nswe", "children":[(f"{orient}.Scrollbar.thumb", {"sticky":"nswe"})]})])
    return style


def severity_colors(severity: str) -> tuple[str, str]:
    """返回（前景色，背景色）；未知严重度退回 info。"""
    return SEVERITY_COLORS.get(severity, SEVERITY_COLORS["info"])

def apply_window_frame(window: tk.Tk | tk.Toplevel) -> None:
    """Keep the native resize frame, caption buttons and Windows snap support."""
    if window.tk.call("tk", "windowingsystem") != "win32":
        return
    import ctypes as ct
    from ctypes import wintypes as wt

    try:
        ancestor = ct.windll.user32.GetAncestor
        ancestor.argtypes = [wt.HWND, wt.UINT]
        ancestor.restype = wt.HWND
        hwnd = ancestor(window.winfo_id(), 2)  # GA_ROOT, not the dialog owner
        if not hwnd:
            return
        set_attr = ct.windll.dwmapi.DwmSetWindowAttribute
        set_attr.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]
        set_attr.restype = ct.c_long

        def put(attribute, value):
            data = wt.DWORD(value)
            return set_attr(hwnd, attribute, ct.byref(data), ct.sizeof(data))

        dark = int(get_theme() == "dark")
        if put(20, dark) != 0:  # DWMWA_USE_IMMERSIVE_DARK_MODE
            put(19, dark)  # Older Windows 10
        # Windows 11 border, caption and caption text. Older builds ignore these.
        for attr, key in ((34, "border"), (35, "header_bg"), (36, "header_fg")):
            rgb = bytes.fromhex(PALETTE[key][1:])
            put(attr, int.from_bytes(rgb, "little"))  # COLORREF
    except (AttributeError, OSError, tk.TclError):
        return
