"""SkillDock 领域模型（纯数据，不依赖 UI / 文件系统写操作）。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class Origin(str, Enum):
    PUBLIC = "public"
    AGENT = "agent"
    PROJECT = "project"
    SYSTEM = "system"
    EXTERNAL = "external"


class EntryKind(str, Enum):
    ENTITY = "entity"
    LINK = "link"
    NATIVE = "native"
    PROTECTED = "protected"
    UNKNOWN = "unknown"


class HealthCode(str, Enum):
    OK = "ok"
    MISSING = "missing"
    BROKEN_LINK = "broken_link"
    DUPLICATE_NAME = "duplicate_name"
    TARGET_CONFLICT = "target_conflict"
    UNKNOWN = "unknown"
    PROTECTED = "protected"
    OUT_OF_BOUNDARY = "out_of_boundary"
    SAME_NAME_OTHER = "same_name_other"


HEALTH_LABELS: dict[str, str] = {
    HealthCode.OK.value: "正常",
    HealthCode.MISSING.value: "缺失",
    HealthCode.BROKEN_LINK.value: "断链",
    HealthCode.DUPLICATE_NAME.value: "重名",
    HealthCode.TARGET_CONFLICT.value: "目标冲突",
    HealthCode.UNKNOWN.value: "未知",
    HealthCode.PROTECTED.value: "保护项",
    HealthCode.OUT_OF_BOUNDARY.value: "越界",
    HealthCode.SAME_NAME_OTHER.value: "同名独立",
}

# 严重度：error > warn > info > ok
HEALTH_SEVERITY: dict[str, str] = {
    HealthCode.OK.value: "ok",
    HealthCode.PROTECTED.value: "info",
    HealthCode.SAME_NAME_OTHER.value: "info",
    HealthCode.UNKNOWN.value: "warn",
    HealthCode.MISSING.value: "error",
    HealthCode.BROKEN_LINK.value: "error",
    HealthCode.DUPLICATE_NAME.value: "error",
    HealthCode.TARGET_CONFLICT.value: "error",
    HealthCode.OUT_OF_BOUNDARY.value: "error",
}
_SEVERITY_RANK = {"ok": 0, "info": 1, "warn": 2, "error": 3}

ORIGIN_LABELS: dict[str, str] = {
    Origin.PUBLIC.value: "公共库",
    Origin.AGENT.value: "Agent 自有",
    Origin.PROJECT.value: "项目",
    Origin.SYSTEM.value: "系统保护",
    Origin.EXTERNAL.value: "外部路径",
}

KIND_LABELS: dict[str, str] = {
    EntryKind.ENTITY.value: "实体",
    EntryKind.LINK.value: "链接",
    EntryKind.NATIVE.value: "原生发现",
    EntryKind.PROTECTED.value: "保护项",
    EntryKind.UNKNOWN.value: "未知",
}


def jsonable(value: Any) -> Any:
    """把 dataclass / Enum 等转成可 JSON 序列化结构。"""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    if hasattr(value, "__dataclass_fields__"):
        return jsonable(asdict(value))
    return value


def health_summary(codes: list[str]) -> tuple[str, str]:
    """返回（状态标签，严重度）。空列表或仅 ok 视为正常。"""
    meaningful = [c for c in codes if c and c != HealthCode.OK.value]
    if not meaningful:
        return HEALTH_LABELS[HealthCode.OK.value], "ok"
    severity = max((HEALTH_SEVERITY.get(c, "warn") for c in meaningful), key=lambda s: _SEVERITY_RANK[s])
    labels: list[str] = []
    for c in meaningful:
        label = HEALTH_LABELS.get(c, c)
        if label not in labels:
            labels.append(label)
    return "·".join(labels), severity


def add_health(target: list[str], detail: list[str], code: str, message: str) -> None:
    if code not in target:
        target.append(code)
    if message and message not in detail:
        detail.append(message)


@dataclass
class AdaptationMetadata:
    """同一公共技能在不同客户端的适配元数据（本轮仅记录，不自动改写或注入）。"""

    skill_id: str
    agent_id: str
    support: str = "unknown"  # supported | partial | unknown | unsupported
    tool_constraints: list[str] = field(default_factory=list)
    notes: str = ""
    future_adaptation: str = ""


ADAPTATION_SUPPORT_LABELS = {
    "supported": "支持",
    "partial": "部分支持",
    "unknown": "未知（未评估）",
    "unsupported": "不支持",
}


@dataclass
class AgentInfo:
    id: str
    name: str
    skill_dir: str
    discovery: str  # native_public | links
    link_support: bool
    own_dir: bool
    dir_exists: bool
    status: str  # active | empty | absent | needs_verification
    status_label: str = ""
    status_note: str = ""
    protected_subdirs: list[str] = field(default_factory=list)
    notes: str = ""
    entry_count: int = 0


@dataclass
class ProjectEntryDir:
    agent_id: str
    rel_path: str
    label: str
    abs_path: str
    exists: bool


@dataclass
class ProjectInfo:
    id: str
    name: str
    root: str
    exists: bool
    builtin: bool
    entry_dirs: list[ProjectEntryDir] = field(default_factory=list)
    notes: str = ""


@dataclass
class LibraryInfo:
    id: str
    name: str
    path: str
    exists: bool
    notes: str = ""


@dataclass
class Package:
    """一个真实技能包（按规范化真实路径唯一标识，同名不同路径是不同包）。"""

    id: str
    name: str
    canonical_path: str
    origin: str
    owner_id: str
    owner_label: str
    declared_name: str = ""
    description: str = ""
    version: str = ""
    license: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    health: list[str] = field(default_factory=list)
    health_detail: list[str] = field(default_factory=list)
    protected: bool = False
    file_count: int | None = None
    fingerprint: str | None = None
    visible_agents: list[dict[str, str]] = field(default_factory=list)
    same_name_packages: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class SkillEntry:
    """某个扫描目录里的一个入口（实体、链接、原生发现逻辑项、保护项或未知项）。"""

    id: str
    scope_id: str
    scope_kind: str  # public | agent | project
    owner_id: str
    dir_label: str
    name: str
    path: str
    kind: str
    link_type: str = ""
    target: str = ""
    package_id: str | None = None
    health: list[str] = field(default_factory=list)
    health_detail: list[str] = field(default_factory=list)
    readonly: bool = True
    note: str = ""
    project_id: str | None = None
    agent_id: str | None = None


@dataclass
class KnownUsage:
    skill: str
    section: str
    ends: str
    suitable: str
    example: str
    source: str


@dataclass
class Reference:
    skill: str
    kind: str  # mention | declared
    detail: str = ""


@dataclass
class ScopeInfo:
    key: str
    label: str
    kind: str  # root | section | public | agent | project | protected
    count: int = 0
    status: str = "ok"  # ok | warn | error | muted
    note: str = ""
    parent: str = ""


@dataclass
class ScanResult:
    generated_at: str
    environment: str  # real | sandbox
    root: str
    public: LibraryInfo
    agents: list[AgentInfo] = field(default_factory=list)
    projects: list[ProjectInfo] = field(default_factory=list)
    packages: dict[str, Package] = field(default_factory=dict)
    entries: dict[str, SkillEntry] = field(default_factory=dict)
    guide: dict[str, KnownUsage] = field(default_factory=dict)
    guide_by_package: dict[str, KnownUsage] = field(default_factory=dict)
    references: dict[str, list[Reference]] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    scan_seconds: float = 0.0

    # ---- 查询辅助 ----
    def package_by_canon(self, path: str) -> Package | None:
        from .. import paths as _paths

        key = _paths.canon(path)
        for pkg in self.packages.values():
            if _paths.canon(pkg.canonical_path) == key:
                return pkg
        return None

    def agent(self, agent_id: str) -> AgentInfo | None:
        for a in self.agents:
            if a.id == agent_id:
                return a
        return None

    def project(self, project_id: str) -> ProjectInfo | None:
        for p in self.projects:
            if p.id == project_id:
                return p
        return None

    def entries_for_package(self, package_id: str) -> list[SkillEntry]:
        return [e for e in self.entries.values() if e.package_id == package_id]

    def packages_by_name(self, name: str) -> list[Package]:
        key = name.casefold()
        return [p for p in self.packages.values() if p.name.casefold() == key]


@dataclass
class Row:
    """界面表格的一行（由 engine 根据扫描结果生成）。"""

    key: str
    name: str
    purpose: str
    description: str
    kind: str
    kind_label: str
    source: str
    visible: str
    health_codes: list[str]
    health_label: str
    severity: str
    path: str
    scope_key: str
    entry_id: str | None = None
    package_id: str | None = None
    link_type: str = ""
    target: str = ""
    categories: tuple[str, ...] = ()


@dataclass
class OperationRequest:
    op: str  # bind | unbind | delete_owned | delete_public | promote | share | migrate | to_project
    entry_id: str | None = None
    package_id: str | None = None
    agent_id: str | None = None
    mode: str = ""  # share | migrate（Agent -> Agent 时明确区分）
    project_id: str | None = None
    package_ids: tuple[str, ...] = ()
    entry_ids: tuple[str, ...] = ()


@dataclass
class PlanStep:
    index: int
    action: str
    description: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class Conflict:
    code: str
    severity: str  # block | warn | info
    message: str


@dataclass
class OperationPlan:
    plan_id: str
    txn_id: str
    op: str
    title: str
    summary: str
    environment: str  # real | sandbox
    executable: bool
    requires_sandbox: bool = True
    steps: list[PlanStep] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    affected_entries: list[dict[str, str]] = field(default_factory=list)
    affected_agents: list[dict[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    created_at: str = ""
    archive_dir: str = ""
    manifest_path: str = ""

    def blocking(self) -> list[Conflict]:
        return [c for c in self.conflicts if c.severity == "block"]

    def warnings(self) -> list[Conflict]:
        return [c for c in self.conflicts if c.severity == "warn"]

    def infos(self) -> list[Conflict]:
        return [c for c in self.conflicts if c.severity == "info"]


@dataclass
class ExecutionResult:
    txn_id: str
    status: str  # committed | rolled_back | failed
    log: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    manifest_path: str | None = None


@dataclass
class ArchiveRecord:
    txn_id: str
    op: str
    title: str
    created_at: str
    status: str
    restored_at: str = ""
    archived_count: int = 0
    created_count: int = 0
    manifest_path: str = ""


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
