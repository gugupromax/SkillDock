"""项目扫描根目录适配器。

每个项目可配置多个入口目录（.agents/skills、.workbuddy/skills、.claude/skills 等）。
项目边界：项目入口里的链接若解析到项目根目录之外，标记为越界（只读，不可写）。
"""
from __future__ import annotations

from .. import paths
from ..config import AppConfig
from .base import ScanTarget


def build_project_targets(cfg: AppConfig) -> list[ScanTarget]:
    targets: list[ScanTarget] = []
    for project in cfg.projects:
        for ed, abs_path in project.resolved_entry_dirs():
            targets.append(
                ScanTarget(
                    scope_id=f"project:{project.id}:{ed.label}",
                    scope_kind="project",
                    owner_id=project.id,
                    dir_label=f"{project.name} · {ed.label}",
                    path=abs_path,
                    origin_for_entities="project",
                    project_id=project.id,
                    project_root=project.root,
                    agent_id=ed.agent_id,
                    dir_exists=paths.is_dir(abs_path),
                )
            )
    return targets
