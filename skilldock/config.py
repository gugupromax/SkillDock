"""配置加载：真实环境只读配置、模拟沙箱配置、用户项目覆盖层。"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import paths

# 是否为 PyInstaller 冻结运行（便携版 EXE）
FROZEN: bool = bool(getattr(sys, "frozen", False))
if FROZEN:
    # 资源根：PyInstaller 解包目录（含 config/default.json）
    PROJECT_ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    EXE_DIR = Path(sys.executable).resolve().parent
else:
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    EXE_DIR = PROJECT_ROOT
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "default.json"


def data_root() -> Path:
    """本机可写数据目录：源码运行在项目 data/，便携版在 %LOCALAPPDATA%\\SkillDock。"""
    if FROZEN:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return Path(base) / "SkillDock"
    return PROJECT_ROOT / "data"

# 模拟沙箱目录布局（sandbox.py 与 config.py 共用）
SANDBOX_AGENT_DIRS: dict[str, str] = {
    "codex": ".codex/skills",
    "dsh": ".dsh/skills",
    "workbuddy": ".workbuddy/skills",
    "antigravity": ".gemini/config/skills",
    "claude_code": ".claude/skills",
    "doubao": "DoubaoWork/skills",
}
SANDBOX_PROJECT_LAYOUT: list[tuple[str, str, list[str]]] = [
    ("proj-alpha", "模拟项目 Alpha", [".agents/skills", ".workbuddy/skills"]),
    ("proj-beta", "模拟项目 Beta", [".agents/skills", ".workbuddy/skills"]),
]
SANDBOX_GUIDE_REL = "codex-guide.md"
SANDBOX_META_DIR = ".skilldock"


def expand_path(value: str) -> str:
    """展开 %VAR% / ~ 并规范化为 Windows 绝对路径。"""
    s = os.path.expandvars(os.path.expanduser(str(value)))
    return paths.norm_path(s)


@dataclass
class PublicConfig:
    id: str
    name: str
    path: str
    notes: str = ""


@dataclass
class AgentConfig:
    id: str
    name: str
    skill_dir: str
    discovery: str = "links"  # native_public | links
    link_support: bool = True
    own_dir: bool = True
    protected_subdirs: list[str] = field(default_factory=list)
    notes: str = ""
    dir_absent_ok: bool = True
    needs_verification: bool = False

    @property
    def native_public(self) -> bool:
        return self.discovery == "native_public"


@dataclass
class EntryDirConfig:
    agent_id: str
    rel_path: str
    label: str


@dataclass
class ProjectConfig:
    id: str
    name: str
    root: str
    entry_dirs: list[EntryDirConfig] = field(default_factory=list)
    builtin: bool = True

    def resolved_entry_dirs(self) -> list[tuple[EntryDirConfig, str]]:
        return [(ed, paths.norm_path(os.path.join(self.root, ed.rel_path))) for ed in self.entry_dirs]

    def to_overlay_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "root": self.root,
            "entry_dirs": [
                {"agent_id": ed.agent_id, "rel_path": ed.rel_path, "label": ed.label} for ed in self.entry_dirs
            ],
        }


@dataclass
class AppConfig:
    app_name: str
    home: str
    public_library: PublicConfig
    agents: list[AgentConfig]
    projects: list[ProjectConfig]
    guide_path: str
    policy: dict[str, Any] = field(default_factory=dict)
    adaptation: list[dict[str, Any]] = field(default_factory=list)
    mode: str = "real"  # real | sandbox
    sim_root: str | None = None
    archive_dir: str = ""
    data_dir: str = ""
    overlay_path: str = ""
    config_path: str = ""

    def agent(self, agent_id: str) -> AgentConfig | None:
        for a in self.agents:
            if a.id == agent_id:
                return a
        return None

    def project(self, project_id: str) -> ProjectConfig | None:
        for p in self.projects:
            if p.id == project_id:
                return p
        return None

    @property
    def is_sandbox(self) -> bool:
        return self.mode == "sandbox" and bool(self.sim_root)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """以 override 覆盖 base（嵌套 dict 递归合并，其余类型直接替换）。"""
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _local_override_paths(config_path: Path) -> list[Path]:
    """local.json（本机私有覆盖）查找顺序：配置文件同目录 → 便携版 exe 旁 config/ → 数据目录。"""
    candidates = [config_path.with_name("local.json")]
    if FROZEN:
        candidates.append(EXE_DIR / "config" / "local.json")
    candidates.append(data_root() / "local.json")
    seen: set[str] = set()
    out: list[Path] = []
    for p in candidates:
        key = str(p).casefold()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _load_raw(config_path: Path) -> dict[str, Any]:
    """读取配置；存在 local.json 时依次叠加（后者覆盖前者）。"""
    with open(config_path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    for local_path in _local_override_paths(config_path):
        if not local_path.is_file():
            continue
        try:
            with open(local_path, "r", encoding="utf-8") as fh:
                local = json.load(fh)
            if isinstance(local, dict):
                raw = _deep_merge(raw, local)
        except (OSError, ValueError):
            pass
    return raw


def _agent_from_raw(raw: dict[str, Any]) -> AgentConfig:
    return AgentConfig(
        id=str(raw["id"]),
        name=str(raw.get("name", raw["id"])),
        skill_dir=expand_path(raw["skill_dir"]),
        discovery=str(raw.get("discovery", "links")),
        link_support=bool(raw.get("link_support", True)),
        own_dir=bool(raw.get("own_dir", True)),
        protected_subdirs=list(raw.get("protected_subdirs", [])),
        notes=str(raw.get("notes", "")),
        dir_absent_ok=bool(raw.get("dir_absent_ok", True)),
        needs_verification=bool(raw.get("needs_verification", False)),
    )


def _project_from_raw(raw: dict[str, Any], *, builtin: bool) -> ProjectConfig:
    eds = []
    for ed in raw.get("entry_dirs", []):
        rel = str(ed.get("rel_path", "")).strip()
        if not rel:
            continue
        eds.append(EntryDirConfig(agent_id=str(ed.get("agent_id", "codex")), rel_path=rel, label=str(ed.get("label", rel.replace("\\", "/")))))
    return ProjectConfig(
        id=str(raw["id"]),
        name=str(raw.get("name", raw["id"])),
        root=expand_path(raw["root"]),
        entry_dirs=eds,
        builtin=builtin,
    )


def default_entry_dirs() -> list[EntryDirConfig]:
    return [
        EntryDirConfig("codex", ".agents\\skills", ".agents/skills"),
        EntryDirConfig("workbuddy", ".workbuddy\\skills", ".workbuddy/skills"),
        EntryDirConfig("claude_code", ".claude\\skills", ".claude/skills"),
    ]


def _sandbox_config(raw: dict[str, Any], sim_root: str) -> AppConfig:
    root = paths.norm_path(sim_root)
    home = paths.norm_path(os.path.join(root, "home"))
    meta_dir = paths.norm_path(os.path.join(root, SANDBOX_META_DIR))
    public = PublicConfig(
        id=str(raw.get("public_library", {}).get("id", "public")),
        name=str(raw.get("public_library", {}).get("name", "公共库")),
        path=paths.norm_path(os.path.join(home, ".agents", "skills")),
        notes="模拟沙箱公共库（可丢弃，可执行演练）",
    )
    agents: list[AgentConfig] = []
    for araw in raw.get("agents", []):
        a = _agent_from_raw(araw)
        rel = SANDBOX_AGENT_DIRS.get(a.id, f"{a.id}/skills")
        a.skill_dir = paths.norm_path(os.path.join(home, *rel.split("/")))
        agents.append(a)
    projects: list[ProjectConfig] = []
    for pid, pname, rel_dirs in SANDBOX_PROJECT_LAYOUT:
        entry_dirs = []
        for rel in rel_dirs:
            agent_id = "workbuddy" if ".workbuddy" in rel else ("claude_code" if ".claude" in rel else "codex")
            entry_dirs.append(EntryDirConfig(agent_id=agent_id, rel_path=rel.replace("/", "\\"), label=rel))
        projects.append(
            ProjectConfig(
                id=pid,
                name=pname,
                root=paths.norm_path(os.path.join(home, "projects", pid)),
                entry_dirs=entry_dirs,
                builtin=True,
            )
        )
    return AppConfig(
        app_name=str(raw.get("app_name", "SkillDock")),
        home=home,
        public_library=public,
        agents=agents,
        projects=projects,
        guide_path=paths.norm_path(os.path.join(home, SANDBOX_GUIDE_REL)),
        policy={"real_environment": "sandbox_only", "allow_real_mutations": False, "note": "模拟沙箱：仅允许在隔离模拟根内执行，可回滚可恢复。"},
        adaptation=copy.deepcopy(raw.get("adaptation", [])),
        mode="sandbox",
        sim_root=root,
        archive_dir=paths.norm_path(os.path.join(meta_dir, "archive")),
        data_dir=meta_dir,
        overlay_path=paths.norm_path(os.path.join(meta_dir, "user_projects.json")),
        config_path=str(DEFAULT_CONFIG_PATH),
    )


def load_config(config_path: str | os.PathLike[str] | None = None, sim_root: str | os.PathLike[str] | None = None) -> AppConfig:
    """加载配置。传入 sim_root 时返回隔离沙箱配置（所有路径都重定向到 sim_root 下）。"""
    cfg_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    raw = _load_raw(cfg_path)
    if sim_root is not None:
        return _sandbox_config(raw, str(sim_root))
    home = expand_path(raw.get("home", "%USERPROFILE%"))
    pub_raw = raw.get("public_library", {})
    public = PublicConfig(
        id=str(pub_raw.get("id", "public")),
        name=str(pub_raw.get("name", "公共库")),
        path=expand_path(pub_raw.get("path", os.path.join(home, ".agents", "skills"))),
        notes=str(pub_raw.get("notes", "")),
    )
    agents = [_agent_from_raw(a) for a in raw.get("agents", [])]
    projects = [_project_from_raw(p, builtin=True) for p in raw.get("projects", [])]
    data_dir = paths.norm_path(data_root())
    guide = raw.get("references", {}).get("codex_guide", "")
    return AppConfig(
        app_name=str(raw.get("app_name", "SkillDock")),
        home=home,
        public_library=public,
        agents=agents,
        projects=projects,
        guide_path=expand_path(guide) if guide else "",
        policy=copy.deepcopy(raw.get("policy", {})),
        adaptation=copy.deepcopy(raw.get("adaptation", [])),
        mode="real",
        sim_root=None,
        archive_dir=paths.norm_path(os.path.join(data_dir, "archive")),
        data_dir=data_dir,
        overlay_path=paths.norm_path(os.path.join(data_dir, "user_projects.json")),
        config_path=str(cfg_path),
    )


# ---------------------------------------------------------------------------
# 用户项目覆盖层（手动添加 / 移除扫描根目录，只保存配置，不动任何技能文件）
# ---------------------------------------------------------------------------

def load_overlay(overlay_path: str) -> dict[str, Any]:
    empty: dict[str, Any] = {"added": [], "hidden": []}
    if not overlay_path or not os.path.isfile(overlay_path):
        return empty
    try:
        with open(overlay_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return empty
        added = [a for a in data.get("added", []) if isinstance(a, dict) and a.get("root")]
        hidden = [str(h) for h in data.get("hidden", []) if h]
        return {"added": added, "hidden": hidden}
    except (OSError, ValueError):
        return empty


def save_overlay(overlay_path: str, overlay: dict[str, Any]) -> None:
    if not overlay_path:
        return
    os.makedirs(os.path.dirname(overlay_path), exist_ok=True)
    # 唯一临时文件 + os.replace：并发写不会互相踩同一个 .tmp，也不会读到半截 JSON。
    tmp = f"{overlay_path}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(overlay, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, overlay_path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def apply_overlay(cfg: AppConfig, overlay: dict[str, Any]) -> AppConfig:
    hidden = set(overlay.get("hidden", []))
    kept = [p for p in cfg.projects if p.id not in hidden]
    existing_ids = {p.id for p in kept}
    existing_roots = {paths.canon(p.root) for p in kept}
    for raw in overlay.get("added", []):
        root = expand_path(raw["root"])
        if paths.canon(root) in existing_roots:
            continue
        pid = str(raw.get("id") or make_user_project_id(root))
        if pid in existing_ids:
            continue
        eds_raw = raw.get("entry_dirs") or [ed.__dict__ for ed in default_entry_dirs()]
        eds = [
            EntryDirConfig(agent_id=str(ed.get("agent_id", "codex")), rel_path=str(ed["rel_path"]), label=str(ed.get("label", str(ed["rel_path"]).replace("\\", "/"))))
            for ed in eds_raw
            if ed.get("rel_path")
        ]
        kept.append(ProjectConfig(id=pid, name=str(raw.get("name") or os.path.basename(root) or pid), root=root, entry_dirs=eds, builtin=False))
        existing_ids.add(pid)
        existing_roots.add(paths.canon(root))
    cfg.projects = kept
    return cfg


def make_user_project_id(root: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", os.path.basename(paths.norm_path(root)).casefold()).strip("-") or "project"
    digest = hashlib.sha1(paths.canon(root).encode("utf-8")).hexdigest()[:6]
    return f"user-{slug}-{digest}"


def project_skill_dir(cfg, project_id, agent_id):
    """Resolve one registered, standard project entry without following redirects."""
    project = cfg.project(project_id)
    if not project or not os.path.isdir(project.root):
        raise ValueError("目标项目不存在，请先添加项目并确认目录可访问")
    expected = {d.agent_id: d.rel_path for d in default_entry_dirs()}.get(agent_id)
    dirs = [path for ed, path in project.resolved_entry_dirs() if ed.agent_id == agent_id]
    root = paths.norm_path(project.root)
    if not expected or len(dirs) != 1 or not paths.same_path(dirs[0], os.path.join(root, expected)):
        raise ValueError("请选择已登记的标准项目技能目录")
    dest = dirs[0]
    protected = [cfg.public_library.path, cfg.archive_dir, *(a.skill_dir for a in cfg.agents)]
    if (paths.same_path(root, cfg.home) or os.path.dirname(root) == root or root.startswith("\\\\") or
            any(paths.is_within(dest, p) or paths.is_within(p, dest) for p in protected)):
        raise ValueError("项目入口与全局技能目录或归档区域重叠")
    for path in (root, os.path.dirname(dest), dest):
        if (not paths.same_path(paths.resolve_real(path), path) or paths.is_reparse_point(path)
                or (paths.lexists(path) and not os.path.isdir(path))):
            raise ValueError(f"项目路径经过链接或被文件占用：{path}")
    return dest
