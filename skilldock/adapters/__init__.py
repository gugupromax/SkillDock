"""目录适配器：把配置翻译成扫描目标（公共库 / Agent 自有目录 / 项目入口目录）。"""
from .base import ScanTarget
from .registry import build_targets

__all__ = ["ScanTarget", "build_targets"]
