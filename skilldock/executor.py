"""计划执行器：在模拟沙箱内执行 OperationPlan，支持事务回滚与归档恢复。"""
from __future__ import annotations

import json
import os
from typing import Any, Callable

from . import hashing, paths
from .domain.models import ArchiveRecord, ExecutionResult, OperationPlan, now_iso
from .filesystem import (
    GuardError,
    InjectedFault,
    PreconditionError,
    RealWriteForbidden,
    Transaction,
    WriteGuard,
)


class PlanNotExecutable(RuntimeError):
    """计划包含阻塞冲突或不可执行。"""


def _fingerprint(path: str) -> hashing.PackageFingerprint:
    return hashing.fingerprint_package(path)


def _do_step(txn: Transaction, plan: OperationPlan, step) -> None:
    a = step.action
    p = step.params
    if a == "assert_absent":
        if paths.lexists(p["path"]):
            raise PreconditionError(f"目标已存在，拒绝覆盖：{p['path']}")
    elif a == "assert_link":
        if paths.link_kind(p["path"]) is None:
            raise PreconditionError(f"入口不是链接：{p['path']}")
    elif a == "assert_skill":
        if not os.path.isfile(os.path.join(p["path"], "SKILL.md")):
            raise PreconditionError(f"目录缺少 SKILL.md：{p['path']}")
    elif a == "stage_copy":
        src, staging = p["src"], p["staging"]
        txn.copy_tree(src, staging)
        src_fp = _fingerprint(src)
        dst_fp = _fingerprint(staging)
        if src_fp.digest != dst_fp.digest:
            raise hashing.VerificationError(f"暂存副本哈希与原件不一致：{src} -> {staging}")
        txn.log.append(f"哈希校验通过：{src_fp.file_count} 个文件 / {src_fp.digest[:16]}…")
    elif a == "verify_hash":
        fa = _fingerprint(p["a"])
        fb = _fingerprint(p["b"])
        if fa.digest != fb.digest or fa.file_count != fb.file_count:
            raise hashing.VerificationError(f"哈希不一致：{p['a']} ({fa.digest[:12]}) != {p['b']} ({fb.digest[:12]})")
        txn.log.append(f"哈希校验通过：{p['a']} == {p['b']}（{fa.file_count} 个文件）")
    elif a == "rename":
        src, dst = p["src"], p["dst"]
        txn.rename(src, dst)
        if p.get("record") == "created_dir":
            txn.created.append(
                {
                    "path": paths.norm_path(dst),
                    "kind": "dir",
                    "move_back_to": paths.norm_path(src) if p.get("move_back") else "",
                }
            )
    elif a == "create_junction":
        txn.create_junction(p["link"], p["target"])
    elif a == "verify_link":
        link, target = p["link"], p["target"]
        if paths.link_kind(link) is None:
            raise hashing.VerificationError(f"链接不存在或不是链接：{link}")
        if paths.canon(paths.resolve_real(link)) != paths.canon(paths.resolve_real(target)):
            raise hashing.VerificationError(f"链接解析目标不符：{link} -> {paths.resolve_real(link)}，期望 {target}")
        if not os.path.isfile(os.path.join(link, "SKILL.md")):
            raise hashing.VerificationError(f"通过链接无法读取 SKILL.md：{link}")
        txn.log.append(f"链接校验通过：{link} -> {target}")
    elif a == "archive_link":
        txn.archive_link(p["path"], p["archive_path"])
    elif a == "archive_entity":
        txn.archive_entity(p["path"], p["archive_path"])
    elif a == "repoint_link":
        txn.repoint_link(p["path"], p["old_target"], p["new_target"])
    elif a == "write_manifest":
        txn.write_manifest(
            {
                "steps": [{"index": s.index, "action": s.action, "description": s.description} for s in plan.steps],
                "summary": plan.summary,
                "title": plan.title,
                "op": plan.op,
                "plan_id": plan.plan_id,
            }
        )
    else:
        raise PreconditionError(f"未知步骤动作：{a}")


def execute_plan(
    plan: OperationPlan,
    guard: WriteGuard | None,
    *,
    archive_dir: str | None = None,
    fault_injector: Callable[[int, str], bool] | None = None,
) -> ExecutionResult:
    """执行计划。真实环境（environment != sandbox）或 guard 为空时强制拒绝。"""
    if plan.environment != "sandbox":
        raise RealWriteForbidden("真实环境只读：已强制禁用写入，仅允许预演计划。")
    if guard is None:
        raise RealWriteForbidden("缺少模拟沙箱写保护凭证：拒绝执行。")
    if not plan.executable or plan.blocking():
        reasons = "；".join(c.message for c in plan.blocking()) or "计划不可执行"
        raise PlanNotExecutable(f"计划被阻塞：{reasons}")
    archive = archive_dir or plan.archive_dir
    if not archive:
        raise PlanNotExecutable("缺少归档目录配置")
    guard.check(archive, follow_final=False)
    txn = Transaction(guard, archive, plan.txn_id, fault_injector)
    try:
        for step in plan.steps:
            if fault_injector is not None and fault_injector(step.index, step.action):
                raise InjectedFault(f"故障注入：步骤 {step.index} ({step.action}) {step.description}")
            _do_step(txn, plan, step)
        txn.commit()
        return ExecutionResult(txn_id=plan.txn_id, status="committed", log=list(txn.log), errors=[], manifest_path=txn.manifest_path)
    except Exception as exc:  # noqa: BLE001 - 任意失败都要回滚并报告
        rb_log, rb_errors = txn.rollback()
        status = "rolled_back" if not rb_errors else "failed"
        errors = [f"{type(exc).__name__}: {exc}"] + rb_errors
        return ExecutionResult(txn_id=plan.txn_id, status=status, log=list(txn.log) + rb_log, errors=errors, manifest_path=None)


# ---------------------------------------------------------------------------
# 归档清单与恢复
# ---------------------------------------------------------------------------

def list_archive(archive_dir: str) -> list[ArchiveRecord]:
    records: list[ArchiveRecord] = []
    if not archive_dir or not os.path.isdir(archive_dir):
        return records
    for name in sorted(os.listdir(archive_dir)):
        mpath = os.path.join(archive_dir, name, "manifest.json")
        if not os.path.isfile(mpath):
            continue
        try:
            with open(mpath, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        records.append(
            ArchiveRecord(
                txn_id=str(data.get("txn_id", name)),
                op=str(data.get("op", "")),
                title=str(data.get("title", "")),
                created_at=str(data.get("created_at", "")),
                status=str(data.get("status", "")),
                restored_at=str(data.get("restored_at", "")),
                archived_count=len(data.get("archived", [])),
                created_count=len(data.get("created", [])),
                manifest_path=mpath,
            )
        )
    records.sort(key=lambda r: r.created_at, reverse=True)
    return records


def restore_transaction(
    archive_dir: str,
    txn_id: str,
    guard: WriteGuard | None,
    *,
    fault_injector: Callable[[int, str], bool] | None = None,
) -> ExecutionResult:
    """按归档清单逆序恢复一次已提交事务（仅模拟沙箱）。"""
    if guard is None:
        raise RealWriteForbidden("真实环境只读：拒绝恢复/写入操作。")
    txn_dir = guard.check(os.path.join(archive_dir, txn_id), follow_final=False)
    manifest_path = os.path.join(txn_dir, "manifest.json")
    if not os.path.isfile(manifest_path):
        raise PreconditionError(f"找不到归档清单：{manifest_path}")
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest: dict[str, Any] = json.load(fh)
    if manifest.get("status") != "committed":
        raise PreconditionError(f"事务状态为 {manifest.get('status')}，不能重复恢复")
    txn = Transaction(guard, archive_dir, txn_id, fault_injector)
    ops: list[tuple[str, Callable[[], None]]] = []
    for item in reversed(manifest.get("created", [])):
        path = item.get("path", "")
        kind = item.get("kind", "")
        if kind == "junction":
            def _remove(path=path, target=item.get("target", "")):
                if not paths.lexists(path):
                    raise PreconditionError(f"待移除的链接不存在：{path}")
                if paths.link_kind(path) is None:
                    raise PreconditionError(f"待移除项不是链接：{path}")
                txn.remove_link(path)
            ops.append((f"移除新建链接 {path}", _remove))
        elif kind == "dir":
            back = item.get("move_back_to") or ""
            if back:
                def _move_back(path=path, back=back):
                    if not paths.is_dir(path):
                        raise PreconditionError(f"待移回的目录不存在：{path}")
                    if paths.lexists(back):
                        raise PreconditionError(f"原位置已被占用，无法移回：{back}")
                    txn.ensure_dir(os.path.dirname(back))
                    txn.rename(path, back)
                ops.append((f"移回目录 {path} -> {back}", _move_back))
            else:
                def _discard(path=path):
                    if not paths.is_dir(path):
                        raise PreconditionError(f"待移除的目录不存在：{path}")
                    txn.move_to_trash(path)
                ops.append((f"移除新建目录 {path}", _discard))
    for item in reversed(manifest.get("archived", [])):
        archive_path = item.get("archive_path", "")
        original = item.get("original_path", "")
        def _restore(archive_path=archive_path, original=original):
            if not paths.lexists(archive_path):
                raise PreconditionError(f"归档内容不存在：{archive_path}")
            if paths.lexists(original):
                raise PreconditionError(f"原位置已被占用，无法恢复：{original}")
            txn.ensure_dir(os.path.dirname(original))
            txn.rename(archive_path, original)
        ops.append((f"恢复归档项 {original}", _restore))
    for item in reversed(manifest.get("repointed", [])):
        path = item.get("path", "")
        old_target = item.get("old_target", "")
        new_target = item.get("new_target", "")
        def _repoint(path=path, old_target=old_target, new_target=new_target):
            if paths.link_kind(path) is None:
                raise PreconditionError(f"待恢复的链接不存在：{path}")
            if not paths.is_dir(old_target):
                raise PreconditionError(f"原链接目标不存在：{old_target}")
            txn.repoint_link(path, new_target, old_target)
        ops.append((f"恢复链接指向 {path} -> {old_target}", _repoint))
    try:
        for idx, (label, fn) in enumerate(ops):
            if fault_injector is not None and fault_injector(idx, "restore"):
                raise InjectedFault(f"恢复故障注入：{label}")
            fn()
            txn.log.append(f"恢复步骤：{label}")
        manifest["status"] = "restored"
        manifest["restored_at"] = now_iso()
        guard.check(manifest_path, follow_final=False)
        with open(manifest_path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=2)
        txn.commit()
        return ExecutionResult(txn_id=txn_id, status="committed", log=list(txn.log), errors=[], manifest_path=manifest_path)
    except Exception as exc:  # noqa: BLE001
        rb_log, rb_errors = txn.rollback()
        status = "rolled_back" if not rb_errors else "failed"
        errors = [f"{type(exc).__name__}: {exc}"] + rb_errors
        return ExecutionResult(txn_id=txn_id, status=status, log=list(txn.log) + rb_log, errors=errors, manifest_path=None)
