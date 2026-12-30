"""适配器公共结构。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScanTarget:
    """一个待扫描的技能入口目录。"""

    scope_id: str  # public | agent:<id> | project:<pid>:<label>
    scope_kind: str  # public | agent | project
    owner_id: str  # public | agent id | project id
    dir_label: str
    path: str
    origin_for_entities: str  # public | agent | project
    protected_subdirs: tuple[str, ...] = ()
    project_id: str | None = None
    project_root: str | None = None
    agent_id: str | None = None
    dir_exists: bool = False
