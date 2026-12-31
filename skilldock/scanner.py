"""只读扫描器：按目录检查 SKILL.md，识别实体 / 链接 / 原生发现 / 保护项 / 未知项并做健康分析。

约束：
- 只读取目录项与 SKILL.md 文本头部，不递归跟随链接，不执行任何技能内容。
- 不按同名推断相同内容：包身份 = 规范化真实路径；同名不同路径是两个包。
- 全量扫描不计算文件哈希；哈希只在迁移/冲突判断时按需计算（hashing.py）。
"""
from __future__ import annotations

import hashlib
import os
import time
from collections import Counter, defaultdict
from typing import Any

from . import paths
from .adapters import ScanTarget, build_targets
from .adapters.agents import agent_status
from .config import AppConfig
from .domain.models import (
    AgentInfo,
    HealthCode,
    KnownUsage,
    LibraryInfo,
    Origin,
    Package,
    ProjectEntryDir,
    ProjectInfo,
    Reference,
    ScanResult,
    SkillEntry,
    add_health,
    now_iso,
)
from .metadata import REF_SCAN_CHARS, detect_references, find_guide_usage, reference_pattern, parse_codex_guide, read_skill_meta, read_text_head


class _Scanner:
    def __init__(self, cfg: AppConfig):
        self.cfg = cfg
        from .library import catalog
        self.managed = catalog(cfg)
        self.pkg_by_canon: dict[str, Package] = {}
        self.res = ScanResult(
            generated_at=now_iso(),
            environment="sandbox" if cfg.is_sandbox else "real",
            root=cfg.sim_root or cfg.home,
            public=LibraryInfo(
                id=cfg.public_library.id,
                name=cfg.public_library.name,
                path=cfg.public_library.path,
                exists=paths.is_dir(cfg.public_library.path),
                notes=cfg.public_library.notes,
            ),
        )

    # ------------------------------------------------------------------
    # 包登记
    # ------------------------------------------------------------------
    def _owner_label(self, origin: str, owner_id: str) -> str:
        if origin == Origin.PUBLIC.value:
            return self.cfg.public_library.name
        if origin == Origin.AGENT.value:
            a = self.cfg.agent(owner_id)
            return f"{a.name} 自有" if a else f"{owner_id} 自有"
        if origin == Origin.PROJECT.value:
            p = self.cfg.project(owner_id)
            return f"项目：{p.name}" if p else "项目"
        if origin == Origin.SYSTEM.value:
            a = self.cfg.agent(owner_id)
            return f"{a.name} · 系统保护" if a else "系统保护"
        return "外部路径"

    def _classify_target(self, canonical: str) -> tuple[str, str, str]:
        if paths.canon(canonical) in self.managed:
            pid = self.managed[paths.canon(canonical)][1]
            return "managed", pid or "library", ("项目原件库 · " + self.cfg.project(pid).name if pid else "SkillDock 原件库")
        if paths.is_within(canonical, self.cfg.public_library.path):
            return Origin.PUBLIC.value, "public", self._owner_label(Origin.PUBLIC.value, "public")
        for proj in sorted(self.cfg.projects, key=lambda p: len(paths.norm_path(p.root)), reverse=True):
            if paths.is_within(canonical, proj.root):
                return Origin.PROJECT.value, proj.id, self._owner_label(Origin.PROJECT.value, proj.id)
        for agent in self.cfg.agents:
            if paths.is_within(canonical, agent.skill_dir):
                return Origin.AGENT.value, agent.id, self._owner_label(Origin.AGENT.value, agent.id)
        return Origin.EXTERNAL.value, "external", "外部路径"

    def _register_package(self, dir_path: str, origin: str, owner_id: str, owner_label: str, *, protected: bool = False) -> Package:
        canonical = paths.norm_path(paths.resolve_real(dir_path))
        key = paths.canon(canonical)
        existing = self.pkg_by_canon.get(key)
        if existing is not None:
            if protected and not existing.protected:
                existing.protected = True
                add_health(existing.health, existing.health_detail, HealthCode.PROTECTED.value, "系统内置保护项，只读，不纳入可写管理")
            return existing
        name = os.path.basename(canonical.rstrip("\\/")) or canonical
        pid = f"pkg:{origin}:{name.casefold()}:{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}"
        pkg = Package(
            id=pid,
            name=name,
            canonical_path=canonical,
            origin=origin,
            owner_id=owner_id,
            owner_label=owner_label,
            protected=protected,
        )
        md_path = os.path.join(canonical, "SKILL.md")
        if os.path.isfile(md_path):
            meta = read_skill_meta(md_path)
            pkg.declared_name = meta.name
            pkg.description = meta.description
            pkg.version = meta.version
            pkg.license = meta.license
            pkg.extra = meta.extra
            if meta.error:
                pkg.notes.append(meta.error)
        else:
            add_health(pkg.health, pkg.health_detail, HealthCode.MISSING.value, "目录缺少 SKILL.md（不是有效技能包）")
        if protected:
            add_health(pkg.health, pkg.health_detail, HealthCode.PROTECTED.value, "系统内置保护项，只读，不纳入可写管理")
        self.res.packages[pid] = pkg
        self.pkg_by_canon[key] = pkg
        return pkg

    # ------------------------------------------------------------------
    # 目录扫描
    # ------------------------------------------------------------------
    def _new_entry(self, target: ScanTarget, name: str, path: str, kind: str) -> SkillEntry:
        return SkillEntry(
            id=f"{target.scope_id}:{name}",
            scope_id=target.scope_id,
            scope_kind=target.scope_kind,
            owner_id=target.owner_id,
            dir_label=target.dir_label,
            name=name,
            path=path,
            kind=kind,
            readonly=True,
            project_id=target.project_id,
            agent_id=target.agent_id,
        )

    def _scan_target(self, target: ScanTarget) -> None:
        if not target.dir_exists:
            return
        for item in paths.iter_dir_entries(target.path):
            name = item.name
            p = paths.norm_path(item.path)
            lk = paths.link_kind(p)
            if name in target.protected_subdirs:
                self._scan_protected(target, p, name)
                continue
            if lk is not None:
                self._handle_link(target, name, p, lk)
                continue
            try:
                is_dir_entry = item.is_dir(follow_symlinks=False)
            except OSError:
                is_dir_entry = False
            if not is_dir_entry:
                continue
            if name.startswith("."):
                continue
            self._handle_entity(target, name, p)

    def _handle_entity(self, target: ScanTarget, name: str, path: str) -> None:
        md = os.path.join(path, "SKILL.md")
        if os.path.isfile(md):
            origin = target.origin_for_entities
            owner_id = "public" if origin == Origin.PUBLIC.value else target.owner_id
            pkg = self._register_package(path, origin, owner_id, self._owner_label(origin, owner_id))
            entry = self._new_entry(target, name, path, "entity")
            entry.package_id = pkg.id
        elif target.scope_kind == "public":
            entry = self._new_entry(target, name, path, "unknown")
            add_health(entry.health, entry.health_detail, HealthCode.MISSING.value, "公共库目录缺少 SKILL.md（缺失，只读）")
        else:
            entry = self._new_entry(target, name, path, "unknown")
            add_health(entry.health, entry.health_detail, HealthCode.UNKNOWN.value, "目录不含 SKILL.md，未识别为技能（只读）")
        self.res.entries[entry.id] = entry

    def _handle_link(self, target: ScanTarget, name: str, path: str, lk: str) -> None:
        target_raw = paths.read_link_target(path) or ""
        entry = self._new_entry(target, name, path, "link")
        entry.link_type = lk
        entry.target = target_raw
        if not target_raw:
            add_health(entry.health, entry.health_detail, HealthCode.BROKEN_LINK.value, "无法读取链接目标")
        elif not paths.is_dir(target_raw):
            add_health(entry.health, entry.health_detail, HealthCode.BROKEN_LINK.value, f"链接目标不存在：{target_raw}")
        elif not os.path.isfile(os.path.join(target_raw, "SKILL.md")):
            add_health(entry.health, entry.health_detail, HealthCode.MISSING.value, f"链接目标缺少 SKILL.md：{target_raw}")
        else:
            canonical = paths.norm_path(paths.resolve_real(target_raw))
            origin, owner_id, owner_label = self._classify_target(canonical)
            pkg = self._register_package(canonical, origin, owner_id, owner_label)
            entry.package_id = pkg.id
            if pkg.name.casefold() != name.casefold():
                add_health(entry.health, entry.health_detail, HealthCode.TARGET_CONFLICT.value, f"链接名 {name} 与目标目录名 {pkg.name} 不一致")
            if target.project_id and target.project_root:
                if not paths.is_within(canonical, target.project_root) or not paths.is_within(target_raw, target.project_root):
                    add_health(entry.health, entry.health_detail, HealthCode.OUT_OF_BOUNDARY.value, f"链接目标越出项目边界：{canonical}")
            elif target.scope_kind == "agent" and origin == Origin.EXTERNAL.value:
                add_health(entry.health, entry.health_detail, HealthCode.UNKNOWN.value, f"链接指向已知根目录之外的路径（只读）：{canonical}")
        self.res.entries[entry.id] = entry

    def _scan_protected(self, target: ScanTarget, path: str, name: str) -> None:
        if not paths.is_dir(path):
            return
        for item in paths.iter_dir_entries(path):
            child = paths.norm_path(item.path)
            if paths.link_kind(child) is not None or not paths.is_dir(child):
                continue
            if not os.path.isfile(os.path.join(child, "SKILL.md")):
                continue
            pkg = self._register_package(
                child,
                Origin.SYSTEM.value,
                target.owner_id,
                self._owner_label(Origin.SYSTEM.value, target.owner_id),
                protected=True,
            )
            entry = self._new_entry(target, f"{name}/{item.name}", child, "protected")
            entry.package_id = pkg.id
            entry.note = f"受保护子目录 {name}：只读，不纳入可写管理"
            add_health(entry.health, entry.health_detail, HealthCode.PROTECTED.value, "系统内置保护项，只读，不纳入可写管理")
            self.res.entries[entry.id] = entry

    # ------------------------------------------------------------------
    # 原生发现（逻辑可见，不是链接）
    # ------------------------------------------------------------------
    def _add_native_entries(self) -> None:
        public_entries = sorted(
            (e for e in self.res.entries.values() if e.scope_kind == "public" and e.kind == "entity" and e.package_id),
            key=lambda e: e.name.casefold(),
        )
        for agent in self.cfg.agents:
            if not agent.native_public:
                continue
            for pe in public_entries:
                eid = f"agent:{agent.id}:native:{pe.name}"
                self.res.entries[eid] = SkillEntry(
                    id=eid,
                    scope_id=f"agent:{agent.id}",
                    scope_kind="agent",
                    owner_id=agent.id,
                    dir_label=f"{agent.name} · 原生发现",
                    name=pe.name,
                    path=pe.path,
                    kind="native",
                    package_id=pe.package_id,
                    readonly=True,
                    agent_id=agent.id,
                    note="直接读取公共库，无法单独解绑",
                )

    # ------------------------------------------------------------------
    # 健康与可见性分析
    # ------------------------------------------------------------------
    @staticmethod
    def _add_visible(pkg: Package, agent_id: str, agent_name: str, mode: str) -> None:
        for item in pkg.visible_agents:
            if item["agent_id"] == agent_id:
                # 同一 Agent 既原生发现又自有同名实体时，保留两种模式标记
                modes = set(item.get("modes", [item["mode"]]))
                modes.add(mode)
                item["modes"] = sorted(modes)
                item["mode"] = "+".join(sorted(modes))
                return
        pkg.visible_agents.append({"agent_id": agent_id, "agent_name": agent_name, "mode": mode, "modes": [mode]})

    def _analyze(self) -> None:
        res = self.res
        # 1) 可见 Agent
        for agent in self.cfg.agents:
            if agent.native_public:
                for entry in res.entries.values():
                    if entry.scope_kind == "public" and entry.package_id:
                        self._add_visible(res.packages[entry.package_id], agent.id, agent.name, "native")
            for entry in res.entries.values():
                if entry.scope_kind == "agent" and entry.owner_id == agent.id and entry.kind != "native" and entry.package_id:
                    mode = {"link": "link", "entity": "own", "protected": "protected"}.get(entry.kind, "own")
                    self._add_visible(res.packages[entry.package_id], agent.id, agent.name, mode)

        # 2) 同 Agent / 同项目 / 公共库范围内的重名（不同包）
        def flag_duplicates(scope_entries: list[SkillEntry], scope_label: str) -> None:
            groups: dict[str, list[SkillEntry]] = defaultdict(list)
            for e in scope_entries:
                if e.package_id and e.kind in ("link", "entity", "native"):
                    groups[e.name.casefold()].append(e)
            for name, items in groups.items():
                pids = sorted({e.package_id for e in items if e.package_id})
                if len(pids) <= 1:
                    continue
                desc = "；".join(sorted({res.packages[pid].canonical_path for pid in pids if pid in res.packages}))
                for e in items:
                    add_health(e.health, e.health_detail, HealthCode.DUPLICATE_NAME.value, f"{scope_label} 同时可见多个同名技能 {name}：{desc}")
                for pid in pids:
                    pkg = res.packages.get(pid)
                    if pkg:
                        add_health(pkg.health, pkg.health_detail, HealthCode.DUPLICATE_NAME.value, f"{scope_label} 可见同名冲突：{desc}")

        for agent in self.cfg.agents:
            flag_duplicates(
                [e for e in res.entries.values() if e.scope_kind == "agent" and e.owner_id == agent.id],
                agent.name,
            )
        for proj in res.projects:
            flag_duplicates([e for e in res.entries.values() if e.scope_kind == "project" and e.owner_id == proj.id], f"项目 {proj.name}")
        flag_duplicates([e for e in res.entries.values() if e.scope_kind == "public"], self.cfg.public_library.name)

        # 3) 链接目标与公共库同名技能不一致（Agent 范围）
        public_by_name = {p.name.casefold(): p for p in res.packages.values() if p.origin == Origin.PUBLIC.value}
        for entry in res.entries.values():
            if entry.kind != "link" or not entry.package_id or entry.scope_kind != "agent":
                continue
            pkg = res.packages.get(entry.package_id)
            pub = public_by_name.get(entry.name.casefold())
            if pkg and pub and paths.canon(pkg.canonical_path) != paths.canon(pub.canonical_path):
                add_health(
                    entry.health,
                    entry.health_detail,
                    HealthCode.TARGET_CONFLICT.value,
                    f"链接指向 {pkg.canonical_path}，与公共库同名技能 {pub.canonical_path} 不一致",
                )

        # 4) 跨范围同名独立副本（信息级，不视为重复）
        for pkg in list(res.packages.values()):
            if pkg.origin in (Origin.PUBLIC.value, Origin.SYSTEM.value):
                continue
            pub = public_by_name.get(pkg.name.casefold())
            if pub and paths.canon(pub.canonical_path) != paths.canon(pkg.canonical_path):
                add_health(pkg.health, pkg.health_detail, HealthCode.SAME_NAME_OTHER.value, f"公共库存在同名技能（独立副本，未按同名合并）：{pub.canonical_path}")
                add_health(pub.health, pub.health_detail, HealthCode.SAME_NAME_OTHER.value, f"{pkg.owner_label} 存在同名独立副本：{pkg.canonical_path}")
                if pub.id not in pkg.same_name_packages:
                    pkg.same_name_packages.append(pub.id)
                if pkg.id not in pub.same_name_packages:
                    pub.same_name_packages.append(pkg.id)

        # 5) 入口健康汇总到包
        for entry in res.entries.values():
            if not entry.package_id:
                continue
            pkg = res.packages.get(entry.package_id)
            if not pkg:
                continue
            for code in entry.health:
                for detail in entry.health_detail or [""]:
                    add_health(pkg.health, pkg.health_detail, code, detail)

    def _build_infos(self, targets: list[ScanTarget]) -> None:
        res = self.res
        own_counts: Counter[str] = Counter()
        for e in res.entries.values():
            if e.scope_kind == "agent" and e.kind != "native":
                own_counts[e.owner_id] += 1
        for agent in self.cfg.agents:
            dir_exists = paths.is_dir(agent.skill_dir)
            code, label, note = agent_status(agent, dir_exists, own_counts.get(agent.id, 0))
            native_count = sum(1 for e in res.entries.values() if e.scope_kind == "agent" and e.owner_id == agent.id and e.kind == "native")
            res.agents.append(
                AgentInfo(
                    id=agent.id,
                    name=agent.name,
                    skill_dir=agent.skill_dir,
                    discovery=agent.discovery,
                    link_support=agent.link_support,
                    own_dir=agent.own_dir,
                    dir_exists=dir_exists,
                    status=code,
                    status_label=label,
                    status_note=note,
                    protected_subdirs=list(agent.protected_subdirs),
                    notes=agent.notes,
                    entry_count=own_counts.get(agent.id, 0) + native_count,
                )
            )
        for proj in self.cfg.projects:
            eds = [
                ProjectEntryDir(agent_id=ed.agent_id, rel_path=ed.rel_path, label=ed.label, abs_path=abs_path, exists=paths.is_dir(abs_path))
                for ed, abs_path in proj.resolved_entry_dirs()
            ]
            res.projects.append(
                ProjectInfo(id=proj.id, name=proj.name, root=proj.root, exists=paths.is_dir(proj.root), builtin=proj.builtin, entry_dirs=eds)
            )

    def _build_references(self) -> None:
        res = self.res
        res.guide = parse_codex_guide(self.cfg.guide_path)
        if self.cfg.guide_path and not os.path.isfile(self.cfg.guide_path):
            res.warnings.append(f"未找到 Codex 使用说明书：{self.cfg.guide_path}（仍可查看内置参考和原文）")
        known_names: dict[str, str] = {}
        for pkg in res.packages.values():
            if pkg.origin == Origin.SYSTEM.value:
                continue
            known_names.setdefault(pkg.name.casefold(), pkg.name)
            usage = find_guide_usage(res.guide, pkg.name, pkg.declared_name)
            if usage:
                res.guide_by_package[pkg.id] = usage
        pattern = reference_pattern(known_names)
        for pkg in res.packages.values():
            if pkg.origin == Origin.SYSTEM.value:
                continue
            md = os.path.join(pkg.canonical_path, "SKILL.md")
            if not os.path.isfile(md):
                continue
            text = read_text_head(md, REF_SCAN_CHARS * 2)
            refs = detect_references(pkg.name, text, known_names, pkg.extra, pattern=pattern)
            if refs:
                res.references[pkg.id] = [Reference(skill=r["skill"], kind=r["kind"], detail=r.get("detail", "")) for r in refs]

    def _compute_stats(self) -> None:
        res = self.res
        entries = list(res.entries.values())
        packages = list(res.packages.values())

        def pkg_count(code: str) -> int:
            return sum(1 for p in packages if code in p.health)

        res.stats = {
            "public_packages": sum(1 for p in packages if p.origin == Origin.PUBLIC.value),
            "public_entries": sum(1 for e in entries if e.scope_kind == "public"),
            "agent_owned_packages": sum(1 for p in packages if p.origin == Origin.AGENT.value),
            "project_packages": sum(1 for p in packages if p.origin == Origin.PROJECT.value),
            "system_packages": sum(1 for p in packages if p.origin == Origin.SYSTEM.value),
            "packages_total": len(packages),
            "entries_total": len(entries),
            "links": sum(1 for e in entries if e.kind == "link"),
            "broken_links": sum(1 for e in entries if HealthCode.BROKEN_LINK.value in e.health),
            "native_entries": sum(1 for e in entries if e.kind == "native"),
            "protected_entries": sum(1 for e in entries if e.kind == "protected"),
            "unknown_entries": sum(1 for e in entries if HealthCode.UNKNOWN.value in e.health),
            "missing": pkg_count(HealthCode.MISSING.value) + sum(1 for e in entries if HealthCode.MISSING.value in e.health and not e.package_id),
            "duplicate_name": pkg_count(HealthCode.DUPLICATE_NAME.value),
            "target_conflict": pkg_count(HealthCode.TARGET_CONFLICT.value),
            "out_of_boundary": pkg_count(HealthCode.OUT_OF_BOUNDARY.value),
            "same_name_other": pkg_count(HealthCode.SAME_NAME_OTHER.value),
            "protected_packages": sum(1 for p in packages if p.protected),
            "guide_matched": len(res.guide_by_package),
            "agents_total": len(res.agents),
            "agents_with_dir": sum(1 for a in res.agents if a.dir_exists),
            "projects_total": len(res.projects),
        }

    def run(self) -> ScanResult:
        targets = build_targets(self.cfg)
        for target in targets:
            self._scan_target(target)
        for path, _ in self.managed.values():
            self._register_package(str(path), *self._classify_target(str(path)))
        self._add_native_entries()
        self._build_infos(targets)
        self._analyze()
        self._build_references()
        self._compute_stats()
        return self.res


def scan_environment(cfg: AppConfig) -> ScanResult:
    """扫描整个配置环境（只读）。"""
    t0 = time.perf_counter()
    scanner = _Scanner(cfg)
    res = scanner.run()
    res.scan_seconds = round(time.perf_counter() - t0, 3)
    return res
