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
            created_fp = _fingerprint(dst)
            if created_fp.skipped_links:
                raise PreconditionError("目录含嵌套链接，无法安全记录恢复指纹")
            txn.created.append(
                {
                    "path": paths.norm_path(dst),
                    "kind": "dir",
                    "digest": created_fp.digest,
                    "move_back_to": paths.norm_path(src) if p.get("move_back") else "",
                }
            )
            if plan.op == "to_project":
                root = os.path.dirname(dst)
                txn.created[-1].update(project_id=p["project_id"], agent_id=p["agent_id"],
                    parents=[d for d in txn.created_dirs if d in (root, os.path.dirname(root))])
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
    elif a == "project_link":
        txn.detach_project_link(**p)
    elif a == "project_entity":
        if plan.op == "delete_owned":
            txn.guard.check(p["path"])
            fp = _fingerprint(p["path"])
            if fp.skipped_links:
                raise PreconditionError("项目技能含嵌套链接，拒绝删除")
            txn.archive_project(**p, digest=fp.digest)
        else:
            txn.archive_project(**p, digest=txn.created[-1]["digest"])
    elif a == "archive_link":
        txn.archive_link(p["path"], p["archive_path"])
    elif a == "archive_entity":
        txn.archive_entity(p["path"], p["archive_path"])
        if plan.op == "to_project":
            fp = _fingerprint(p["archive_path"])
            if fp.skipped_links or fp.digest != txn.created[-1]["digest"]:
                raise PreconditionError("原件在迁移中发生变化，已停止")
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


DELETIONS = {"unbind", "delete_owned", "delete_public"}


def execute_plan(
    plan: OperationPlan,
    guard: WriteGuard | None,
    *,
    permanent: bool = False,
    archive_dir: str | None = None,
    fault_injector: Callable[[int, str], bool] | None = None,
) -> ExecutionResult:
    """执行具备对应环境凭证的计划。"""
    if guard is None or plan.environment != guard.environment:
        raise RealWriteForbidden("没有匹配当前环境的写入凭证。")
    if not plan.executable or plan.blocking():
        reasons = "；".join(c.message for c in plan.blocking()) or "计划不可执行"
        raise PlanNotExecutable(f"无法继续：{reasons}")
    archive = archive_dir or plan.archive_dir
    if not archive:
        raise PlanNotExecutable("缺少归档目录配置")
    if guard.environment == "real":
        guard = guard.for_plan(plan)
    guard.check(archive, follow_final=False)
    if permanent:
        if plan.op not in DELETIONS or not plan.txn_id or os.path.basename(plan.txn_id) != plan.txn_id:
            raise PlanNotExecutable("仅删除和解除入口可选择彻底删除")
        if paths.lexists(os.path.join(archive, plan.txn_id)):
            raise PlanNotExecutable("暂存位置已被占用，请重新确认操作")
    txn = Transaction(guard, archive, plan.txn_id, fault_injector)
    try:
        for step in plan.steps:
            if fault_injector is not None and fault_injector(step.index, step.action):
                raise InjectedFault(f"故障注入：步骤 {step.index} ({step.action}) {step.description}")
            _do_step(txn, plan, step)
        txn.commit()

    except Exception as exc:  # noqa: BLE001 - 任意失败都要回滚并报告
        rb_log, rb_errors = txn.rollback()
        status = "rolled_back" if not rb_errors else "failed"
        errors = [f"{type(exc).__name__}: {exc}"] + rb_errors
        return ExecutionResult(txn_id=plan.txn_id, status=status, log=list(txn.log) + rb_log, errors=errors, manifest_path=None)

    if plan.op == "delete_owned":
        leftovers = [temp for temp, _, _ in txn.project_trash if paths.lexists(temp)]
        if leftovers:
            return ExecutionResult(plan.txn_id, "cleanup_failed", list(txn.log),
                                   [f"已保留归档，项目暂存目录未清除，请检查 {leftovers[0]}"],
                                   manifest_path=txn.manifest_path)
    if permanent:
        try:
            txn.discard_committed()
        except Exception as exc:
            return ExecutionResult(plan.txn_id, "cleanup_failed", list(txn.log),
                                   [f"操作已提交，暂存内容未完全清除。请检查 {txn.txn_dir}\n{exc}"])
    return ExecutionResult(plan.txn_id, "committed", list(txn.log),
                           manifest_path=None if permanent else txn.manifest_path)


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
        raise RealWriteForbidden("当前为只读模式，无法恢复或写入。")
    if not txn_id or txn_id in {".", ".."} or os.path.basename(txn_id) != txn_id or ":" in txn_id:
        raise PreconditionError("无效归档编号")
    txn_dir = guard.check(os.path.join(archive_dir, txn_id))
    manifest_path = os.path.join(txn_dir, "manifest.json")
    if paths.is_reparse_point(manifest_path) or not os.path.isfile(manifest_path):
        raise PreconditionError(f"找不到归档清单：{manifest_path}")
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest: dict[str, Any] = json.load(fh)
    if guard.environment == "real":
        guard = guard.for_restore(manifest, txn_id)
        guard.validate_restore(manifest, txn_id)
    if manifest.get("status") != "committed":
        raise PreconditionError("此记录无法再次恢复。")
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
                if not target or not paths.same_path(paths.read_link_target(path) or "", target):
                    raise PreconditionError(f"链接目标已变化，拒绝恢复：{path}")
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
                def _discard(path=path, created=item):
                    if not paths.is_dir(path):
                        raise PreconditionError(f"待移除的目录不存在：{path}")
                    if manifest.get("op") == "to_project":
                        txn.retire_project_copy(path, created["digest"], created.get("parents", []))
                    else:
                        txn.move_to_trash(path)
                ops.append((f"移除新建目录 {path}", _discard))
    for item in reversed(manifest.get("archived", [])):
        archive_path = item.get("archive_path", "")
        original = item.get("original_path", "")
        def _restore(archive_path=archive_path, original=original, record=item):
            if record["kind"] == "project_link":
                txn.create_junction(original, record["target"])
                return
            if not paths.lexists(archive_path):
                raise PreconditionError(f"归档内容不存在：{archive_path}")
            if paths.lexists(original):
                raise PreconditionError(f"原位置已被占用，无法恢复：{original}")
            txn.ensure_dir(os.path.dirname(original))
            if record.get("source_id"):
                txn.copy_tree(archive_path, original)
                if hashing.hash_package(original) != record["digest"]:
                    raise PreconditionError("恢复副本校验失败")
            else:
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
        for item in manifest.get("created", []):
            if item["kind"] == "dir":
                path = guard.check(item["path"])
                fp = _fingerprint(path)
                if fp.skipped_links or fp.digest != item.get("digest"):
                    raise PreconditionError(f"目录已变化或缺少历史指纹，拒绝恢复：{path}")
        for idx, (label, fn) in enumerate(ops):
            if fault_injector is not None and fault_injector(idx, "restore"):
                raise InjectedFault(f"恢复故障注入：{label}")
            fn()
            txn.log.append(f"恢复步骤：{label}")
        manifest["status"] = "restored"
        manifest["restored_at"] = now_iso()
        guard.check(manifest_path, follow_final=False)
        import tempfile
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=txn_dir, delete=False) as fh:
            pending = fh.name
            try:
                json.dump(manifest, fh, ensure_ascii=False, indent=2)
                fh.close()
                os.replace(pending, manifest_path)
            finally:
                fh.close()
                if os.path.exists(pending):
                    os.unlink(pending)
        txn.commit()
        return ExecutionResult(txn_id=txn_id, status="committed", log=list(txn.log), errors=[], manifest_path=manifest_path)
    except Exception as exc:  # noqa: BLE001
        rb_log, rb_errors = txn.rollback()
        status = "rolled_back" if not rb_errors else "failed"
        errors = [f"{type(exc).__name__}: {exc}"] + rb_errors
        return ExecutionResult(txn_id=txn_id, status=status, log=list(txn.log) + rb_log, errors=errors, manifest_path=None)
