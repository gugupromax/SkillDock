"""Agent 自有技能目录适配器。

目录规则：
- 每个 Agent 最多一个自有技能目录；不存在时不自动创建（不为未安装/已卸载客户端建目录）。
- protected_subdirs（如 Codex 的 .system）只读展示，不纳入可写管理。
- discovery=native_public 表示客户端原生读取公共库，不通过逐技能链接；不能伪造单独解绑开关。
"""
from __future__ import annotations

from .. import paths
from ..config import AppConfig, AgentConfig
from .base import ScanTarget


def build_agent_targets(cfg: AppConfig) -> list[ScanTarget]:
    targets: list[ScanTarget] = []
    for agent in cfg.agents:
        targets.append(
            ScanTarget(
                scope_id=f"agent:{agent.id}",
                scope_kind="agent",
                owner_id=agent.id,
                dir_label=agent.name,
                path=agent.skill_dir,
                origin_for_entities="agent",
                protected_subdirs=tuple(agent.protected_subdirs),
                agent_id=agent.id,
                dir_exists=paths.is_dir(agent.skill_dir),
            )
        )
    return targets


def agent_status(agent: AgentConfig, dir_exists: bool, own_entry_count: int) -> tuple[str, str, str]:
    """返回（status code, 中文标签, 说明）。"""
    if not dir_exists:
        if agent.native_public:
            return "absent", "自有目录不存在", "原生发现公共库；自有技能目录未创建，不自动创建。"
        return "absent", "目录不存在", "技能目录未创建；适配已配置，不自动创建目录。"
    if agent.needs_verification and own_entry_count == 0:
        return "needs_verification", "空目录 · 待核实", "目录存在但为空；目录存在不等于客户端生效入口，待核实。"
    if own_entry_count == 0:
        if agent.native_public:
            return "active", "原生发现", "自有目录为空；原生发现公共库。"
        return "empty", "空目录", "目录存在但没有任何入口。"
    if agent.native_public:
        return "active", "原生发现 + 自有", "原生发现公共库，同时拥有自有技能。"
    return "active", "逐技能链接" if agent.link_support else "已就绪", "自有技能目录可读。"
