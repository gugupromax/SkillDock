"""主题调色板、偏好持久化与界面代码一致性测试（纯 Python，不创建任何 Tk 窗口）。

在屏幕被占用、不能打开前台窗口时也能后台验证主题逻辑；真实窗口渲染与交互见 HANDOFF 未验项。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from types import SimpleNamespace

from skilldock.ui import preferences as prefs
from skilldock.ui import theme as ui_theme

UI_DIR = os.path.dirname(ui_theme.__file__)


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _luminance(hex_color: str) -> float:
    r, g, b = (c / 255.0 for c in _rgb(hex_color))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _contrast(fg: str, bg: str) -> float:
    la, lb = _luminance(fg), _luminance(bg)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


class ThemePaletteTests(unittest.TestCase):
    def setUp(self) -> None:
        ui_theme.set_theme("light")

    def tearDown(self) -> None:
        ui_theme.set_theme("light")

    def test_both_themes_share_same_keys_and_valid_hex(self) -> None:
        self.assertEqual(set(ui_theme.LIGHT_PALETTE), set(ui_theme.DARK_PALETTE))
        self.assertEqual(set(ui_theme.THEMES), {"light", "dark"})
        for name, palette in ui_theme.THEMES.items():
            for key, value in palette.items():
                self.assertRegex(value, r"^#[0-9A-Fa-f]{6}$", f"{name}.{key}={value!r}")

    def test_palette_objects_are_updated_in_place(self) -> None:
        palette = ui_theme.PALETTE
        severity = ui_theme.SEVERITY_COLORS
        ui_theme.set_theme("dark")
        self.assertIs(ui_theme.PALETTE, palette)
        self.assertIs(ui_theme.SEVERITY_COLORS, severity)
        self.assertEqual(palette["bg"], ui_theme.DARK_PALETTE["bg"])
        self.assertEqual(
            severity["warn"],
            (ui_theme.DARK_PALETTE["severity_warn_fg"], ui_theme.DARK_PALETTE["severity_warn_bg"]),
        )
        ui_theme.set_theme("light")
        self.assertEqual(palette["bg"], ui_theme.LIGHT_PALETTE["bg"])
        self.assertEqual(ui_theme.get_theme(), "light")
        self.assertFalse(ui_theme.is_dark())

    def test_unknown_theme_falls_back_to_default(self) -> None:
        self.assertEqual(ui_theme.set_theme("solarized"), "dark")
        self.assertEqual(ui_theme.get_theme(), "dark")
        ui_theme.set_theme("dark")
        self.assertEqual(ui_theme.get_theme(), "dark")
        self.assertTrue(ui_theme.is_dark())
        self.assertEqual(ui_theme.set_theme(None), "dark")  # type: ignore[arg-type]

    def test_dark_theme_is_designed_not_inverted(self) -> None:
        light, dark = ui_theme.LIGHT_PALETTE, ui_theme.DARK_PALETTE
        # 深色背景层级确实比浅色暗，且保持深灰而不是亮色反相
        self.assertLess(_luminance(dark["bg"]), _luminance(light["bg"]))
        self.assertLess(_luminance(dark["panel"]), _luminance(light["panel"]))
        for key in ("bg", "panel", "panel_alt", "panel_hover", "preview_bg", "menu_bg", "input_bg"):
            self.assertLess(_luminance(dark[key]), 0.06, f"dark.{key} 应保持深灰背景")
        # 深色强调色为青绿（G、B 明显高于 R）
        for key in ("accent", "heading", "accent_soft_fg", "info"):
            r, g, b = _rgb(dark[key])
            self.assertGreater(g, r, f"dark.{key} 应为青绿系")
            self.assertGreater(b, r, f"dark.{key} 应为青绿系")
        # 深色状态提示为琥珀（R > G > B）
        for key in ("warn", "severity_warn_fg"):
            r, g, b = _rgb(dark[key])
            self.assertGreater(r, g, f"dark.{key} 应为琥珀色")
            self.assertGreater(g, b, f"dark.{key} 应为琥珀色")
        # 深色不是浅色的简单反相：两套调色板所有同名 token 均不相同
        for key in light:
            self.assertNotEqual(light[key].upper(), dark[key].upper(), f"token {key} 不应直接沿用浅色值")

    def test_key_contrast_pairs(self) -> None:
        for name, p in ui_theme.THEMES.items():
            pairs = [
                ("text/panel", p["text"], p["panel"], 7.0),
                ("text/bg", p["text"], p["bg"], 7.0),
                ("muted/panel", p["muted"], p["panel"], 4.5),
                ("muted/bg", p["muted"], p["bg"], 4.5),
                ("subtle/panel", p["subtle"], p["panel"], 2.5),
                ("accent/panel", p["accent"], p["panel"], 4.5),
                ("heading/panel", p["heading"], p["panel"], 4.5),
                ("placeholder/input_bg", p["placeholder"], p["input_bg"], 4.5),
                ("menu_fg/menu_bg", p["menu_fg"], p["menu_bg"], 7.0),
                ("menu_active_fg/menu_active_bg", p["menu_active_fg"], p["menu_active_bg"], 4.5),
                ("select_fg/select_bg", p["select_fg"], p["select_bg"], 4.5),
                ("on_accent/accent_fill", p["on_accent"], p["accent_fill"], 4.5),
                ("on_danger/danger_fill", p["on_danger"], p["danger_fill"], 4.5),
                ("warn/warn_soft", p["warn"], p["warn_soft"], 4.5),
                ("danger/danger_soft", p["danger"], p["danger_soft"], 4.5),
                ("ok/ok_soft", p["ok"], p["ok_soft"], 4.5),
                ("info/info_soft", p["info"], p["info_soft"], 4.5),
                ("severity_warn_fg/severity_warn_bg", p["severity_warn_fg"], p["severity_warn_bg"], 4.5),
                ("severity_error_fg/severity_error_bg", p["severity_error_fg"], p["severity_error_bg"], 4.5),
                ("severity_ok_fg/severity_ok_bg", p["severity_ok_fg"], p["severity_ok_bg"], 4.5),
                ("severity_info_fg/severity_info_bg", p["severity_info_fg"], p["severity_info_bg"], 4.5),
                ("table_head_fg/table_head_bg", p["table_head_fg"], p["table_head_bg"], 4.5),
                ("header_fg/header_bg", p["header_fg"], p["header_bg"], 7.0),
                ("header_sub/header_bg", p["header_sub"], p["header_bg"], 4.5),
                ("header_btn_fg/header_btn_bg", p["header_btn_fg"], p["header_btn_bg"], 7.0),
                ("mode_sandbox_fg/mode_sandbox_bg", p["mode_sandbox_fg"], p["mode_sandbox_bg"], 4.5),
                ("mode_real_fg/mode_real_bg", p["mode_real_fg"], p["mode_real_bg"], 4.5),
                ("btn_fg/btn_bg", p["btn_fg"], p["btn_bg"], 7.0),
                ("text/preview_bg", p["text"], p["preview_bg"], 7.0),
                ("text/row_odd", p["text"], p["row_odd"], 7.0),
                ("text/row_even", p["text"], p["row_even"], 7.0),
                ("danger/panel", p["danger"], p["panel"], 4.5),
                ("warn/panel", p["warn"], p["panel"], 4.5),
                ("ok/panel", p["ok"], p["panel"], 4.5),
            ]
            for label, fg, bg, minimum in pairs:
                ratio = _contrast(fg, bg)
                self.assertGreaterEqual(ratio, minimum, f"{name} {label}: {fg} on {bg} = {ratio:.2f} < {minimum}")

    def test_severity_labels_follow_theme(self) -> None:
        ui_theme.set_theme("dark")
        self.assertEqual(ui_theme.severity_colors("warn"), ("#FBBF24", "#3A2A0E"))
        self.assertEqual(ui_theme.severity_colors("unknown-severity"), ui_theme.severity_colors("info"))
        ui_theme.set_theme("light")
        self.assertEqual(ui_theme.severity_colors("ok"), ("#047857", "#D1FAE5"))


class ThemePreferenceTests(unittest.TestCase):
    def test_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="skilldock-prefs-") as td:
            path = os.path.join(td, "nested", prefs.PREFERENCES_FILENAME)
            self.assertIsNone(prefs.load_theme_preference(path))
            self.assertEqual(prefs.save_theme_preference(path, "dark"), "dark")
            self.assertTrue(os.path.isfile(path))
            self.assertFalse(os.path.exists(path + ".tmp"))
            self.assertEqual(prefs.load_theme_preference(path), "dark")
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["theme"], "dark")
            self.assertIn("updated_at", data)
            # 再切回浅色
            self.assertEqual(prefs.save_theme_preference(path, "light"), "light")
            self.assertEqual(prefs.load_theme_preference(path), "light")

    def test_invalid_preference_falls_back(self) -> None:
        with tempfile.TemporaryDirectory(prefix="skilldock-prefs-") as td:
            bad_json = os.path.join(td, "bad.json")
            with open(bad_json, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            self.assertIsNone(prefs.load_theme_preference(bad_json))
            self.assertEqual(prefs.resolve_initial_theme(bad_json), "dark")

            bad_value = os.path.join(td, "value.json")
            with open(bad_value, "w", encoding="utf-8") as fh:
                json.dump({"theme": "neon"}, fh)
            self.assertIsNone(prefs.load_theme_preference(bad_value))
            self.assertEqual(prefs.resolve_initial_theme(bad_value), "dark")
            self.assertEqual(prefs.resolve_initial_theme(bad_value, override="dark"), "dark")

    def test_save_rejects_invalid_theme(self) -> None:
        with tempfile.TemporaryDirectory(prefix="skilldock-prefs-") as td:
            path = os.path.join(td, "ui.json")
            with self.assertRaises(ValueError):
                prefs.save_theme_preference(path, "neon")
            with self.assertRaises(ValueError):
                prefs.save_theme_preference("", "dark")
            self.assertFalse(os.path.exists(path))

    def test_resolve_initial_theme_precedence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="skilldock-prefs-") as td:
            path = os.path.join(td, "ui.json")
            # 无偏好 → 默认深色
            self.assertEqual(prefs.resolve_initial_theme(path), "dark")
            # 已保存偏好生效
            prefs.save_theme_preference(path, "dark")
            self.assertEqual(prefs.resolve_initial_theme(path), "dark")
            # 显式参数优先（如 --theme light）
            self.assertEqual(prefs.resolve_initial_theme(path, override="light"), "light")
            self.assertEqual(prefs.resolve_initial_theme(path, override="dark"), "dark")
            # 非法 override 退回已保存偏好
            self.assertEqual(prefs.resolve_initial_theme(path, override="neon"), "dark")

    def test_toggle_helpers(self) -> None:
        self.assertEqual(prefs.next_theme("light"), "dark")
        self.assertEqual(prefs.next_theme("dark"), "light")
        self.assertEqual(prefs.theme_label("dark"), "深色")
        self.assertEqual(prefs.theme_label("light"), "浅色")
        self.assertEqual(prefs.toggle_button_text("light"), "切换到深色")
        self.assertEqual(prefs.toggle_button_text("dark"), "切换到浅色")
        self.assertEqual(prefs.normalize_theme(" DARK "), "dark")
        self.assertIsNone(prefs.normalize_theme(123))

    def test_preferences_path_uses_engine_data_dir(self) -> None:
        with tempfile.TemporaryDirectory(prefix="skilldock-prefs-") as td:
            fake_engine = SimpleNamespace(cfg=SimpleNamespace(data_dir=td))
            self.assertEqual(prefs.preferences_path(fake_engine), os.path.join(td, prefs.PREFERENCES_FILENAME))
            fake_no_dir = SimpleNamespace(cfg=SimpleNamespace(data_dir=""))
            self.assertEqual(prefs.preferences_path(fake_no_dir), os.path.join(".", prefs.PREFERENCES_FILENAME))

    def test_preferences_path_for_real_and_sandbox_config(self) -> None:
        from skilldock.config import load_config

        real = load_config()
        real_path = prefs.preferences_path(SimpleNamespace(cfg=real))
        self.assertTrue(real_path.replace("\\", "/").endswith("/data/" + prefs.PREFERENCES_FILENAME), real_path)
        with tempfile.TemporaryDirectory(prefix="skilldock-prefs-sim-") as td:
            sandbox = load_config(sim_root=td)
            sandbox_path = prefs.preferences_path(SimpleNamespace(cfg=sandbox))
            self.assertEqual(sandbox_path, os.path.join(sandbox.data_dir, prefs.PREFERENCES_FILENAME))
            self.assertIn(".skilldock", sandbox_path)
            # 沙箱偏好读写只落在临时目录内
            self.assertEqual(prefs.save_theme_preference(sandbox_path, "dark"), "dark")
            self.assertEqual(prefs.load_theme_preference(sandbox_path), "dark")
            self.assertTrue(sandbox_path.startswith(td))


class _RecordingStyle:
    """替代 ttk.Style 的记录器：用于在没有 Tk 窗口时验证 apply_theme 的样式配置。"""

    def __init__(self, root=None):
        self.theme = None
        self.layouts = {}
        self.configure_calls: list[tuple[str, dict]] = []
        self.map_calls: list[tuple[str, dict]] = []

    def layout(self, name, elements):
        self.layouts[name] = elements

    def theme_use(self, name: str) -> None:
        self.theme = name

    def configure(self, name: str, **kw) -> None:
        self.configure_calls.append((name, kw))

    def map(self, name: str, **kw) -> None:
        self.map_calls.append((name, kw))


class _FakeRoot:
    def __init__(self) -> None:
        self.bg: str | None = None
        self.options: dict[str, str] = {}

    def configure(self, **kw) -> None:
        if "bg" in kw:
            self.bg = kw["bg"]

    def option_add(self, pattern: str, value) -> None:
        self.options[pattern] = value


class ApplyThemeBackgroundTests(unittest.TestCase):
    """不创建任何 Tk 窗口，验证深浅两套主题的 ttk/选项数据库配置确实被正确套用。"""

    def _apply(self, theme_name: str):
        fake_style = _RecordingStyle()
        fake_root = _FakeRoot()
        original_style = ui_theme.ttk.Style
        ui_theme.ttk.Style = lambda root: fake_style  # type: ignore[assignment]
        try:
            ui_theme.set_theme(theme_name)
            ui_theme.apply_theme(fake_root)  # type: ignore[arg-type]
        finally:
            ui_theme.ttk.Style = original_style  # type: ignore[assignment]
            ui_theme.set_theme("light")
        return fake_style, fake_root

    @staticmethod
    def _last(style: _RecordingStyle, widget: str) -> dict:
        found = [kw for name, kw in style.configure_calls if name == widget]
        return found[-1] if found else {}

    @staticmethod
    def _maps(style: _RecordingStyle, widget: str) -> dict:
        merged: dict = {}
        for name, kw in style.map_calls:
            if name == widget:
                merged.update(kw)
        return merged

    def test_apply_theme_configures_all_widgets_for_both_themes(self) -> None:
        snapshots: dict[str, dict] = {}
        for name in ("light", "dark"):
            style, root = self._apply(name)
            p = ui_theme.THEMES[name]
            self.assertEqual(root.bg, p["bg"])
            self.assertEqual(style.theme, "clam")
            tv = self._last(style, "Treeview")
            self.assertEqual(tv["background"], p["panel"])
            self.assertEqual(tv["foreground"], p["text"])
            self.assertEqual(tv["fieldbackground"], p["panel"])
            self.assertEqual(self._maps(style, "Treeview")["background"][0], ("selected", p["select_bg"]))
            self.assertEqual(self._maps(style, "Treeview")["foreground"][0], ("selected", p["select_fg"]))
            head = self._last(style, "Treeview.Heading")
            self.assertEqual(head["background"], p["table_head_bg"])
            self.assertEqual(head["foreground"], p["table_head_fg"])
            self.assertEqual(self._maps(style, "Treeview.Heading")["background"][0], ("active", p["table_head_hover"]))
            btn = self._last(style, "TButton")
            self.assertEqual(btn["background"], p["btn_bg"])
            self.assertEqual(btn["foreground"], p["btn_fg"])
            self.assertEqual(self._maps(style, "TButton")["background"][0], ("active", p["btn_hover"]))
            accent = self._last(style, "Accent.TButton")
            self.assertEqual(accent["background"], p["accent_fill"])
            self.assertEqual(accent["foreground"], p["on_accent"])
            self.assertEqual(self._maps(style, "Accent.TButton")["background"][0], ("active", p["accent_fill_hover"]))
            danger = self._last(style, "Danger.TButton")
            self.assertEqual(danger["background"], p["danger_fill"])
            combo = self._last(style, "TCombobox")
            self.assertEqual(combo["fieldbackground"], p["input_bg"])
            self.assertEqual(combo["foreground"], p["input_fg"])
            self.assertEqual(combo["arrowcolor"], p["scroll_arrow"])
            entry = self._last(style, "TEntry")
            self.assertEqual(entry["fieldbackground"], p["input_bg"])
            vs = self._last(style, "Vertical.TScrollbar")
            self.assertEqual(vs["troughcolor"], p["scroll_trough"])
            self.assertEqual(vs["background"], p["scroll_bg"])
            self.assertEqual(root.options["*TCombobox*Listbox.background"], p["menu_bg"])
            self.assertEqual(root.options["*TCombobox*Listbox.foreground"], p["menu_fg"])
            self.assertEqual(root.options["*TCombobox*Listbox.selectBackground"], p["menu_active_bg"])
            self.assertEqual(root.options["*Menu.background"], p["menu_bg"])
            self.assertEqual(root.options["*Menu.activeBackground"], p["menu_active_bg"])
            snapshots[name] = {
                "root_bg": root.bg,
                "treeview_bg": tv["background"],
                "select_bg": self._maps(style, "Treeview")["background"][0][1][1],
                "accent_fill": accent["background"],
                "menu_bg": root.options["*Menu.background"],
            }
        # 浅色与深色的实际套用结果必须不同
        self.assertNotEqual(snapshots["light"], snapshots["dark"])
        self.assertEqual(snapshots["dark"]["root_bg"], ui_theme.DARK_PALETTE["bg"])
        self.assertEqual(snapshots["dark"]["treeview_bg"], ui_theme.DARK_PALETTE["panel"])
        self.assertEqual(snapshots["dark"]["accent_fill"], ui_theme.DARK_PALETTE["accent_fill"])


class UiStaticConsistencyTests(unittest.TestCase):
    """不启动 Tk 的静态检查：UI 颜色只走主题 token，且引用的 token 在两套主题中都存在。"""

    def _read(self, name: str) -> str:
        with open(os.path.join(UI_DIR, name), "r", encoding="utf-8") as fh:
            return fh.read()

    def test_no_hardcoded_hex_colors_outside_theme(self) -> None:
        for name in ("app.py", "dialogs.py", "widgets.py", "preferences.py"):
            text = self._read(name)
            matches = re.findall(r"#[0-9A-Fa-f]{6}", text)
            self.assertEqual(matches, [], f"{name} 不应写死颜色，应使用 PALETTE token：{matches}")

    def test_referenced_palette_tokens_exist_in_both_themes(self) -> None:
        keys = set(ui_theme.LIGHT_PALETTE)
        pattern = re.compile(r"\b(?:PALETTE|pcol|p)\[\"([a-z0-9_]+)\"\]")
        for name in ("theme.py", "app.py", "dialogs.py", "widgets.py"):
            text = self._read(name)
            used = set(pattern.findall(text))
            missing = sorted(k for k in used if k not in keys)
            self.assertEqual(missing, [], f"{name} 引用了未定义的调色板 token：{missing}")

    def test_app_signature_exposes_theme_parameters(self) -> None:
        import inspect

        from skilldock.ui import app as ui_app

        app_params = list(inspect.signature(ui_app.SkillDockApp.__init__).parameters)
        self.assertIn("theme", app_params)
        self.assertIn("preferences_path", app_params)
        launch_params = list(inspect.signature(ui_app.launch).parameters)
        self.assertIn("theme", launch_params)
        # 只导入模块与签名检查，不实例化 Tk 窗口

    def test_ui_uses_theme_switching_hooks(self) -> None:
        app_text = self._read("app.py")
        for snippet in ("def toggle_theme(", "def apply_theme_mode(", "def _rebuild_ui(", "self.theme_btn", "def launch(cfg: AppConfig, theme: str | None = None)"):
            self.assertIn(snippet, app_text)
        self.assertIn("ThemedMenu", app_text)
        with open(os.path.join(os.path.dirname(UI_DIR), "cli.py"), "r", encoding="utf-8") as fh:
            cli_text = fh.read()
        self.assertIn("--theme", cli_text)
        self.assertIn("choices=[\"light\", \"dark\"]", cli_text)
        self.assertIn("launch(cfg, theme=args.theme)", cli_text)


if __name__ == "__main__":
    unittest.main()
