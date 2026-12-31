"""模拟沙箱种子：在隔离目录内生成可丢弃的模拟技能环境（含真实 Windows Junction）。

只在 sandbox/ 或系统临时目录内创建；不触碰任何真实技能目录。
"""
from __future__ import annotations

import os
from pathlib import Path
import tempfile

from . import hashing, paths
from .config import EXE_DIR, PROJECT_ROOT, SANDBOX_AGENT_DIRS, SANDBOX_GUIDE_REL, SANDBOX_META_DIR, SANDBOX_PROJECT_LAYOUT

SKILL_TEMPLATE = """---
name: {name}
description: {description}
version: 1.0.0
license: MIT
---

# {title}

{body}

## 使用方式

- 这是一个模拟技能，用于 SkillDock 沙箱演示。
- 本文件不会被任何程序执行，只作为文本读取。
"""

GUIDE_TEMPLATE = """# 模拟 Codex 技能使用说明书（沙箱）

## 演示技能

| 技能 | 可见端 | 适合做什么 | 示例 |
| --- | --- | --- | --- |
| `alpha` | 两端 | 演示用基础技能：整理清单与步骤 | 用 alpha 整理这份清单。 |
| `beta` | 两端 | 演示用技能：生成简短摘要 | 用 beta 总结这段说明。 |
| `gamma` | 两端 | 演示用技能：检查命名与路径 | 用 gamma 检查目录命名。 |
| `media-kit` | 两端 | 演示同名独立副本：公共库版本 | 用 media-kit 处理素材。 |
| `own-tool` | 两端 | Codex 自有演示技能 | 用 own-tool 执行演示任务。 |
| `proj-alpha-skill` | 两端 | 项目 Alpha 的专属技能 | 用 proj-alpha-skill 生成周报。 |
"""


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _make_skill(root: str, name: str, description: str, body: str, extra_files: dict[str, str] | None = None) -> None:
    _write(
        os.path.join(root, "SKILL.md"),
        SKILL_TEMPLATE.format(name=name, description=description, title=name, body=body),
    )
    for rel, content in (extra_files or {}).items():
        _write(os.path.join(root, *rel.split("/")), content)


def _is_safe_sandbox_root(root: str) -> bool:
    root_p = paths.norm_path(root)
    allowed = [
        paths.norm_path(PROJECT_ROOT / "sandbox"),
        paths.norm_path(EXE_DIR / "sandbox"),
        paths.norm_path(tempfile.gettempdir()),
    ]
    return (paths.same_path(root_p, paths.resolve_real(root_p))
            and any(paths.is_within(root_p, a, strict=True) for a in allowed))


def _marker(root: str) -> Path:
    return Path(root) / SANDBOX_META_DIR / "sandbox-v1.txt"


def _owned(root: str) -> bool:
    marker = _marker(root)
    try:
        for directory in (marker.parent, Path(root) / "home"):
            if paths.is_reparse_point(directory) or not directory.is_dir():
                return False
        return (not paths.is_reparse_point(marker) and marker.is_file()
                and marker.stat().st_size < 4096
                and marker.read_text(encoding="utf-8") == "SkillDock-v1\n" + paths.canon(root))
    except (OSError, UnicodeError):
        return False


def seed_sandbox(sim_root: str, *, reset: bool = False) -> dict:
    """在 sim_root 生成模拟环境。已存在且非空时需 reset=True（仅允许 sandbox/ 或临时目录）。"""
    root = paths.norm_path(sim_root)
    if not _is_safe_sandbox_root(root):
        raise PermissionError(f"模拟沙箱只允许创建在项目 sandbox/ 或系统临时目录内：{root}")
    if os.path.isdir(root) and os.listdir(root):
        if not reset:
            raise FileExistsError(f"模拟根已存在且非空：{root}（如需重建请传 reset=True）")
        if not _owned(root):
            raise PermissionError("无法确认沙箱归属，拒绝重置。请使用新的空目录。")
        hashing.remove_tree(root)
    os.makedirs(root, exist_ok=True)
    home = os.path.join(root, "home")
    public = os.path.join(home, ".agents", "skills")
    os.makedirs(public, exist_ok=True)
    os.makedirs(os.path.join(root, SANDBOX_META_DIR, "archive"), exist_ok=True)

    # ---- 公共库 ----
    _make_skill(
        os.path.join(public, "alpha"),
        "alpha",
        "演示用基础技能：整理清单与步骤，输出结构化待办。",
        "这是公共库的 alpha 原件。相关技能：beta。",
        {"scripts/run.py": "print('alpha demo script (not executed by SkillDock)')\n", "references/guide.md": "# alpha 参考\n"},
    )
    _make_skill(
        os.path.join(public, "beta"),
        "beta",
        "演示用技能：把长说明压缩成三条要点。",
        "这是公共库的 beta 原件，常与 alpha 搭配使用。",
        {"assets/sample.json": "{\"demo\": true}\n"},
    )
    _make_skill(os.path.join(public, "gamma"), "gamma", "演示用技能：检查目录命名与路径规范。", "这是公共库的 gamma 原件。")
    _make_skill(os.path.join(public, "media-kit"), "media-kit", "演示同名独立副本：这是公共库版本。", "公共库 media-kit 原件。")
    _make_skill(
        os.path.join(public, "alpha2"),
        "alpha2",
        "演示用技能：可被提升/绑定操作的备用原件。",
        "这是公共库的 alpha2 原件。",
        {"scripts/helper.py": "# helper\n"},
    )

    # ---- Agent 自有目录 ----
    codex_dir = os.path.join(home, *SANDBOX_AGENT_DIRS["codex"].split("/"))
    _make_skill(os.path.join(codex_dir, "own-tool"), "own-tool", "Codex 自有演示技能：可提升到公共库或共享/迁移。", "Codex 自有原件。")
    _make_skill(os.path.join(codex_dir, ".system", "sys-guard"), "sys-guard", "系统内置保护项演示（只读）。", "保护项，不纳入可写管理。")

    workbuddy_dir = os.path.join(home, *SANDBOX_AGENT_DIRS["workbuddy"].split("/"))
    os.makedirs(workbuddy_dir, exist_ok=True)
    for name in ("alpha", "beta", "gamma"):
        paths.create_junction(os.path.join(workbuddy_dir, name), os.path.join(public, name))

    # 断链演示：先建目标与 Junction，再移除目标
    broken_target = os.path.join(public, "broken-demo")
    _make_skill(broken_target, "broken-demo", "断链演示目标（随后被移除）。", "用于制造断链。")
    paths.create_junction(os.path.join(workbuddy_dir, "broken-demo"), broken_target)
    hashing.remove_tree(broken_target)

    antigravity_dir = os.path.join(home, *SANDBOX_AGENT_DIRS["antigravity"].split("/"))
    os.makedirs(antigravity_dir, exist_ok=True)
    for name in ("alpha", "beta"):
        paths.create_junction(os.path.join(antigravity_dir, name), os.path.join(public, name))
    _make_skill(os.path.join(antigravity_dir, "media-kit"), "media-kit", "演示同名独立副本：这是 Antigravity 自有版本，与公共库同名但独立。", "Antigravity 自有 media-kit。")
    _make_skill(os.path.join(antigravity_dir, "video-studio"), "video-studio", "Antigravity 自有演示技能：不移动原件即可共享给 WorkBuddy。", "Antigravity 自有 video-studio。")

    # 豆包工作：空目录（待核实）
    os.makedirs(os.path.join(home, *SANDBOX_AGENT_DIRS["doubao"].split("/")), exist_ok=True)
    # dsh / claude_code 目录不创建（不自动建目录）

    # ---- 项目 ----
    for pid, _pname, _dirs in SANDBOX_PROJECT_LAYOUT:
        proj_root = os.path.join(home, "projects", pid)
        agents_skills = os.path.join(proj_root, ".agents", "skills")
        wb_skills = os.path.join(proj_root, ".workbuddy", "skills")
        os.makedirs(agents_skills, exist_ok=True)
        os.makedirs(wb_skills, exist_ok=True)
        skill_name = "proj-alpha-skill" if pid == "proj-alpha" else "proj-beta-skill"
        _make_skill(os.path.join(agents_skills, skill_name), skill_name, f"{_pname} 的项目专属技能。", f"{_pname} 项目内原件。")
        paths.create_junction(os.path.join(wb_skills, skill_name), os.path.join(agents_skills, skill_name))

    _write(os.path.join(home, SANDBOX_GUIDE_REL), GUIDE_TEMPLATE)

    _marker(root).write_text("SkillDock-v1\n" + paths.canon(root), encoding="utf-8")
    return {"sim_root": root, "home": home, "public": public, "guide": os.path.join(home, SANDBOX_GUIDE_REL)}
