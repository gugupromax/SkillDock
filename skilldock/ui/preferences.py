"""界面偏好（主题）持久化：只写 SkillDock 自己的数据目录，不触碰真实技能目录。

偏好文件：
- 真实环境：<项目>/data/ui_preferences_rc.json（已被 .gitignore 忽略）
- 模拟沙箱：<sim_root>/.skilldock/ui_preferences_rc.json
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from .theme import DEFAULT_THEME, THEME_LABELS, THEMES

THEME_CHOICES = ("light", "dark")
PREFERENCES_FILENAME = "ui_preferences_rc.json"


def normalize_theme(value: Any) -> str | None:
    if isinstance(value, str):
        key = value.strip().lower()
        if key in THEMES:
            return key
    return None


def preferences_path(engine: Any) -> str:
    """由 Engine 配置推导偏好文件路径（data_dir 在真实环境为 <项目>/data，在沙箱为 <sim>/.skilldock）。"""
    data_dir = getattr(getattr(engine, "cfg", None), "data_dir", "") or "."
    return os.path.join(data_dir, PREFERENCES_FILENAME)


def load_theme_preference(path: str | os.PathLike[str] | None) -> str | None:
    """读取主题偏好；文件不存在、损坏或取值非法时返回 None（调用方使用默认主题）。"""
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return normalize_theme(data.get("theme"))


def save_theme_preference(path: str | os.PathLike[str], theme: str) -> str:
    """原子写入主题偏好（临时文件 + os.replace）；返回实际保存的主题名。"""
    key = normalize_theme(theme)
    if key is None:
        raise ValueError(f"未知主题：{theme!r}（仅支持 light / dark）")
    if not path:
        raise ValueError("缺少偏好保存路径")
    path_s = os.fspath(path)
    directory = os.path.dirname(path_s) or "."
    os.makedirs(directory, exist_ok=True)
    payload = {"theme": key, "updated_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    tmp = path_s + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    os.replace(tmp, path_s)
    return key


def resolve_initial_theme(path: str | os.PathLike[str] | None, override: str | None = None) -> str:
    """启动主题：显式 override（如 --theme）> 已保存偏好 > 默认深色。"""
    forced = normalize_theme(override)
    if forced is not None:
        return forced
    saved = load_theme_preference(path)
    return saved or DEFAULT_THEME


def next_theme(current: str) -> str:
    """浅色 <-> 深色 切换。"""
    return "light" if normalize_theme(current) == "dark" else "dark"


def theme_label(theme: str) -> str:
    key = normalize_theme(theme) or DEFAULT_THEME
    return THEME_LABELS.get(key, key)


def toggle_button_text(current: str) -> str:
    """顶栏切换按钮文案：显示“将切换到”的目标模式。"""
    return "切换到浅色" if normalize_theme(current) == "dark" else "切换到深色"
