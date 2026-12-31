"""Engine：面向 UI / CLI 的门面（扫描、视图行、详情、计划、执行、归档、项目覆盖层）。

UI 不直接操作文件系统，只调用 Engine。
"""
from __future__ import annotations

import copy
import json
import os
from contextlib import nullcontext
from typing import Any

from . import paths
from .categories import classify, OTHER, CATEGORIES
from .tags import TagStore, combine, parse_tags
from .config import (
    PROJECT_ROOT,
    AppConfig,
    apply_overlay,
    load_config,
    load_overlay,
    make_user_project_id,
    save_overlay,
)
from .domain.models import (
    ADAPTATION_SUPPORT_LABELS,
    HEALTH_LABELS,
    HEALTH_SEVERITY,
    KIND_LABELS,
    AdaptationMetadata,
    ArchiveRecord,
    ExecutionResult,
    OperationPlan,
    OperationRequest,
    Origin,
    Package,
    Row,
    ScanResult,
    ScopeInfo,
    SkillEntry,
    health_summary,
    jsonable,
)
from .executor import execute_plan, list_archive, restore_transaction
from .filesystem import GuardError, RealWriteForbidden, WriteGuard
from .management import ManagementGuard
from .metadata import read_skill_preview
from .usage_examples import EXAMPLES
from .planner import Planner
from .scanner import scan_environment

MODE_SHORT = {"native": "原生", "link": "链接", "own": "自有", "protected": "保护"}
_KIND_ORDER = {"entity": 0, "link": 1, "protected": 2, "native": 3, "unknown": 4}


def _codex_builtin(pkg: Package | None) -> bool:
    return bool(pkg and pkg.protected and pkg.owner_id == "codex"
                and os.path.basename(os.path.dirname(pkg.canonical_path)).casefold() == ".system")


class Engine:
    def __init__(self, cfg: AppConfig, *, auto_scan: bool = True, manage: bool = False):
        self.cfg = cfg
        self.tag_store = TagStore(cfg.data_dir)
        self.overlay = load_overlay(cfg.overlay_path)
        apply_overlay(cfg, self.overlay)
        self.guard: WriteGuard | None = self._make_guard() if cfg.is_sandbox else None
        self.managing = manage and cfg.mode == "real" and cfg.policy.get("allow_real_mutations") is True
        self._pending = None
        if self.managing:
            cfg.archive_dir = paths.norm_path(os.path.join(os.environ["LOCALAPPDATA"], "SkillDock", "archive"))
            self.guard = ManagementGuard(cfg)
        self.scan: ScanResult | None = None
        self.planner: Planner | None = None
        if auto_scan:
            self.refresh()

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def batch_library(self):
        from .batch_library import BatchLibrary
        return BatchLibrary(self.library())

    def library(self, project="", custom=""):
        from .library import Library
        return Library(self, project, custom)

    def _make_guard(self) -> WriteGuard:
        real = load_config()
        # 注意：不把整个用户主目录加入拒绝列表（系统临时目录位于其下，测试沙箱在临时目录中）；
        # 改为精确拒绝所有真实技能入口、项目根目录、说明书目录与本项目源码/配置/数据目录。
        deny: list[str] = [os.path.join(real.home, ".agents"), real.public_library.path]
        deny += [a.skill_dir for a in real.agents]
        deny += [p.root for p in real.projects]
        if real.guide_path:
            deny.append(os.path.dirname(real.guide_path))
        deny += [
            str(PROJECT_ROOT / "config"),
            str(PROJECT_ROOT / "skilldock"),
            str(PROJECT_ROOT / "data"),
            str(PROJECT_ROOT / "tests"),
            str(PROJECT_ROOT / "docs"),
        ]
        return WriteGuard(self.cfg.sim_root or "", deny_roots=deny)

    def refresh(self) -> ScanResult:
        return self.accept_scan(self.scan_snapshot())

    def scan_snapshot(self, cfg: AppConfig | None = None) -> ScanResult:
        return scan_environment(cfg or self.cfg)

    def accept_scan(self, result: ScanResult) -> ScanResult:
        self.scan = result
        self._usage = {pkg.id: self._usage_text(pkg) for pkg in result.packages.values()}
        self._automatic = {
            p.id: classify(p.name, p.declared_name, p.description, self._usage[p.id][0], extra=p.extra)
            for p in result.packages.values()
        }
        self._reload_tags()
        self.planner = Planner(self.cfg, self.scan, manage=self.managing)
        return self.scan

    def _reload_tags(self):
        import sqlite3
        self.tag_error = ""
        try:
            self._manual = self.tag_store.load()
        except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
            self._manual = {}
            self.tag_error = f"标签读取失败，请检查本地标签文件：{exc}"
        self._tag_keys = {pkg.id: paths.canon(pkg.canonical_path) for pkg in self.scan.packages.values()}
        self._categories = {pid: self._manual.get(key, self._automatic[pid]) for pid, key in self._tag_keys.items()}
        extra = {tag for tags in self._categories.values() for tag in tags} - set(CATEGORIES)
        self.tag_choices = (*CATEGORIES, *sorted(extra, key=str.casefold))

    def manual_tags(self, pid):
        return self._tag_keys.get(pid) in self._manual

    def edit_tags(self, ids, action, text=""):
        if self.tag_error:
            raise ValueError(self.tag_error)
        tags = parse_tags(text, self.tag_choices)
        if not tags and action != "reset":
            raise ValueError("请填写至少一个标签，或选择恢复自动分类。")
        changes = {}
        for pid in set(ids):
            if pid not in self._tag_keys:
                raise ValueError("存在无法识别的技能，请重新选择。")
            updated = combine(self._categories[pid], tags, action)
            if action in {"add", "remove"} and updated == self._categories[pid]:
                continue
            changes[self._tag_keys[pid]] = updated
        if not changes:
            return
        self.tag_store.save(changes, self._manual)
        self._reload_tags()

    @property
    def is_sandbox(self) -> bool:
        return self.cfg.is_sandbox

    @property
    def mode_label(self) -> str:
        if self.managing:
            return "真实环境 · 可操作"
        return "模拟沙箱 · 可在沙箱内执行" if self.is_sandbox else "只读模式"

    # ------------------------------------------------------------------
    # 左侧树
    # ------------------------------------------------------------------
    def scopes(self) -> list[ScopeInfo]:
        assert self.scan is not None
        scan = self.scan
        out: list[ScopeInfo] = []
        out.append(ScopeInfo(key="overview", label=f"总览（全部技能 {scan.stats.get('packages_total', 0)}）", kind="overview", count=scan.stats.get("packages_total", 0), status="ok"))
        out.append(
            ScopeInfo(
                key="public",
                label=f"公共库（{scan.stats.get('public_packages', 0)}）",
                kind="public",
                count=scan.stats.get("public_packages", 0),
                status="ok" if scan.public.exists else "error",
                note="" if scan.public.exists else "公共库目录不存在",
            )
        )
        managed = sum(p.origin == "managed" for p in scan.packages.values())
        out.append(ScopeInfo(key="managed", label="独立原件库", kind="managed", count=managed,
                             status="ok", note="通过「安装技能」入库，右键可调整客户端分配。"))
        for a in scan.agents:
            status = "warn" if a.status in ("absent", "needs_verification") else "ok"
            out.append(ScopeInfo(key=f"agent:{a.id}", label=f"{a.name}（{a.entry_count}）", kind="agent", count=a.entry_count, status=status, note=a.status_label))
        for p in scan.projects:
            count = len(self.project_rows("project:" + p.id))
            out.append(ScopeInfo(key=f"project:{p.id}", label=f"{p.name}（{count}）", kind="project", count=count, status="ok" if p.exists else "warn", note="" if p.exists else "项目根不存在"))
        protected_count = sum(1 for e in scan.entries.values() if e.kind == "protected")
        if protected_count:
            group = "Codex 系统内置" if all(_codex_builtin(scan.packages.get(e.package_id))
                                                for e in scan.entries.values() if e.kind == "protected") else "保护项"
            out.append(ScopeInfo(key="protected", label=f"{group}（{protected_count}）", kind="protected", count=protected_count, status="info", note="只读，不纳入可写管理"))
        return out

    # ------------------------------------------------------------------
    # 表格行
    # ------------------------------------------------------------------
    def _usage_text(self, pkg: Package) -> tuple[str, str, str]:
        assert self.scan is not None
        usage = self.scan.guide_by_package.get(pkg.id)
        builtin = EXAMPLES.get((pkg.declared_name or pkg.name).casefold())
        if usage and (usage.suitable or usage.example):
            purpose, example, source = usage.suitable, usage.example, "本机说明书"
        elif builtin:
            purpose, example = builtin
            source = "内置参考"
        else:
            purpose, example, source = "", "", "SKILL.md 原文"
        if not example:
            example = f"请介绍 {pkg.name} 适合处理的任务，列出需要提供的材料，并给一个输入和输出示例。"
            source += " · 通用提问示例"
        return purpose or pkg.description or "暂无用途说明", example, source

    def _purpose(self, pkg: Package) -> str:
        reference = self._usage[pkg.id][0]
        if _codex_builtin(pkg):
            return reference
        if pkg.description and reference != pkg.description:
            return f"{pkg.description} · 参考：{reference}"
        return reference

    def project_entries(self, pkg):
        if not pkg or pkg.origin != "project":
            return []
        entries = [e for e in self.scan.entries_for_package(pkg.id) if e.scope_kind == "project"]
        result = []
        for e in sorted(entries, key=lambda e: (e.kind != "entity", e.dir_label)):
            project = self.scan.project(e.owner_id)
            agent_id = next((d.agent_id for d in project.entry_dirs
                             if paths.same_path(d.abs_path, os.path.dirname(e.path))), None) if project else None
            agent = self.scan.agent(agent_id) if agent_id else None
            result.append((agent.name if agent else e.dir_label, "实体" if e.kind == "entity" else "链接", e))
        return result

    def project_rows(self, scope_key, expanded=False):
        rows = self.rows(scope_key)
        if expanded:
            for row in rows:
                entry = self.scan.entries.get(row.entry_id)
                if entry:
                    row.visible = f"{entry.dir_label.split(' · ')[-1]} · {row.kind_label}"
            return rows
        # Keep broken, external and unrecognized entries individually visible.
        groups = {}
        entities = {r.package_id for r in rows if r.kind == "entity"}
        for row in rows:
            pkg = self.scan.packages.get(row.package_id)
            if row.package_id not in entities or not pkg or pkg.origin != "project" or pkg.owner_id != scope_key.split(":", 1)[1]:
                groups[row.key] = row
                continue
            if pkg.id not in groups:
                groups[pkg.id] = self._row_from_package(pkg, scope_key)
            merged = groups[pkg.id]
            merged.health_codes = list(dict.fromkeys([*merged.health_codes, *row.health_codes]))
            merged.health_label, merged.severity = health_summary(merged.health_codes)
        return list(groups.values())

    def _visible_label(self, pkg: Package | None) -> str:
        assert self.scan is not None
        if pkg is None:
            return "—"
        parts: list[str] = []
        for item in pkg.visible_agents:
            modes = item.get("modes") or [item.get("mode", "")]
            mode_txt = "+".join(MODE_SHORT.get(m, m) for m in modes)
            parts.append(f"{item['agent_name']}·{mode_txt}")
        if parts:
            return "、".join(parts)
        if pkg.origin == "project":
            return "、".join(f"{client}·{kind}" for client, kind, _ in self.project_entries(pkg)) or "—"
        labels: list[str] = []
        for e in self.scan.entries_for_package(pkg.id):
            if e.dir_label not in labels:
                labels.append(e.dir_label)
        return "、".join(labels) if labels else ("未分配" if pkg.origin == "managed" else "—")

    def _row_from_entry(self, entry: SkillEntry, scope_key: str) -> Row:
        assert self.scan is not None
        pkg = self.scan.packages.get(entry.package_id) if entry.package_id else None
        codes = list(entry.health)
        if pkg:
            for c in pkg.health:
                if c not in codes:
                    codes.append(c)
        label, sev = health_summary(codes)
        purpose = self._purpose(pkg) if pkg else (entry.health_detail[0] if entry.health_detail else "（未识别为技能）")
        return Row(
            key=f"entry:{entry.id}",
            name=entry.name,
            purpose=purpose,
            description=pkg.description if pkg else "",
            kind=entry.kind,
            kind_label="系统内置" if _codex_builtin(pkg) else KIND_LABELS.get(entry.kind, entry.kind),
            source="Codex 系统内置" if _codex_builtin(pkg) else entry.dir_label,
            visible=self._visible_label(pkg),
            health_codes=codes,
            health_label=label,
            severity=sev,
            path=entry.path,
            scope_key=scope_key,
            entry_id=entry.id,
            package_id=entry.package_id,
            link_type=entry.link_type,
            target=entry.target,
            categories=self._categories.get(entry.package_id, (OTHER,)),
        )

    def _row_from_package(self, pkg: Package, scope_key: str) -> Row:
        codes = list(pkg.health)
        label, sev = health_summary(codes)
        kind = "protected" if pkg.protected else "entity"
        return Row(
            key=f"pkg:{pkg.id}",
            name=pkg.name,
            purpose=self._purpose(pkg),
            description=pkg.description,
            kind=kind,
            kind_label="系统内置" if _codex_builtin(pkg) else ("保护项" if pkg.protected else "实体"),
            source="Codex 系统内置" if _codex_builtin(pkg) else pkg.owner_label,
            visible=self._visible_label(pkg),
            health_codes=codes,
            health_label=label,
            severity=sev,
            path=pkg.canonical_path,
            scope_key=scope_key,
            entry_id=None,
            package_id=pkg.id,
            categories=self._categories[pkg.id],
        )

    def rows(self, scope_key: str) -> list[Row]:
        assert self.scan is not None
        scan = self.scan
        if scope_key == "overview":
            origin_order = {Origin.PUBLIC.value: 0, Origin.AGENT.value: 1, Origin.PROJECT.value: 2, Origin.SYSTEM.value: 3, Origin.EXTERNAL.value: 4}
            pkgs = sorted(scan.packages.values(), key=lambda p: (origin_order.get(p.origin, 9), p.name.casefold(), p.canonical_path.casefold()))
            return [self._row_from_package(p, scope_key) for p in pkgs]
        if scope_key == "managed":
            return [self._row_from_package(p, scope_key) for p in sorted(scan.packages.values(),
                    key=lambda p: p.name.casefold()) if p.origin == "managed"]
        if scope_key == "public":
            entries = sorted(
                (e for e in scan.entries.values() if e.scope_kind == "public"),
                key=lambda e: e.name.casefold(),
            )
            return [self._row_from_entry(e, scope_key) for e in entries]
        if scope_key == "protected":
            entries = sorted(
                (e for e in scan.entries.values() if e.kind == "protected"),
                key=lambda e: (e.owner_id.casefold(), e.name.casefold()),
            )
            return [self._row_from_entry(e, scope_key) for e in entries]
        if scope_key.startswith("agent:"):
            aid = scope_key.split(":", 1)[1]
            entries = sorted(
                (e for e in scan.entries.values() if e.scope_kind == "agent" and e.owner_id == aid),
                key=lambda e: (_KIND_ORDER.get(e.kind, 9), e.name.casefold()),
            )
            return [self._row_from_entry(e, scope_key) for e in entries]
        if scope_key.startswith("project:"):
            pid = scope_key.split(":", 1)[1]
            entries = sorted(
                (e for e in scan.entries.values() if e.scope_kind == "project" and e.owner_id == pid),
                key=lambda e: (e.dir_label.casefold(), _KIND_ORDER.get(e.kind, 9), e.name.casefold()),
            )
            return [self._row_from_entry(e, scope_key) for e in entries]
        return []

    @staticmethod
    def filter_rows(rows: list[Row], query: str = "", status: str = "all", *, hide_builtin: bool = False) -> list[Row]:
        q = query.strip().casefold()
        out: list[Row] = []
        for r in rows:
            if hide_builtin and r.kind == "protected":
                continue
            if q:
                hay = " ".join([r.name, r.purpose, r.description, r.source, r.visible, r.path, r.target, r.health_label, *r.categories, *(c.replace(" ", "") for c in r.categories)]).casefold()
                if q not in hay:
                    continue
            if status == "all":
                pass
            elif status == "issues":
                if r.severity not in ("error", "warn"):
                    continue
            elif status == "ok":
                if r.severity != "ok":
                    continue
            elif status not in r.health_codes:
                continue
            out.append(r)
        return out

    # ------------------------------------------------------------------
    # 详情
    # ------------------------------------------------------------------
    def _adaptation(self, skill_name: str, agent_id: str) -> AdaptationMetadata:
        best: dict[str, Any] | None = None
        for item in self.cfg.adaptation:
            if str(item.get("skill", "")).casefold() != skill_name.casefold():
                continue
            ag = str(item.get("agent", "*"))
            if ag == agent_id:
                best = item
                break
            if ag == "*" and best is None:
                best = item
        if best is None:
            return AdaptationMetadata(skill_id=skill_name, agent_id=agent_id)
        return AdaptationMetadata(
            skill_id=skill_name,
            agent_id=agent_id,
            support=str(best.get("support", "unknown")),
            tool_constraints=[str(x) for x in best.get("tool_constraints", [])],
            notes=str(best.get("notes", "")),
            future_adaptation=str(best.get("future_adaptation", "")),
        )

    def detail(self, row: Row) -> dict[str, Any]:
        assert self.scan is not None
        scan = self.scan
        entry = scan.entries.get(row.entry_id) if row.entry_id else None
        pkg = scan.packages.get(row.package_id) if row.package_id else None
        fields: list[tuple[str, str]] = []
        if entry is not None:
            fields.append(("入口路径", entry.path))
            if entry.kind == "link":
                lt = "Junction" if entry.link_type == "junction" else ("符号链接" if entry.link_type == "symlink" else (entry.link_type or "链接"))
                fields.append(("入口类型", f"链接（{lt}）"))
                fields.append(("链接目标", entry.target or "（无法读取）"))
            else:
                fields.append(("入口类型", KIND_LABELS.get(entry.kind, entry.kind)))
            fields.append(("所属范围", entry.dir_label))
            if entry.note:
                fields.append(("备注", entry.note))
        if pkg is not None:
            fields.append(("真实位置", pkg.canonical_path))
            fields.append(("来源", "Codex 系统内置" if _codex_builtin(pkg) else pkg.owner_label))
            if pkg.declared_name and pkg.declared_name.casefold() != pkg.name.casefold():
                fields.append(("声明名称", pkg.declared_name))
            if pkg.version:
                fields.append(("版本", pkg.version))
            if pkg.license:
                fields.append(("许可", pkg.license))
        if not self.managing or (pkg and pkg.protected):
            fields.append(("管理状态", "受保护 · 仅可查看" if pkg and pkg.protected else self.mode_label))

        codes: list[str] = []
        details: list[str] = []
        for src in (entry.health if entry else [], pkg.health if pkg else []):
            for c in src:
                if c not in codes:
                    codes.append(c)
        for src in (entry.health_detail if entry else [], pkg.health_detail if pkg else []):
            for d in src:
                if d not in details:
                    details.append(d)
        health_label, severity = health_summary(codes)

        visible: list[dict[str, str]] = []
        adaptations: list[dict[str, Any]] = []
        links: list[dict[str, str]] = []
        same_names: list[dict[str, str]] = []
        usages: dict[str, str] | None = None
        refs: list[dict[str, str]] = []
        preview = "（无 SKILL.md 可预览）"
        preview_truncated = False
        preview_path = ""
        if pkg is not None:
            for item in pkg.visible_agents:
                modes = item.get("modes") or [item.get("mode", "")]
                mode_txt = " + ".join(MODE_SHORT.get(m, m) for m in modes)
                visible.append({"agent_id": item["agent_id"], "agent_name": item["agent_name"], "mode": mode_txt})
                ad = self._adaptation(pkg.name, item["agent_id"])
                adaptations.append(
                    {
                        "agent_id": item["agent_id"],
                        "agent_name": item["agent_name"],
                        "support": ad.support,
                        "support_label": ADAPTATION_SUPPORT_LABELS.get(ad.support, ad.support),
                        "tool_constraints": ad.tool_constraints,
                        "notes": ad.notes,
                        "future_adaptation": ad.future_adaptation,
                    }
                )
            for ref in sorted(scan.entries_for_package(pkg.id), key=lambda e: (e.scope_id.casefold(), e.name.casefold())):
                if entry is not None and ref.id == entry.id:
                    continue
                rl, rsev = health_summary(ref.health)
                links.append(
                    {
                        "scope": ref.dir_label,
                        "name": ref.name,
                        "kind_label": KIND_LABELS.get(ref.kind, ref.kind),
                        "health_label": rl,
                        "severity": rsev,
                        "path": ref.path,
                        "target": ref.target or pkg.canonical_path,
                    }
                )
            for qid in pkg.same_name_packages:
                other = scan.packages.get(qid)
                if other:
                    ol, _ = health_summary(other.health)
                    same_names.append({"owner": other.owner_label, "name": other.name, "path": other.canonical_path, "health_label": ol})
            usage = scan.guide_by_package.get(pkg.id)
            if usage:
                usages = {"section": usage.section, "ends": usage.ends, "suitable": usage.suitable, "example": usage.example, "source": usage.source}
            for r in scan.references.get(pkg.id, []):
                refs.append({"skill": r.skill, "kind_label": "声明" if r.kind == "declared" else "文本提及", "detail": r.detail})
            md = os.path.join(pkg.canonical_path, "SKILL.md")
            preview_path = md
            if os.path.isfile(md):
                preview, preview_truncated = read_skill_preview(md)
            else:
                preview = "（缺少 SKILL.md）"
        return {
            "key": row.key,
            "name": row.name,
            "kind_label": row.kind_label,
            "codex_builtin": _codex_builtin(pkg),
            "health_label": health_label,
            "severity": severity,
            "health_codes": codes,
            "health_details": details,
            "fields": fields,
            "visible": visible,
            "adaptations": adaptations,
            "links": links,
            "same_names": same_names,
            "usages": usages,
            "usage_text": self._usage[pkg.id] if pkg else None,
            "references": refs,
            "preview": preview,
            "preview_truncated": preview_truncated,
            "preview_path": preview_path,
            "project_entries": [(a,k) for a,k,_ in self.project_entries(pkg)],
            "project_local": bool(pkg and pkg.origin == "project" and not visible),
            "notes": list(pkg.notes) if pkg else [],
        }

    # ------------------------------------------------------------------
    # 计划 / 执行 / 归档
    # ------------------------------------------------------------------
    def plan(self, req: OperationRequest) -> OperationPlan:
        assert self.planner is not None
        plan = self.planner.plan(req)
        if self.managing:
            self._pending = None
            if plan.executable:
                try:
                    state = self.guard.snapshot(plan)
                except (OSError, RuntimeError) as exc:
                    self.planner._conflict(plan, "managed_scope", "block", str(exc))
                    plan.executable = False
                else:
                    self._pending = copy.deepcopy((req, plan, state))
        return plan

    def execute(self, plan: OperationPlan, *, permanent: bool = False) -> ExecutionResult:
        if self.guard is None:
            raise RealWriteForbidden("当前为只读模式")
        if self.managing:
            if self._pending is None or self._pending[1] != plan:
                raise GuardError("操作信息已过期，请重新确认。")
            req, approved, before = self._pending
            self._pending = None
            with self.guard.exclusive():
                live = Planner(self.cfg, self.scan_snapshot(), manage=True,
                               ids=(approved.txn_id, approved.plan_id)).plan(req)
                live.created_at = approved.created_at
                if live != approved or self.guard.snapshot(live) != before:
                    raise GuardError("技能或关联入口已变化，请刷新并重新确认")
                result = execute_plan(live, self.guard, archive_dir=self.cfg.archive_dir, permanent=permanent)
        else:
            result = execute_plan(plan, self.guard, archive_dir=self.cfg.archive_dir, permanent=permanent)
        self.refresh()
        return result

    def restore(self, txn_id: str) -> ExecutionResult:
        if self.guard is None:
            raise RealWriteForbidden("当前为只读模式")
        if self.managing:
            self._pending = None
            with self.guard.exclusive():
                result = restore_transaction(self.cfg.archive_dir, txn_id, self.guard)
        else:
            result = restore_transaction(self.cfg.archive_dir, txn_id, self.guard)
        self.refresh()
        return result

    def archive_records(self) -> list[ArchiveRecord]:
        return list_archive(self.cfg.archive_dir)

    # ------------------------------------------------------------------
    # 项目扫描根目录（只改覆盖层配置，不动任何技能文件）
    # ------------------------------------------------------------------
    def project_for_migration(self, root: str):
        """Reuse a registered folder even if it only became available after the scan."""
        folder = paths.norm_path(root)
        if self.cfg.is_sandbox:
            self.guard.check(folder)
        if not paths.is_dir(folder) or paths.is_reparse_point(folder) or not paths.same_path(paths.resolve_real(folder), folder):
            raise ValueError("请选择可访问的项目原始目录，不能使用链接。")
        for project in self.cfg.projects:
            if paths.same_path(project.root, folder):
                self.refresh()
                return project
        return self.add_project(folder)

    def _config_lock(self):
        """项目覆盖层读改写用现有操作锁串行化（仅真实管理模式有锁；沙箱/只读用空上下文）。"""
        if self.managing and self.guard is not None:
            return self.guard.exclusive()
        return nullcontext()

    def add_project(self, root: str, name: str | None = None) -> Any:
        root_p = paths.norm_path(root)
        if not paths.is_dir(root_p):
            raise ValueError(f"目录不存在：{root_p}")
        for p in self.cfg.projects:
            if paths.same_path(p.root, root_p):
                raise ValueError(f"该目录已在项目列表中：{p.name}")
        pid = make_user_project_id(root_p)
        with self._config_lock():
            # 重新读取磁盘上的覆盖层：另一窗口刚写入的项目不能被本窗口的旧快照覆盖。
            overlay = load_overlay(self.cfg.overlay_path)
            for item in overlay.get("added", []):
                if item.get("id") == pid or (item.get("root") and paths.same_path(item["root"], root_p)):
                    raise ValueError(f"该目录已在项目列表中：{item.get('name') or pid}")
            overlay.setdefault("added", []).append({"id": pid, "name": name or os.path.basename(root_p) or pid, "root": root_p})
            overlay["hidden"] = [h for h in overlay.get("hidden", []) if h != pid]
            save_overlay(self.cfg.overlay_path, overlay)
        self.overlay = overlay
        apply_overlay(self.cfg, self.overlay)
        self.refresh()
        return self.cfg.project(pid)

    def remove_project(self, project_id: str) -> None:
        proj = self.cfg.project(project_id)
        if proj is None:
            raise ValueError(f"未找到项目：{project_id}")
        with self._config_lock():
            overlay = load_overlay(self.cfg.overlay_path)
            if proj.builtin:
                hidden = overlay.setdefault("hidden", [])
                if project_id not in hidden:
                    hidden.append(project_id)
            else:
                overlay["added"] = [a for a in overlay.get("added", []) if a.get("id") != project_id]
            save_overlay(self.cfg.overlay_path, overlay)
        self.overlay = overlay
        self.cfg.projects = [p for p in self.cfg.projects if p.id != project_id]
        self.refresh()

    # ------------------------------------------------------------------
    # 导出
    # ------------------------------------------------------------------
    def export_scan_dict(self) -> dict[str, Any]:
        assert self.scan is not None
        scan = self.scan
        return {
            "generated_at": scan.generated_at,
            "environment": scan.environment,
            "root": scan.root,
            "scan_seconds": scan.scan_seconds,
            "stats": scan.stats,
            "warnings": scan.warnings,
            "public": jsonable(scan.public),
            "agents": jsonable(scan.agents),
            "projects": jsonable(scan.projects),
            "packages": [jsonable(p) for p in sorted(scan.packages.values(), key=lambda p: (p.origin, p.name.casefold(), p.canonical_path.casefold()))],
            "entries": [jsonable(e) for e in sorted(scan.entries.values(), key=lambda e: (e.scope_id, e.name.casefold()))],
            "guide_matched": sorted(scan.guide.keys()),
            "references": {scan.packages[pid].name + "|" + pid: [jsonable(r) for r in refs] for pid, refs in scan.references.items() if pid in scan.packages},
        }

    def export_scan_json(self, path: str) -> str:
        data = self.export_scan_dict()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return path

    def summary_lines(self) -> list[str]:
        assert self.scan is not None
        s = self.scan.stats
        lines = [
            f"SkillDock 只读盘点 · 模式：{self.mode_label}",
            f"扫描根：{self.scan.root} · 耗时 {self.scan.scan_seconds:.2f}s",
            f"公共库 {s.get('public_packages')} 个原件 · Agent {s.get('agents_total')} 个（有目录 {s.get('agents_with_dir')}）· 项目 {s.get('projects_total')} 个",
            f"技能包 {s.get('packages_total')} 个 · 入口 {s.get('entries_total')} 个（链接 {s.get('links')}、原生发现 {s.get('native_entries')}、保护项 {s.get('protected_entries')}、未知 {s.get('unknown_entries')}）",
            f"异常：断链 {s.get('broken_links')} · 缺失 {s.get('missing')} · 重名 {s.get('duplicate_name')} · 目标冲突 {s.get('target_conflict')} · 越界 {s.get('out_of_boundary')} · 同名独立 {s.get('same_name_other')}",
            f"已知用途命中：{s.get('guide_matched')} 个技能包（来源：Codex 使用说明书，仅作参考不是安装状态真值）",
        ]
        for a in self.scan.agents:
            lines.append(f"  Agent {a.name}: {a.status_label} · 目录 {'存在' if a.dir_exists else '不存在'} · 可见/自有入口 {a.entry_count}")
        for p in self.scan.projects:
            lines.append(f"  项目 {p.name}: {'存在' if p.exists else '不存在'} · 入口目录 {sum(1 for ed in p.entry_dirs if ed.exists)}/{len(p.entry_dirs)}")
        for w in self.scan.warnings:
            lines.append(f"  提示：{w}")
        return lines
