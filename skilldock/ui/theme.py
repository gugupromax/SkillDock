"""界面主题：颜色、字体与 ttk 样式（文件管理器风格，浅色工作区 + 深色顶栏）。"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

PALETTE: dict[str, str] = {
    "bg": "#F3F4F6",
    "panel": "#FFFFFF",
    "panel_alt": "#F9FAFB",
    "border": "#E5E7EB",
    "border_strong": "#D1D5DB",
    "text": "#111827",
    "muted": "#6B7280",
    "subtle": "#9CA3AF",
    "accent": "#2563EB",
    "accent_dark": "#1D4ED8",
    "accent_soft": "#DBEAFE",
    "header_bg": "#0F172A",
    "header_fg": "#F8FAFC",
    "header_sub": "#94A3B8",
    "danger": "#B91C1C",
    "danger_soft": "#FEE2E2",
    "warn": "#B45309",
    "warn_soft": "#FEF3C7",
    "ok": "#047857",
    "ok_soft": "#D1FAE5",
    "info": "#1D4ED8",
    "info_soft": "#DBEAFE",
    "select_bg": "#DBEAFE",
    "select_fg": "#111827",
    "row_odd": "#FAFAFB",
}

FONT_FAMILY = "Microsoft YaHei UI"
FONT_UI = (FONT_FAMILY, 10)
FONT_SMALL = (FONT_FAMILY, 9)
FONT_TINY = (FONT_FAMILY, 8)
FONT_BOLD = (FONT_FAMILY, 10, "bold")
FONT_TITLE = (FONT_FAMILY, 17, "bold")
FONT_SECTION = (FONT_FAMILY, 10, "bold")
FONT_DETAIL_TITLE = (FONT_FAMILY, 13, "bold")
FONT_MONO = ("Consolas", 9)

SEVERITY_COLORS = {
    "ok": (PALETTE["ok"], PALETTE["ok_soft"]),
    "error": (PALETTE["danger"], PALETTE["danger_soft"]),
    "warn": (PALETTE["warn"], PALETTE["warn_soft"]),
    "info": (PALETTE["info"], PALETTE["info_soft"]),
}


def apply_theme(root: tk.Misc) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    p = PALETTE
    root.configure(bg=p["bg"])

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
        padding=(7, 4),
        background=p["panel"],
        foreground=p["text"],
        bordercolor=p["border_strong"],
        lightcolor=p["panel"],
        darkcolor=p["panel"],
        focuscolor=p["panel"],
        relief="flat",
    )
    style.map(
        "TButton",
        background=[("active", "#EEF2F7"), ("disabled", p["panel_alt"])],
        foreground=[("disabled", p["subtle"])],
    )
    style.configure(
        "Accent.TButton",
        font=FONT_SMALL,
        padding=(10, 4),
        background=p["accent"],
        foreground="#FFFFFF",
        bordercolor=p["accent"],
        lightcolor=p["accent"],
        darkcolor=p["accent"],
        focuscolor=p["accent"],
    )
    style.map(
        "Accent.TButton",
        background=[("active", p["accent_dark"]), ("disabled", "#BFDBFE")],
        foreground=[("disabled", "#EFF6FF")],
    )
    style.configure(
        "Danger.TButton",
        font=FONT_SMALL,
        padding=(10, 4),
        background=p["danger"],
        foreground="#FFFFFF",
        bordercolor=p["danger"],
        lightcolor=p["danger"],
        darkcolor=p["danger"],
        focuscolor=p["danger"],
    )
    style.map("Danger.TButton", background=[("active", "#991B1B"), ("disabled", "#FCA5A5")])

    style.configure(
        "Treeview",
        background=p["panel"],
        fieldbackground=p["panel"],
        foreground=p["text"],
        rowheight=34,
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
        background="#F3F4F6",
        foreground=p["muted"],
        font=(FONT_FAMILY, 9, "bold"),
        relief="flat",
        padding=(8, 7),
        bordercolor=p["border"],
    )
    style.map("Treeview.Heading", background=[("active", "#E5E7EB")])
    style.configure("Treeview", borderwidth=0)

    style.configure(
        "TEntry",
        fieldbackground=p["panel"],
        foreground=p["text"],
        bordercolor=p["border_strong"],
        lightcolor=p["border_strong"],
        darkcolor=p["border_strong"],
        padding=5,
        font=FONT_SMALL,
    )
    style.configure(
        "TCombobox",
        fieldbackground=p["panel"],
        background=p["panel"],
        foreground=p["text"],
        arrowcolor=p["muted"],
        bordercolor=p["border_strong"],
        padding=4,
        font=FONT_SMALL,
    )
    style.configure("TPanedwindow", background=p["bg"])
    style.configure("Sash", sashthickness=4, gripcount=0, background=p["bg"])
    style.configure("Vertical.TScrollbar", background="#E5E7EB", troughcolor=p["panel"], bordercolor=p["panel"], arrowcolor=p["muted"])
    style.configure("Horizontal.TScrollbar", background="#E5E7EB", troughcolor=p["panel"], bordercolor=p["panel"], arrowcolor=p["muted"])
    try:
        style.configure("TSeparator", background=p["border"])
    except tk.TclError:
        pass
    return style
