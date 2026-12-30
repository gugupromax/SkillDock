"""公共库目录适配器。"""
from __future__ import annotations

from .. import paths
from ..config import AppConfig
from .base import ScanTarget


def build_public_target(cfg: AppConfig) -> ScanTarget:
    pub = cfg.public_library
    return ScanTarget(
        scope_id="public",
        scope_kind="public",
        owner_id="public",
        dir_label=pub.name,
        path=pub.path,
        origin_for_entities="public",
        dir_exists=paths.is_dir(pub.path),
    )
