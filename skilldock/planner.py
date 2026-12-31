"""操作计划器（干运行）：只读快照 + 配置 → OperationPlan（步骤、冲突、受影响入口）。

不触碰文件系统；本机管理模式由 Engine 单独开启，
存在阻塞冲突时禁止执行。
"""
from __future__ import annotations

import os
import re
import secrets
from datetime import datetime

from . import hashing, paths
from .config import AppConfig, project_skill_dir
from .domain.models import (
    Conflict,
    HealthCode,
    OperationPlan,
    OperationRequest,
    Origin,
    Package,
    PlanStep,
    ScanResult,
    SkillEntry,
    now_iso,
)

LINK_ACTIONS = {"bind", "unbind", "share"}
MODE_LABELS = {"link": "逐技能链接", "native": "原生发现", "own": "自有实体", "protected": "保护项"}


def _safe_scope(scope_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", scope_id).strip("_") or "scope"


class Planner:
    def __init__(self, cfg: AppConfig, scan: ScanResult, *, manage=False, ids=None):
        self.manage = manage
        self.ids = ids
        self.cfg = cfg
        self.scan = scan
        self.archive_dir = cfg.archive_dir

    # ------------------------------------------------------------------
    # 公共辅助
    # ------------------------------------------------------------------
    def _ids(self, op: str) -> tuple[str, str]:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        txn_id = f"{stamp}-{op}-{secrets.token_hex(2)}"
        return txn_id, f"plan-{op}-{secrets.token_hex(3)}"

    def _new_plan(self, op: str, title: str, summary: str) -> OperationPlan:
        txn_id, plan_id = self.ids or self._ids(op)
        return OperationPlan(
            plan_id=plan_id,
            txn_id=txn_id,
            op=op,
            title=title,
            summary=summary,
            environment="sandbox" if self.cfg.is_sandbox else "real",
            executable=False,
            requires_sandbox=True,
            created_at=now_iso(),
            archive_dir=self.archive_dir,
            manifest_path=paths.norm_path(os.path.join(self.archive_dir, txn_id, "manifest.json")),
        )

    @staticmethod
    def _step(plan: OperationPlan, action: str, description: str, **params) -> None:
        plan.steps.append(PlanStep(index=len(plan.steps), action=action, description=description, params=params))

    @staticmethod
    def _conflict(plan: OperationPlan, code: str, severity: str, message: str) -> None:
        plan.conflicts.append(Conflict(code=code, severity=severity, message=message))

    def _finalize(self, plan: OperationPlan) -> OperationPlan:
        if self.manage and plan.environment == "real":
            plan.requires_sandbox = False
            plan.executable = not plan.blocking() and bool(plan.steps)
            return plan
        if plan.environment != "sandbox":
            self._conflict(
                plan,
                "real_read_only",
                "info",
                "当前为只读模式，只能查看操作详情。",
            )
            plan.executable = False
            return plan
        sim_root = self.cfg.sim_root or ""
        for step in plan.steps:
            for key, value in step.params.items():
                if key in ("path", "src", "dst", "staging", "link", "target", "archive_path", "a", "b", "old_target", "new_target") and isinstance(value, str):
                    if value and not paths.is_within(value, sim_root):
                        self._conflict(plan, "out_of_sandbox", "block", f"步骤路径越出模拟根：{value}")
        plan.executable = (not plan.blocking()) and bool(plan.steps)
        return plan

    def _archive_link(self, txn_id: str, entry: SkillEntry) -> str:
        return paths.norm_path(os.path.join(self.archive_dir, txn_id, "links", _safe_scope(entry.scope_id), entry.name))

    def _archive_pkg(self, txn_id: str, category: str, name: str) -> str:
        return paths.norm_path(os.path.join(self.archive_dir, txn_id, category, name))

    def _entry_dict(self, entry: SkillEntry, action: str, **extra) -> dict[str, str]:
        d = {
            "entry_id": entry.id,
            "scope": entry.dir_label,
            "name": entry.name,
            "kind": entry.kind,
            "action": action,
            "path": entry.path,
            "target": entry.target or (self.scan.packages[entry.package_id].canonical_path if entry.package_id and entry.package_id in self.scan.packages else ""),
        }
        d.update({k: str(v) for k, v in extra.items()})
        return d

    def _agent_dict(self, agent_id: str, action: str, **extra) -> dict[str, str]:
        agent = self.scan.agent(agent_id)
        d = {"agent_id": agent_id, "agent_name": agent.name if agent else agent_id, "action": action}
        d.update({k: str(v) for k, v in extra.items()})
        return d

    def _public_entry_for_pkg(self, pkg: Package) -> SkillEntry | None:
        for e in self.scan.entries.values():
            if e.scope_kind == "public" and e.package_id == pkg.id and e.kind == "entity":
                return e
        return None

    def _native_agents_for_pkg(self, pkg: Package) -> list[dict[str, str]]:
        out = []
        for item in pkg.visible_agents:
            if "native" in item.get("modes", [item.get("mode", "")]):
                out.append(item)
        return out

    def _resolve_package(self, req: OperationRequest) -> Package | None:
        if req.package_id:
            return self.scan.packages.get(req.package_id)
        if req.entry_id:
            entry = self.scan.entries.get(req.entry_id)
            if entry and entry.package_id:
                return self.scan.packages.get(entry.package_id)
        return None

    # ------------------------------------------------------------------
    # 入口
    # ------------------------------------------------------------------
    def plan(self, req: OperationRequest) -> OperationPlan:
        handlers = {
            "bind": self._plan_bind,
            "unbind": self._plan_unbind,
            "delete_owned": self._plan_delete_owned,
            "delete_public": self._plan_public_exit,
            "to_project": self._plan_project,
            "promote": self._plan_promote,
            "share": self._plan_share,
            "migrate": self._plan_migrate,
        }
        if req.op not in handlers:
            raise ValueError(f"未知操作：{req.op}")
        return self._finalize(handlers[req.op](req))

    # ------------------------------------------------------------------
    # 绑定：公共原件 -> 逐技能链接 Agent（创建链接，不复制）
    # ------------------------------------------------------------------
    def _plan_bind(self, req: OperationRequest) -> OperationPlan:
        plan = self._new_plan("bind", "绑定到 Agent（创建链接，不复制）", "")
        pkg = self._resolve_package(req)
        if pkg is None:
            self._conflict(plan, "missing_package", "block", "未找到要绑定的技能包。")
            return plan
        agent_id = req.agent_id or ""
        agent = self.cfg.agent(agent_id)
        if agent is None:
            self._conflict(plan, "unknown_agent", "block", f"未知 Agent：{agent_id or '（未指定）'}")
            return plan
        plan.title = f"绑定 {pkg.name} 到 {agent.name}"
        if pkg.origin != Origin.PUBLIC.value:
            self._conflict(plan, "not_public", "block", f"只能把公共库原件绑定到逐技能链接 Agent；当前来源是 {pkg.owner_label}。")
            return plan
        if pkg.protected:
            self._conflict(plan, "protected", "block", "保护项只读，不纳入可写管理。")
            return plan
        if agent.native_public:
            self._conflict(
                plan,
                "native_discovery",
                "block",
                f"{agent.name} 直接读取公共库，无需单独绑定。",
            )
            return plan
        if not agent.link_support:
            self._conflict(plan, "link_unsupported", "block", f"{agent.name} 不支持逐技能链接。")
            return plan
        if not paths.is_dir(agent.skill_dir):
            self._conflict(plan, "agent_dir_absent", "block", f"{agent.name} 技能目录不存在；不为未创建/已卸载客户端创建目录。")
            return plan
        link_path = paths.norm_path(os.path.join(agent.skill_dir, pkg.name))
        if paths.lexists(link_path):
            lk = paths.link_kind(link_path)
            if lk is not None:
                existing_target = paths.read_link_target(link_path) or ""
                if paths.canon(existing_target) == paths.canon(pkg.canonical_path):
                    self._conflict(plan, "already_bound", "info", f"{agent.name} 已存在指向该原件的链接，无需重复绑定。")
                else:
                    self._conflict(plan, "target_conflict", "block", f"目标位置已存在链接，指向 {existing_target}，与当前公共原件不一致；请先解除旧入口。")
            else:
                self._conflict(plan, "name_conflict", "block", f"{agent.name} 已存在同名实体：{link_path}；请先迁移/提升或改名，不覆盖实体。")
            return plan
        plan.summary = f"在 {agent.name} 中创建指向公共库 {pkg.name} 的链接，不复制文件。"
        self._step(plan, "create_junction", f"创建链接：{link_path} → {pkg.canonical_path}（不复制文件）", link=link_path, target=pkg.canonical_path)
        self._step(plan, "verify_link", "校验链接可解析到公共原件且 SKILL.md 可读", link=link_path, target=pkg.canonical_path)
        self._step(plan, "write_manifest", "保存恢复记录")
        plan.affected_entries.append(
            {"entry_id": "(新建)", "scope": agent.name, "name": pkg.name, "kind": "link", "action": "创建链接", "path": link_path, "target": pkg.canonical_path}
        )
        plan.affected_agents.append(self._agent_dict(agent_id, "创建逐技能链接", mode="link"))
        plan.notes.append("编辑公共库原件后，使用此链接的客户端也会读到更新。")
        plan.notes.append("Codex 和 DSH 直接读取公共库，无需单独绑定。")
        return plan

    # ------------------------------------------------------------------
    # 解除单个入口（只移除链接自身，不删目标）
    # ------------------------------------------------------------------
    def _plan_unbind(self, req: OperationRequest) -> OperationPlan:
        if req.entry_ids:
            ids = tuple(dict.fromkeys(req.entry_ids))
            plan = self._new_plan("unbind", f"批量解除 {len(ids)} 个链接入口",
                                  f"仅移除选中的 {len(ids)} 个链接，保留技能原件及其他入口。")
            planner = Planner(self.cfg, self.scan, manage=self.manage, ids=(plan.txn_id, plan.plan_id))
            projects = set()
            for eid in ids:
                entry = self.scan.entries.get(eid)
                if entry:
                    projects.add(entry.owner_id if entry.scope_kind == "project" else None)
                part = planner._plan_unbind(OperationRequest("unbind", entry_id=eid))
                plan.conflicts.extend(part.conflicts)
                if part.blocking() or len(projects) > 1:
                    if len(projects) > 1:
                        self._conflict(plan, "mixed_scope", "block", "请分项目选择链接入口。")
                    plan.steps.clear()
                    return plan
                for step in part.steps:
                    if step.action != "write_manifest":
                        self._step(plan, step.action, step.description, **step.params)
                plan.affected_entries.extend(part.affected_entries)
                plan.affected_agents.extend(part.affected_agents)
            self._step(plan, "write_manifest", "保存本批链接关系，支持整批恢复")
            plan.notes.append("暂时归档可整批恢复。若任一入口校验失败，整批取消。")
            return plan
        plan = self._new_plan("unbind", "解除单个入口（只移除链接，不删目标）", "")
        entry = self.scan.entries.get(req.entry_id or "")
        if entry is None:
            self._conflict(plan, "missing_entry", "block", "未找到要解除的入口。")
            return plan
        plan.title = f"解除入口 {entry.dir_label} / {entry.name}"
        if entry.kind == "native":
            self._conflict(plan, "native_discovery", "block", "该客户端直接读取公共库，没有可单独解除的链接。")
            return plan
        if entry.kind != "link":
            self._conflict(plan, "not_a_link", "block", f"该入口类型为 {entry.kind}，不是链接；删除实体请使用“删除独立原件/公共原件”。")
            return plan
        if entry.package_id:
            pkg = self.scan.packages.get(entry.package_id)
            if pkg and pkg.origin == "managed":
                self._conflict(plan, "managed", "block", "请在独立原件库中调整客户端分配。")
                return plan
            if pkg and pkg.protected:
                self._conflict(plan, "protected", "block", "保护项只读，不纳入可写管理。")
                return plan
        archive_path = self._archive_link(plan.txn_id, entry)
        target_exists = bool(entry.target) and paths.is_dir(entry.target)
        plan.summary = f"仅解除 {entry.dir_label}/{entry.name} 的链接入口：移入归档区保存（可恢复），目标 {entry.target or '（未知）'} 不受影响。"
        self._step(plan, "assert_link", f"确认入口是链接：{entry.path}", path=entry.path)
        if entry.scope_kind == "project":
            if not target_exists or paths.link_kind(entry.path) != "junction":
                self._conflict(plan, "invalid_project_link", "block", "仅支持解除目标有效的项目目录联接。")
                return plan
            for other in self.scan.entries.values():
                if other.kind == "link" and other.target and paths.same_path(other.target, entry.path):
                    self._conflict(plan, "dependent_link", "block", f"请先解除依赖此入口的链接 {other.path}")
                    return plan
            plan.summary = f"仅解除 {entry.path}，保留目标 {entry.target}。链接关系将保存到归档，可恢复。"
            self._step(plan, "project_link", "记录链接目标并解除项目入口", path=entry.path,
                       target=entry.target, source_id=entry.owner_id)
        else:
            self._step(plan, "archive_link", f"将链接入口移入归档区：{entry.path} → {archive_path}（只移动链接自身）", path=entry.path, archive_path=archive_path)
        self._step(plan, "write_manifest", "保存恢复记录")
        plan.affected_entries.append(self._entry_dict(entry, "解除链接并归档"))
        if entry.scope_kind == "agent":
            plan.affected_agents.append(self._agent_dict(entry.owner_id, "移除逐技能链接", mode="link"))
        plan.notes.append("只删除链接入口自身，不删除也不修改链接目标。")
        plan.notes.append("归档后仍可从“归档与恢复”还原该链接入口。")
        if not target_exists:
            self._conflict(plan, "broken_link", "warn", f"该入口当前是断链（目标不存在：{entry.target or '未知'}）；解除可清理该链接。")
        return plan

    # ------------------------------------------------------------------
    # 删除独立原件（先列出并解除所有指向它的已登记入口）
    # ------------------------------------------------------------------
    def _project_links(self, plan, pkg, links):
        if any(ref.scope_kind != "project" or ref.owner_id != pkg.owner_id or
               ref.link_type != "junction" or not ref.target
               for ref in links):
            self._conflict(plan, "foreign_link", "block", "存在跨项目或不支持的链接，无法安全处理。")
            return []
        # Detach outside-in; restore in reverse so intermediate junctions exist.
        pending = list(links)
        links = []
        while pending:
            targets = {paths.canon(e.target) for e in pending}
            leaves = [e for e in pending if paths.canon(e.path) not in targets]
            if not leaves:
                self._conflict(plan, "project_cycle", "block", "项目入口存在循环。")
                return []
            links.extend(leaves)
            pending = [e for e in pending if e not in leaves]
        known = {paths.canon(e.path) for e in links} | {paths.canon(pkg.canonical_path)}
        if any(paths.canon(e.target) not in known for e in links):
            self._conflict(plan, "unknown_target", "block", "链接链路包含未登记目录。")
            return []
        return links

    def _batch_delete_owned(self, ids):
        plan = self._new_plan("delete_owned", "批量删除独立原件", "")
        planner = Planner(self.cfg, self.scan, manage=self.manage, ids=(plan.txn_id, plan.plan_id))
        links, entities = [], []
        owners, names = set(), set()
        for eid in dict.fromkeys(ids):
            entry = self.scan.entries.get(eid)
            pkg = self.scan.packages.get(entry.package_id) if entry else None
            if not pkg or entry.kind != "entity" or pkg.origin not in ("agent", "project") or pkg.protected:
                self._conflict(plan, "not_owned", "block", "请只选择客户端自有或项目内的独立原件。")
                return plan
            owners.add((pkg.origin, pkg.owner_id))
            if len(owners) > 1 or pkg.name.casefold() in names:
                self._conflict(plan, "mixed_scope", "block", "请选择同一客户端或项目内名称不同的独立原件。")
                return plan
            names.add(pkg.name.casefold())
            part = planner._plan_delete_owned(OperationRequest("delete_owned", entry_id=eid))
            for conflict in part.conflicts:
                if conflict not in plan.conflicts:
                    plan.conflicts.append(conflict)
            if part.blocking():
                return plan
            for step in part.steps:
                if step.action in ("archive_link", "project_link"):
                    links.append(step)
                elif step.action in ("archive_entity", "project_entity"):
                    entities.append(step)
            plan.affected_entries.extend(part.affected_entries)
            plan.affected_agents.extend(part.affected_agents)
        if not entities or len(entities) != len(names):
            self._conflict(plan, "missing_package", "block", "原件数量不匹配，请刷新后重新选择。")
            return plan
        plan.title = f"批量删除 {len(entities)} 个独立原件（{pkg.owner_label}）"
        plan.summary = f"将移除 {len(entities)} 个技能目录和 {len(links)} 个关联链接。公共库同名原件保持不变。"
        for step in links + entities:
            self._step(plan, step.action, step.description, **step.params)
        self._step(plan, "write_manifest", "保存本批原件与链接的恢复记录")
        plan.notes.append("暂时归档可整批恢复。此操作不会自动建立公共库链接。")
        return plan

    def _plan_delete_owned(self, req: OperationRequest) -> OperationPlan:
        if req.entry_ids:
            return self._batch_delete_owned(req.entry_ids)
        plan = self._new_plan("delete_owned", "删除独立原件（先解除全部指向它的入口）", "")
        entry = self.scan.entries.get(req.entry_id or "") if req.entry_id else None
        pkg = self._resolve_package(req)
        if (entry is not None and entry.kind == "protected") or (pkg is not None and (pkg.protected or pkg.origin == Origin.SYSTEM.value)):
            self._conflict(plan, "protected", "block", "保护项只读，不纳入可写管理。")
            return plan
        if entry is not None and req.entry_id and entry.kind != "entity":
            if entry.kind == "link":
                self._conflict(plan, "not_entity", "block", "该入口是链接，请使用“解除入口”；“删除独立原件”只作用于实体原件。")
            elif entry.kind == "native":
                self._conflict(plan, "native_discovery", "block", "该客户端直接读取公共库，没有独立原件可删。")
            else:
                self._conflict(plan, "not_entity", "block", f"该入口类型为 {entry.kind}，不能按独立原件删除。")
            return plan
        if pkg is None:
            self._conflict(plan, "missing_package", "block", "未找到要删除的独立原件。")
            return plan
        plan.title = f"删除独立原件 {pkg.name}（{pkg.owner_label}）"
        if pkg.origin == Origin.PUBLIC.value:
            self._conflict(plan, "use_delete_public", "block", "这是公共库原件，请使用“删除公共原件”（会列出所有受影响 Agent 与原生发现）。")
            return plan
        if pkg.protected or pkg.origin == Origin.SYSTEM.value:
            self._conflict(plan, "protected", "block", "保护项只读，不纳入可写管理。")
            return plan
        if pkg.origin not in (Origin.AGENT.value, Origin.PROJECT.value):
            self._conflict(plan, "not_owned", "block", f"该原件来源为 {pkg.owner_label}，不在可管理的独立原件范围内。")
            return plan
        if pkg.origin == Origin.PROJECT.value:
            proj = self.cfg.project(pkg.owner_id)
            if proj and not paths.is_within(pkg.canonical_path, proj.root):
                self._conflict(plan, "out_of_boundary", "block", "原件路径越出所属项目边界，拒绝操作。")
                return plan
        referring = sorted(
            (e for e in self.scan.entries.values() if e.kind == "link" and e.package_id == pkg.id),
            key=lambda e: (e.scope_id.casefold(), e.name.casefold()),
        )
        if entry is None:
            # 由 package_id 发起时，定位实体入口（用于显示）
            ent_entries = [e for e in self.scan.entries.values() if e.kind == "entity" and e.package_id == pkg.id]
            entry = ent_entries[0] if ent_entries else None
        for ref in referring:
            if HealthCode.OUT_OF_BOUNDARY.value in ref.health:
                self._conflict(plan, "out_of_boundary", "block", f"存在越界链接入口，拒绝自动处理：{ref.path} → {ref.target}")
                return plan
        local = pkg.origin == Origin.PROJECT.value
        if local:
            referring = self._project_links(plan, pkg, referring)
            if plan.blocking():
                return plan
        plan.summary = (
            f"删除独立原件 {pkg.name}（{pkg.owner_label}）：先解除并归档 {len(referring)} 个指向它的已登记链接入口，"
            f"再把原件整体移入归档区（可恢复）。"
        )
        for ref in referring:
            if local:
                self._step(plan, "project_link", f"记录并解除入口：{ref.path}",
                           path=ref.path, target=ref.target, source_id=pkg.owner_id)
            else:
                ap = self._archive_link(plan.txn_id, ref)
                self._step(plan, "archive_link", f"先解除链接入口：{ref.dir_label}/{ref.name} → 归档区", path=ref.path, archive_path=ap)
            plan.affected_entries.append(self._entry_dict(ref, "解除链接并归档"))
            if ref.scope_kind == "agent":
                plan.affected_agents.append(self._agent_dict(ref.owner_id, "移除指向原件的链接", mode="link"))
        pkg_archive = self._archive_pkg(plan.txn_id, "package", pkg.name)
        if local:
            self._step(plan, "project_entity", f"复制并校验项目原件后移除原目录：{pkg.canonical_path}",
                       path=pkg.canonical_path, archive_path=pkg_archive, source_id=pkg.owner_id)
        else:
            self._step(plan, "archive_entity", f"将原件目录整体移入归档区：{pkg.canonical_path} → {pkg_archive}", path=pkg.canonical_path, archive_path=pkg_archive)
        self._step(plan, "write_manifest", "保存恢复记录")
        if entry is not None:
            plan.affected_entries.append(self._entry_dict(entry, "删除独立原件（归档）"))
        if pkg.origin == Origin.PROJECT.value:
            self._conflict(plan, "project_scope", "warn", f"将移除 {pkg.owner_label} 内的技能原件及已列出的关联链接。")
        if not referring:
            plan.notes.append("当前没有其他已登记入口指向该原件。")
        plan.notes.append("任一步失败将回滚（恢复链接与原件）；归档后可恢复。")
        return plan

    # ------------------------------------------------------------------
    # 删除公共原件（列出所有受影响 Agent 与原生发现，先解链再处理实体）
    # ------------------------------------------------------------------
    def _plan_project(self, req):
        ids = tuple(dict.fromkeys(req.package_ids))
        if not ids:
            return self._plan_public_exit(req)
        plan = self._new_plan("to_project", "批量迁移到项目", "")
        planner = Planner(self.cfg, self.scan, manage=self.manage, ids=(plan.txn_id, plan.plan_id))
        names = set()
        warnings = []
        for pid in ids:
            pkg = self.scan.packages.get(pid)
            if not pkg:
                self._conflict(plan, "missing_package", "block", "部分技能已失效，请刷新后重选。")
                return plan
            key = os.path.basename(pkg.canonical_path).casefold()
            if key in names:
                self._conflict(plan, "duplicate_destination", "block", f"不同原件同名：{pkg.name}。请分开处理。")
                return plan
            names.add(key)
            part = planner._plan_public_exit(OperationRequest("to_project", package_id=pid,
                                              project_id=req.project_id, agent_id=req.agent_id))
            if part.blocking():
                for err in part.blocking():
                    self._conflict(plan, err.code, "block", f"{pkg.name} · {err.message}")
                plan.steps.clear()
                return plan
            if len(ids) == 1:
                return part
            for step in part.steps:
                if step.action != "write_manifest":
                    self._step(plan, step.action, f"{pkg.name} · {step.description}", **step.params)
            plan.affected_entries.extend(part.affected_entries)
            for item in part.affected_agents:
                if item not in plan.affected_agents:
                    plan.affected_agents.append(item)
            for issue in part.conflicts:
                if issue.message not in warnings:
                    warnings.append(issue.message)
        project = self.cfg.project(req.project_id)
        plan.title = f"迁移 {len(ids)} 个技能到 {project.name} · {self.cfg.agent(req.agent_id).name}"
        links = sum(s.action in ("archive_link", "project_link") for s in plan.steps)
        root = project_skill_dir(self.cfg, req.project_id, req.agent_id)
        plan.summary = (f"目标目录：{root}。共 {len(ids)} 个原件、{links} 个关联链接。"
                        "将归档原件并解除所有已列出的旧入口，目标只保留所选客户端入口。整批一起恢复。")
        if warnings:
            self._conflict(plan, "batch_notice", "warn", warnings[0] +
                           (" 另有提示，请核对受影响入口。" if len(warnings) > 1 else ""))
        plan.notes.append("如含公共技能，原生客户端将失去相应全局入口。任一步失败将回滚整批。")
        self._step(plan, "write_manifest", "保存整批恢复清单")
        return plan

    def _plan_public_exit(self, req: OperationRequest) -> OperationPlan:
        moving = req.op == "to_project"
        action = "迁移到项目" if moving else "删除公共原件"
        plan = self._new_plan(req.op, action, "")
        pkg = self._resolve_package(req)
        if pkg is None:
            self._conflict(plan, "missing_package", "block", "未找到公共原件。")
            return plan
        plan.title = f"{action} · {pkg.name}"
        local = moving and pkg.origin == "project"
        if not local and pkg.origin != Origin.PUBLIC.value:
            self._conflict(plan, "not_public", "block", f"只能选择公共库原件；当前来源是 {pkg.owner_label}。")
            return plan
        if pkg.protected:
            self._conflict(plan, "protected", "block", "保护项只读，不纳入可写管理。")
            return plan
        public_entry = (next((e for e in self.scan.entries_for_package(pkg.id)
                              if e.kind == "entity" and e.scope_kind == "project"), None)
                        if local else self._public_entry_for_pkg(pkg))
        if public_entry is None:
            self._conflict(plan, "missing_entry", "block", "公共库中找不到该原件的实体入口。")
            return plan
        links = sorted(
            (e for e in self.scan.entries.values() if e.kind == "link" and e.package_id == pkg.id),
            key=lambda e: (e.scope_id.casefold(), e.name.casefold()),
        )
        native_agents = [] if local else self._native_agents_for_pkg(pkg)
        for ref in links:
            if HealthCode.OUT_OF_BOUNDARY.value in ref.health:
                self._conflict(plan, "out_of_boundary", "block", f"存在越界链接入口，拒绝自动处理：{ref.path} → {ref.target}")
                return plan
        plan.summary = (
            f"删除公共原件 {pkg.name}：先解除并归档 {len(links)} 个链接入口，再将公共实体移入归档区；"
            f"{len(native_agents)} 个客户端将无法再从公共库读取该技能。"
        )
        if moving:
            try:
                root = project_skill_dir(self.cfg, req.project_id, req.agent_id)
            except ValueError as exc:
                self._conflict(plan, "project_scope", "block", str(exc))
                return plan
            project = self.cfg.project(req.project_id)
            agent = self.cfg.agent(req.agent_id)
            name = os.path.basename(pkg.canonical_path)
            dst = os.path.join(root, name)
            stage = os.path.join(root, ".skilldock-" + plan.txn_id)
            if (not agent or name.startswith(".") or name.casefold() == "plugins"
                    or not os.path.isfile(os.path.join(pkg.canonical_path, "SKILL.md"))):
                self._conflict(plan, "invalid_project_skill", "block", "请选择普通公共技能和有效的项目客户端。")
                return plan
            if local:
                if pkg.owner_id == req.project_id:
                    self._conflict(plan, "same_project", "block", "请选择其他目标项目。")
                    return plan
                links = self._project_links(plan, pkg, links)
                if plan.blocking():
                    return plan
            elif any(ref.scope_kind != "agent" for ref in links):
                self._conflict(plan, "foreign_link", "block", "存在非客户端关联入口，请先核对。")
                return plan
            temp = os.path.join(os.path.dirname(pkg.canonical_path), ".skilldock-" + plan.txn_id + "-" + name)
            if (paths.lexists(stage) or (local and paths.lexists(temp))
                    or any(paths.lexists(os.path.join(folder, name)) for _, folder in project.resolved_entry_dirs())):
                self._conflict(plan, "project_collision", "block", "项目已有同名技能、链接或暂存项，不会覆盖。")
                return plan
            plan.title = f"迁移 {name} 到 {project.name} · {agent.name}"
            plan.summary = (f"项目专属目录：{dst}。校验通过后归档公共原件和 {len(links)} 个客户端链接。"
                            "所有读取公共库的客户端将失去该全局入口。项目目录可能由多个客户端共同读取。")
            if local:
                plan.summary = (f"从 {pkg.owner_label} 迁移至 {dst}。原项目的原件及全部 {len(links)} 个关联链接将移除，"
                                "目标只建立所选入口。可通过归档恢复原布局。")
            plan.affected_entries.append(dict(scope=project.name, name=name, path=dst, action=f"建立项目原件 · {agent.name}"))
            plan.notes.append("仅处理已扫描的关联链接。请在项目中新开会话验证。恢复时会移除未改动的项目副本。")
            self._step(plan, "assert_absent", "检查项目目标为空", path=dst)
            self._step(plan, "stage_copy", "复制完整技能包到项目临时目录并校验", src=pkg.canonical_path, staging=stage)
            self._step(plan, "rename", "在项目中启用技能", src=stage, dst=dst, record="created_dir",
                       project_id=req.project_id, agent_id=req.agent_id)
            self._step(plan, "verify_hash", "再次核对项目副本与原件", a=pkg.canonical_path, b=dst)
        for ref in links:
            ap = self._archive_link(plan.txn_id, ref)
            if local:
                self._step(plan, "project_link", f"记录并解除入口：{ref.dir_label}/{ref.name}",
                           path=ref.path, target=ref.target, source_id=pkg.owner_id)
            else:
                self._step(plan, "archive_link", f"先解除链接入口：{ref.dir_label}/{ref.name} → 归档区", path=ref.path, archive_path=ap)
            plan.affected_entries.append(self._entry_dict(ref, "解除链接并归档"))
            if ref.scope_kind == "agent":
                plan.affected_agents.append(self._agent_dict(ref.owner_id, "移除链接（归档）", mode="link"))
            else:
                plan.affected_agents.append({"agent_id": f"project:{ref.owner_id}", "agent_name": ref.dir_label, "action": "移除项目内链接（归档）", "mode": "link"})
        pkg_archive = self._archive_pkg(plan.txn_id, "package", pkg.name)
        if local:
            self._step(plan, "project_entity", f"校验并归档项目原件：{pkg.canonical_path}",
                       path=pkg.canonical_path, archive_path=pkg_archive, source_id=pkg.owner_id)
        else:
            self._step(plan, "archive_entity", f"将公共实体移入归档区：{pkg.canonical_path} → {pkg_archive}", path=pkg.canonical_path, archive_path=pkg_archive)
        self._step(plan, "write_manifest", "保存恢复记录")
        plan.affected_entries.append(self._entry_dict(public_entry, "项目原件移入归档" if local else "公共原件移入归档"))
        for item in native_agents:
            plan.affected_agents.append(
                {"agent_id": item["agent_id"], "agent_name": item["agent_name"], "action": "原生发现：不再从公共库加载", "mode": "native"}
            )
        if native_agents:
            names = "、".join(a["agent_name"] for a in native_agents)
            self._conflict(
                plan,
                "native_visibility",
                "warn",
                f"原生发现客户端（{names}）在新会话中不再通过公共库发现该技能。",
            )
        independent = [self.scan.packages[q] for q in pkg.same_name_packages if q in self.scan.packages]
        for other in independent:
            self._conflict(plan, "same_name_independent", "info", f"同名独立副本不受影响：{other.owner_label} 的 {other.name}（{other.canonical_path}）。")
            plan.notes.append(f"同名独立副本保持不变：{other.owner_label} / {other.name}")
        plan.notes.append("任一步失败将回滚（恢复已归档链接与实体）；归档后可恢复。")
        if not links:
            plan.notes.append("当前没有逐技能链接指向该公共原件。")
        return plan

    # ------------------------------------------------------------------
    # 提升：Agent 独有实体 -> 公共库（复制完整原件、校验哈希、在原位置创建链接）
    # ------------------------------------------------------------------
    def _plan_promote(self, req: OperationRequest) -> OperationPlan:
        plan = self._new_plan("promote", "提升到公共库（复制原件 → 校验哈希 → 在原位置创建链接）", "")
        pkg = self._resolve_package(req)
        entry = self.scan.entries.get(req.entry_id or "") if req.entry_id else None
        if entry is not None and entry.kind != "entity":
            self._conflict(plan, "not_entity", "block", "提升的源必须是 Agent 自有实体原件（链接请直接绑定/解绑）。")
            return plan
        if pkg is None:
            self._conflict(plan, "missing_package", "block", "未找到要提升的实体原件。")
            return plan
        plan.title = f"提升 {pkg.name} 到公共库"
        if pkg.origin == Origin.PUBLIC.value:
            self._conflict(plan, "already_public", "block", "该技能已在公共库中。")
            return plan
        if pkg.origin == Origin.PROJECT.value:
            self._conflict(plan, "project_scope", "block", "项目技能保持在项目内，不提升到公共库（遵守项目边界）。")
            return plan
        if pkg.origin != Origin.AGENT.value:
            self._conflict(plan, "not_owned", "block", f"该原件来源为 {pkg.owner_label}，不能提升。")
            return plan
        if pkg.protected:
            self._conflict(plan, "protected", "block", "保护项只读，不纳入可写管理。")
            return plan
        if entry is None:
            ents = [e for e in self.scan.entries.values() if e.kind == "entity" and e.package_id == pkg.id and e.scope_kind == "agent"]
            entry = ents[0] if ents else None
        if entry is None or paths.canon(entry.path) != paths.canon(pkg.canonical_path):
            self._conflict(plan, "not_entity", "block", "找不到对应的 Agent 实体入口，无法在原位置创建链接。")
            return plan
        source_agent = self.cfg.agent(entry.owner_id)
        public_target = paths.norm_path(os.path.join(self.cfg.public_library.path, pkg.name))
        # 同名检查（大小写不敏感，覆盖 Windows 之外语义）
        existing_public = [e for e in self.scan.entries.values() if e.scope_kind == "public" and e.name.casefold() == pkg.name.casefold()]
        if existing_public:
            public_target = existing_public[0].path
        if paths.lexists(public_target) or existing_public:
            try:
                src_fp = hashing.fingerprint_package(pkg.canonical_path)
                dst_fp = hashing.fingerprint_package(public_target)
                if src_fp.digest == dst_fp.digest:
                    self._conflict(plan, "already_in_public", "block", f"公共库已存在同名且内容完全相同的原件：{public_target}；无需复制（可改为确认绑定）。")
                else:
                    self._conflict(plan, "name_conflict", "block", f"公共库已存在同名但内容不同的技能：{public_target}；拒绝覆盖。")
            except Exception as exc:  # noqa: BLE001
                self._conflict(plan, "name_conflict", "block", f"公共库已存在同名路径，且无法比较内容：{public_target}（{exc}）")
            return plan
        referring = sorted(
            (e for e in self.scan.entries.values() if e.kind == "link" and e.package_id == pkg.id and e.id != entry.id),
            key=lambda e: (e.scope_id.casefold(), e.name.casefold()),
        )
        for ref in referring:
            if HealthCode.OUT_OF_BOUNDARY.value in ref.health:
                self._conflict(plan, "out_of_boundary", "block", f"存在越界链接入口，拒绝自动处理：{ref.path} → {ref.target}")
                return plan
        staging = self._archive_pkg(plan.txn_id, "staging", pkg.name)
        original_archive = self._archive_pkg(plan.txn_id, "original", pkg.name)
        agent_name = source_agent.name if source_agent else entry.dir_label
        plan.summary = (
            f"将 {agent_name} 自有原件 {pkg.name} 提升到公共库：复制完整原件到暂存区并校验哈希，移入公共库后归档原实体，"
            f"并在原位置创建指向公共库的链接。"
        )
        self._step(plan, "assert_absent", f"确认公共库目标不存在：{public_target}", path=public_target)
        self._step(plan, "stage_copy", f"复制完整原件到暂存目录并校验哈希：{pkg.canonical_path} → {staging}", src=pkg.canonical_path, staging=staging)
        self._step(plan, "verify_hash", "校验暂存副本与原件逐文件 SHA256 一致", a=pkg.canonical_path, b=staging)
        self._step(plan, "rename", f"将暂存副本移入公共库：{staging} → {public_target}", src=staging, dst=public_target, record="created_dir")
        self._step(plan, "verify_hash", "校验公共库副本与原件哈希一致", a=pkg.canonical_path, b=public_target)
        self._step(plan, "archive_entity", f"将原 Agent 实体移入归档区作为备份：{pkg.canonical_path} → {original_archive}", path=pkg.canonical_path, archive_path=original_archive)
        self._step(plan, "create_junction", f"在原位置创建链接：{entry.path} → {public_target}", link=entry.path, target=public_target)
        self._step(plan, "verify_link", "检查链接是否有效，并确认可以读取 SKILL.md", link=entry.path, target=public_target)
        for ref in referring:
            self._step(plan, "repoint_link", f"把其他指向原件的链接改指公共库副本：{ref.path} → {public_target}", path=ref.path, old_target=pkg.canonical_path, new_target=public_target)
            plan.affected_entries.append(self._entry_dict(ref, "链接改指公共库"))
        self._step(plan, "write_manifest", "保存恢复记录")
        plan.affected_entries.append(
            {"entry_id": entry.id, "scope": entry.dir_label, "name": pkg.name, "kind": "entity→link", "action": "复制到公共库并创建链接", "path": entry.path, "target": public_target}
        )
        plan.affected_agents.append(self._agent_dict(entry.owner_id, "原件复制到公共库，原位置创建链接", mode="link"))
        plan.notes.append("复制完整原件（SKILL.md、scripts、references、assets 等全部普通文件），逐文件 SHA256 校验一致后才替换原位置。")
        plan.notes.append("归档保留原件备份，原位置改为指向公共库的链接。")
        plan.notes.append("哈希只在提升/冲突判断时计算，不用于日常全量扫描。")
        return plan

    # ------------------------------------------------------------------
    # Agent -> Agent：共享（不移动原件，仅创建链接）
    # ------------------------------------------------------------------
    def _plan_share(self, req: OperationRequest) -> OperationPlan:
        plan = self._new_plan("share", "共享给其他 Agent（不移动原件，仅创建链接）", "")
        ctx = self._prepare_agent_to_agent(plan, req, "share")
        if ctx is None:
            return plan
        entry, pkg, target_agent = ctx
        target_path = paths.norm_path(os.path.join(target_agent.skill_dir, pkg.name))
        source_agent = self.scan.agent(entry.owner_id)
        source_name = source_agent.name if source_agent else entry.dir_label
        plan.summary = f"共享（不移动原件）：在 {target_agent.name} 创建链接，指向 {source_name} 的原件 {pkg.name}；原件仍留在 {source_name}。"
        self._step(plan, "assert_absent", f"确认目标位置不存在：{target_path}", path=target_path)
        self._step(plan, "create_junction", f"创建链接：{target_path} → {pkg.canonical_path}（不移动原件）", link=target_path, target=pkg.canonical_path)
        self._step(plan, "verify_link", "校验链接可解析到源原件且 SKILL.md 可读", link=target_path, target=pkg.canonical_path)
        self._step(plan, "write_manifest", "保存恢复记录")
        plan.affected_entries.append(
            {"entry_id": "(新建)", "scope": target_agent.name, "name": pkg.name, "kind": "link", "action": "创建共享链接", "path": target_path, "target": pkg.canonical_path}
        )
        plan.affected_agents.append(self._agent_dict(target_agent.id, "创建共享链接（指向同一原件）", mode="link"))
        plan.notes.append("共享只创建链接，不移动原件。修改原件后，两个客户端都会读到更新。")
        plan.notes.append("删除/移动源原件时，会预先列出并处理指向它的已登记链接入口（见“删除独立原件”）。")
        return plan

    # ------------------------------------------------------------------
    # Agent -> Agent：迁移（移动原件并在原位置保留链接）
    # ------------------------------------------------------------------
    def _plan_migrate(self, req: OperationRequest) -> OperationPlan:
        plan = self._new_plan("migrate", "迁移到其他 Agent（移动原件，原位置保留链接）", "")
        ctx = self._prepare_agent_to_agent(plan, req, "migrate")
        if ctx is None:
            return plan
        entry, pkg, target_agent = ctx
        target_path = paths.norm_path(os.path.join(target_agent.skill_dir, pkg.name))
        source_agent = self.scan.agent(entry.owner_id)
        source_name = source_agent.name if source_agent else entry.dir_label
        plan.summary = f"迁移：把原件 {pkg.name} 从 {source_name} 整体移到 {target_agent.name}，并在 {source_name} 原位置创建链接，指向新位置。"
        self._step(plan, "assert_absent", f"确认目标位置不存在：{target_path}", path=target_path)
        self._step(plan, "rename", f"将原件目录从 {source_name} 迁移到 {target_agent.name}：{entry.path} → {target_path}", src=entry.path, dst=target_path, record="created_dir", move_back=True)
        self._step(plan, "assert_skill", f"确认新位置包含 SKILL.md：{target_path}", path=target_path)
        self._step(plan, "create_junction", f"在 {source_name} 的原位置创建链接：{entry.path} → {target_path}", link=entry.path, target=target_path)
        self._step(plan, "verify_link", "检查链接是否有效，并确认可以读取 SKILL.md", link=entry.path, target=target_path)
        self._step(plan, "write_manifest", "保存恢复记录")
        plan.affected_entries.append(
            {"entry_id": entry.id, "scope": source_name, "name": pkg.name, "kind": "entity→link", "action": "迁移原件并创建链接", "path": entry.path, "target": target_path}
        )
        plan.affected_entries.append(
            {"entry_id": "(新建位置)", "scope": target_agent.name, "name": pkg.name, "kind": "entity", "action": "接收迁移原件", "path": target_path, "target": ""}
        )
        plan.affected_agents.append(self._agent_dict(entry.owner_id, "原件迁出，原位置创建链接", mode="link"))
        plan.affected_agents.append(self._agent_dict(target_agent.id, "接收迁移原件（自有实体）", mode="own"))
        plan.notes.append("迁移会移动整个原件目录；原位置创建链接，原 Agent 仍可读取。")
        plan.notes.append("与“共享”的区别：共享不移动原件；迁移改变原件归属位置。")
        plan.notes.append("其他指向原位置的链接将通过新链接访问原件。")
        return plan

    def _prepare_agent_to_agent(self, plan: OperationPlan, req: OperationRequest, mode: str):
        label = "共享" if mode == "share" else "迁移"
        entry = self.scan.entries.get(req.entry_id or "")
        if entry is None:
            self._conflict(plan, "missing_entry", "block", "未找到源入口。")
            return None
        if entry.kind != "entity":
            self._conflict(plan, "not_entity", "block", f"{label}的源必须是 Agent 自有实体原件；链接入口请直接绑定/解绑，公共原件请先确认归属。")
            return None
        pkg = self.scan.packages.get(entry.package_id or "")
        if pkg is None:
            self._conflict(plan, "missing_package", "block", "未找到源原件。")
            return None
        plan.title = f"{label} {pkg.name}：" + ("不移动原件，仅创建链接" if mode == "share" else "移动原件并在原位置保留链接")
        if entry.scope_kind != "agent" or pkg.origin != Origin.AGENT.value:
            if pkg.origin == Origin.PROJECT.value:
                self._conflict(plan, "project_scope", "block", "项目技能属于项目，不跨 Agent 共享/迁移（遵守项目边界）。")
            elif pkg.origin == Origin.PUBLIC.value:
                self._conflict(plan, "public_source", "block", "公共原件不需要 Agent 间迁移；请直接绑定到支持逐技能链接的 Agent。")
            else:
                self._conflict(plan, "not_owned", "block", f"源原件来源为 {pkg.owner_label}，只支持 Agent 自有实体。")
            return None
        if pkg.protected:
            self._conflict(plan, "protected", "block", "保护项只读，不纳入可写管理。")
            return None
        target_agent = self.cfg.agent(req.agent_id or "")
        if target_agent is None:
            self._conflict(plan, "unknown_agent", "block", f"未知目标 Agent：{req.agent_id or '（未指定）'}")
            return None
        if target_agent.id == entry.owner_id:
            self._conflict(plan, "same_agent", "block", "源与目标是同一个 Agent，无需操作。")
            return None
        if target_agent.native_public:
            self._conflict(
                plan,
                "native_discovery",
                "block",
                f"{target_agent.name} 直接读取公共库。如需共享，请先将原件提升到公共库。",
            )
            return None
        if not target_agent.link_support or not target_agent.own_dir:
            self._conflict(plan, "link_unsupported", "block", f"{target_agent.name} 不支持接收链接或自有目录。")
            return None
        if not paths.is_dir(target_agent.skill_dir):
            self._conflict(plan, "agent_dir_absent", "block", f"{target_agent.name} 技能目录不存在；不为未创建/已卸载客户端创建目录。")
            return None
        target_path = paths.norm_path(os.path.join(target_agent.skill_dir, pkg.name))
        if paths.lexists(target_path):
            lk = paths.link_kind(target_path)
            if lk is not None:
                existing_target = paths.read_link_target(target_path) or ""
                if paths.canon(existing_target) == paths.canon(pkg.canonical_path):
                    self._conflict(plan, "already_shared", "info", f"{target_agent.name} 已存在指向该原件的链接，无需操作。")
                else:
                    self._conflict(plan, "target_conflict", "block", f"目标位置已存在链接，指向 {existing_target}，与源原件不一致。")
            else:
                self._conflict(plan, "name_conflict", "block", f"{target_agent.name} 已存在同名入口：{target_path}；拒绝覆盖。")
            return None
        return entry, pkg, target_agent
