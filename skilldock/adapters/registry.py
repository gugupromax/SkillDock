"""汇总所有适配器产生的扫描目标。"""
from __future__ import annotations

from ..config import AppConfig
from .agents import build_agent_targets
from .base import ScanTarget
from .projects import build_project_targets
from .public_library import build_public_target


def build_targets(cfg: AppConfig) -> list[ScanTarget]:
    targets: list[ScanTarget] = [build_public_target(cfg)]
    targets.extend(build_agent_targets(cfg))
    targets.extend(build_project_targets(cfg))
    return targets
