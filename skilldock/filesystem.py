"""写保护、事务与 Windows 文件系统原语。

核心安全不变量：
1. 任何写入（创建/移动/删除/复制/建 Junction）都必须经过 WriteGuard；
2. WriteGuard 限制模拟根，ManagementGuard 限制本机单个技能与归档。
3. 未启用管理模式的真实扫描没有写凭证。
4. 所有变更以事务执行并记录 undo，失败时逆序回滚。
"""
from __future__ import annotations

import os
import shutil
import uuid
from typing import Callable, Iterable

from . import hashing, paths
from .domain.models import now_iso


class GuardError(PermissionError):
    """写保护拒绝。"""


class RealWriteForbidden(GuardError):
    """真实环境禁止写入。"""


class PreconditionError(RuntimeError):
    """执行前置条件不满足（被外部修改、目标已存在等）。"""


class InjectedFault(RuntimeError):
    """测试用故障注入。"""


class WriteGuard:
    environment = "sandbox"
    """只允许在模拟根内写入；拒绝模拟根之外的任何路径与受保护目录。"""

    def __init__(self, sim_root: str, deny_roots: Iterable[str] = ()):
        self.sim_root = paths.norm_path(sim_root)
        if not os.path.isdir(self.sim_root):
            raise GuardError(f"模拟根目录不存在：{self.sim_root}")
        if os.path.dirname(self.sim_root) == self.sim_root:
            raise GuardError("拒绝把磁盘根目录作为模拟根")
        self.deny_roots = [paths.norm_path(r) for r in deny_roots if r]
        for d in self.deny_roots:
            if paths.is_within(self.sim_root, d):
                raise GuardError(f"模拟根不能位于真实/受保护目录内：{self.sim_root} ⊂ {d}")

    def _check_deny(self, path: str) -> None:
        for d in self.deny_roots:
            if paths.is_within(path, d):
                raise GuardError(f"拒绝写入受保护目录：{path}")

    def check(self, path: str, *, follow_final: bool = True) -> str:
        """校验 path 可写；返回规范化路径。路径本身是链接时只校验入口所在目录。"""
        p = paths.norm_path(path)
        if not paths.is_within(p, self.sim_root):
            raise GuardError(f"路径越界（不在模拟根内）：{p}")
        self._check_deny(p)
        parent = os.path.dirname(p)
        parent_real = paths.resolve_real(parent)
        if not paths.is_within(parent_real, self.sim_root):
            raise GuardError(f"父目录解析后越出模拟根：{p}")
        self._check_deny(parent_real)
        if follow_final and paths.lexists(p) and paths.link_kind(p) is None:
            real = paths.resolve_real(p)
            if not paths.is_within(real, self.sim_root):
                raise GuardError(f"路径解析后越出模拟根：{p} -> {real}")
            self._check_deny(real)
        return p

    def check_link_target(self, link_path: str, target: str) -> None:
        """创建链接前校验：链接入口与目标都必须在模拟根内，且目标不能是越界链接。"""
        self.check(link_path, follow_final=False)
        t = paths.norm_path(target)
        if not paths.is_within(t, self.sim_root):
            raise GuardError(f"链接目标越界（不在模拟根内）：{t}")
        self._check_deny(t)
        real = paths.resolve_real(t)
        if not paths.is_within(real, self.sim_root):
            raise GuardError(f"链接目标解析后越出模拟根：{t} -> {real}")
        if not os.path.isdir(real):
            raise GuardError(f"链接目标不是已存在的目录：{t}")


class Transaction:
    """带 undo 栈的事务。只通过 WriteGuard 操作文件系统。"""

    def __init__(self, guard: WriteGuard, archive_dir: str, txn_id: str, fault_injector: Callable[[int, str], bool] | None = None):
        self.guard = guard
        self.archive_dir = guard.check(archive_dir, follow_final=False)
        self.txn_id = txn_id
        self.txn_dir = guard.check(os.path.join(self.archive_dir, txn_id), follow_final=False)
        self.undo_stack: list[tuple[str, Callable[[], None]]] = []
        self.created_dirs: list[str] = []
        self.created: list[dict] = []
        self.archived: list[dict] = []
        self.repointed: list[dict] = []
        self.trash_dir: str | None = None
        self.project_trash = []

        self.log: list[str] = []
        self.fault_injector = fault_injector
        self.manifest_path = os.path.join(self.txn_dir, "manifest.json")

    # ---- 内部辅助 ----
    def _push_undo(self, label: str, fn: Callable[[], None]) -> None:
        self.undo_stack.append((label, fn))

    def ensure_dir(self, path: str) -> str:
        if self.guard.environment == "real" and not paths.is_within(path, self.archive_dir):
            if self.guard.project_scope or self.guard.source_scope:
                for source in self.guard.source_paths:
                    if paths.same_path(path, os.path.dirname(source)):
                        self.guard.leaf(source)
                        if not os.path.isdir(path):
                            raise GuardError("原项目入口已移除")
                        return paths.norm_path(path)
            if self.guard.project_scope and paths.same_path(path, self.guard.project_scope[2]):
                root = self.guard.check_project_root()
                for directory in (os.path.dirname(root), root):
                    self.guard.check_project_root()
                    if not paths.lexists(directory):
                        os.mkdir(directory)
                        self.created_dirs.append(directory)
                self.guard.check_project_root()
                return root
            if paths.canon(path) not in self.guard.roots or not os.path.isdir(path):
                raise GuardError("不创建或修改客户端根目录")
            return paths.norm_path(path)
        p = self.guard.check(path, follow_final=False)
        if os.path.isdir(p):
            return p
        missing: list[str] = []
        cur = p
        while cur and not os.path.exists(cur):
            missing.append(cur)
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
        for d in reversed(missing):
            self.guard.check(d, follow_final=False)
            os.mkdir(d)
            self.created_dirs.append(d)
        return p

    def _ensure_parent(self, path: str) -> None:
        parent = os.path.dirname(path)
        if parent:
            self.ensure_dir(parent)

    # ---- 原语 ----
    def copy_tree(self, src: str, dst: str) -> None:
        src_p = self.guard.check(src)
        dst_p = self.guard.check(dst, follow_final=False)
        if paths.lexists(dst_p):
            raise PreconditionError(f"复制目标已存在：{dst_p}")
        self._ensure_parent(dst_p)
        hashing.copy_tree_plain(src_p, dst_p)
        self._push_undo(f"删除复制的目录 {dst_p}", lambda: hashing.remove_tree(dst_p) if paths.lexists(dst_p) else None)
        self.log.append(f"复制目录：{src_p} -> {dst_p}")

    def rename(self, src: str, dst: str) -> None:
        src_p = self.guard.check(src, follow_final=False)
        dst_p = self.guard.check(dst, follow_final=False)
        if paths.link_kind(src_p) is None:
            self.guard.check(src_p)  # 普通目录需确认真实路径也在模拟根内
        if paths.lexists(dst_p):
            raise PreconditionError(f"移动目标已存在：{dst_p}")
        self._ensure_parent(dst_p)
        os.rename(src_p, dst_p)
        self._push_undo(f"移回 {src_p}", lambda: os.rename(dst_p, src_p))
        self.log.append(f"移动：{src_p} -> {dst_p}")

    def create_junction(self, link: str, target: str) -> None:
        self.guard.check_link_target(link, target)
        link_p = paths.norm_path(link)
        target_p = paths.norm_path(target)
        if paths.lexists(link_p):
            raise PreconditionError(f"链接入口已存在：{link_p}")
        self._ensure_parent(link_p)
        paths.create_junction(link_p, target_p)
        self._push_undo(f"移除新建 Junction {link_p}", lambda: paths.remove_link(link_p) if paths.lexists(link_p) else None)
        self.created.append({"path": link_p, "kind": "junction", "target": target_p})
        self.log.append(f"创建 Junction：{link_p} -> {target_p}")

    def remove_link(self, path: str) -> None:
        p = self.guard.check(path, follow_final=False)
        if paths.link_kind(p) is None:
            raise PreconditionError(f"不是链接入口：{p}")
        self.move_to_trash(p)
        self.log.append(f"移除链接：{p}")

    def retire_project_copy(self, path, digest, parents):
        # Keep the undo rename on the project's volume even for a C: archive and E: project.
        root = os.path.dirname(path)
        temp = os.path.join(root, ".skilldock-" + self.txn_id + "-" + os.path.basename(path))
        self.rename(path, temp)
        fp = hashing.fingerprint_package(temp)
        if fp.skipped_links or fp.digest != digest:
            raise PreconditionError("项目副本已更改，拒绝恢复")
        self.project_trash.append((temp, digest, [p for p in (root, os.path.dirname(root)) if p in parents]))

    def detach_project_link(self, path, target, source_id):
        link = self.guard.check(path, follow_final=False)
        self.guard.check_link_target(link, target)
        if paths.link_kind(link) != "junction" or not paths.same_path(paths.read_link_target(link) or "", target):
            raise PreconditionError("项目入口已变化")
        paths.remove_link(link)
        self._push_undo(f"恢复项目入口 {link}", lambda: paths.create_junction(link, target))
        self.archived.append(dict(kind="project_link", original_path=link, target=target, source_id=source_id))

    def archive_project(self, path, archive_path, source_id, digest):
        self.copy_tree(path, archive_path)
        if hashing.hash_package(archive_path) != digest:
            raise PreconditionError("归档副本与预期内容不一致")
        self.retire_project_copy(path, digest, [])
        self.archived.append(dict(kind="entity", original_path=path, archive_path=archive_path,
                                  source_id=source_id, digest=digest))

    def move_to_trash(self, path: str) -> str:
        """把待删除目录移入事务内 trash（提交时再真正删除，回滚可还原）。"""
        p = self.guard.check(path)
        if self.trash_dir is None:
            self.trash_dir = self.ensure_dir(os.path.join(self.txn_dir, "trash"))
        dest = self.guard.check(os.path.join(self.trash_dir, f"{uuid.uuid4().hex[:8]}-{os.path.basename(p)}"), follow_final=False)
        os.rename(p, dest)
        self._push_undo(f"从 trash 还原 {p}", lambda: os.rename(dest, p))
        self.log.append(f"移入事务回收：{p} -> {dest}")
        return dest

    def archive_link(self, path: str, archive_path: str) -> None:
        src_p = self.guard.check(path, follow_final=False)
        kind = paths.link_kind(src_p)
        if kind is None:
            raise PreconditionError(f"不是链接入口：{src_p}")
        target = paths.read_link_target(src_p) or ""
        dst_p = self.guard.check(archive_path, follow_final=False)
        if paths.lexists(dst_p):
            raise PreconditionError(f"归档目标已存在：{dst_p}")
        self._ensure_parent(dst_p)
        os.rename(src_p, dst_p)
        self._push_undo(f"从归档还原链接 {src_p}", lambda: os.rename(dst_p, src_p))
        self.archived.append(
            {"archive_path": dst_p, "original_path": src_p, "kind": "link", "link_type": kind, "target": target}
        )
        self.log.append(f"归档链接：{src_p} -> {dst_p}")

    def archive_entity(self, path: str, archive_path: str) -> None:
        src_p = self.guard.check(path)
        if paths.link_kind(src_p) is not None or not os.path.isdir(src_p):
            raise PreconditionError(f"不是实体目录：{src_p}")
        dst_p = self.guard.check(archive_path, follow_final=False)
        if paths.lexists(dst_p):
            raise PreconditionError(f"归档目标已存在：{dst_p}")
        self._ensure_parent(dst_p)
        os.rename(src_p, dst_p)
        self._push_undo(f"从归档还原原件 {src_p}", lambda: os.rename(dst_p, src_p))
        self.archived.append({"archive_path": dst_p, "original_path": src_p, "kind": "entity", "link_type": "", "target": ""})
        if self.guard.environment == "real":
            self.archived[-1]["digest"] = hashing.hash_package(dst_p)
        self.log.append(f"归档原件：{src_p} -> {dst_p}")

    def repoint_link(self, path: str, old_target: str, new_target: str) -> None:
        p = self.guard.check(path, follow_final=False)
        if paths.link_kind(p) is None:
            raise PreconditionError(f"不是链接入口：{p}")
        self.guard.check_link_target(p, new_target)
        if not paths.same_path(paths.read_link_target(p) or "", old_target):
            raise PreconditionError(f"链接指向已变化：{p}")
        # Preserve the actual link, even when its old target has already moved.
        self.move_to_trash(p)
        paths.create_junction(p, new_target)
        self._push_undo(f"移除替换链接 {p}", lambda: paths.remove_link(p))
        self.repointed.append({"path": p, "old_target": paths.norm_path(old_target), "new_target": paths.norm_path(new_target)})
        self.log.append(f"重定向链接：{p} -> {new_target}")

    def write_manifest(self, plan_meta: dict) -> str:
        manifest = {
            "txn_id": self.txn_id,
            "environment": self.guard.environment,
            "created_at": now_iso(),
            "status": "committed",
            "restored_at": "",
            "created": self.created,
            "archived": self.archived,
            "repointed": self.repointed,
            "steps": plan_meta.get("steps", []),
            "summary": plan_meta.get("summary", ""),
            "title": plan_meta.get("title", ""),
            "op": plan_meta.get("op", ""),
            "plan_id": plan_meta.get("plan_id", ""),
        }
        self.guard.check(self.manifest_path, follow_final=False)
        self.ensure_dir(self.txn_dir)
        import json

        with open(self.manifest_path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=2)
        self._push_undo(f"删除事务清单 {self.manifest_path}", lambda: os.remove(self.manifest_path) if os.path.isfile(self.manifest_path) else None)
        self.log.append(f"写入事务清单：{self.manifest_path}")
        return self.manifest_path

    # ---- 提交 / 回滚 ----
    def discard_committed(self) -> None:
        """Only dispose this transaction's own staged objects, never a link target."""
        root = self.guard.check(self.txn_dir)
        if not paths.same_path(os.path.dirname(root), self.archive_dir) or paths.is_reparse_point(root):
            raise GuardError("暂存目录异常")
        parents = set()
        for item in self.archived:
            if item["kind"] == "project_link":
                continue
            path = self.guard.check(item["archive_path"], follow_final=False)
            if not paths.is_within(path, root, strict=True):
                raise GuardError("暂存内容超出当前事务")
            if item["kind"] == "link":
                if paths.link_kind(path) != item["link_type"]:
                    raise GuardError("暂存链接已变化")
            elif item["kind"] != "entity" or paths.is_reparse_point(path) or (
                    item.get("digest") and hashing.hash_package(path) != item["digest"]):
                raise GuardError("暂存原件已变化")
            parent = os.path.dirname(path)
            while paths.is_within(parent, root, strict=True):
                parents.add(parent)
                parent = os.path.dirname(parent)
        # A partial cleanup must never be advertised as a restorable transaction.
        pending = self.guard.check(os.path.join(root, "deleting.json"))
        os.rename(self.guard.check(self.manifest_path), pending)
        for item in self.archived:
            if item["kind"] == "link":
                paths.remove_link(self.guard.check(item["archive_path"], follow_final=False))
            elif item["kind"] == "entity":
                hashing.remove_tree(self.guard.check(item["archive_path"]))
        for parent in sorted(parents, key=len, reverse=True):
            os.rmdir(self.guard.check(parent))
        os.unlink(self.guard.check(pending))
        os.rmdir(self.guard.check(root))

    def _clean_trash(self) -> None:
        """提交后清理本次事务自己的临时回收目录（<事务目录>/trash）。

        只删除本事务在归档目录内的 trash；归档项、清单、链接目标与技能原件都不在这里。
        hashing.remove_tree 不跟随 Junction / 符号链接：遇到链接只移除链接入口自身。
        清理失败只记录日志，不回滚已提交的操作，也不影响后续恢复。
        """
        if not self.trash_dir or not paths.is_dir(self.trash_dir):
            return
        trash = paths.norm_path(self.trash_dir)
        if not paths.same_path(os.path.dirname(trash), self.txn_dir):
            self.log.append(f"操作已完成，跳过清理：暂存回收目录不在当前事务内 {trash}")
            return
        try:
            hashing.remove_tree(trash)
        except (OSError, RuntimeError, ValueError) as exc:
            self.log.append(f"操作已完成，暂存清理失败：{exc}")

    def commit(self) -> None:
        """提交：删除事务 trash 中的内容；归档内容保留以便恢复。"""
        self._clean_trash()
        self.undo_stack.clear()
        for temp, digest, parents in self.project_trash:
            try:
                self.guard.check(temp)
                fp = hashing.fingerprint_package(temp)
                if fp.skipped_links or fp.digest != digest:
                    raise GuardError("暂存副本发生变化")
                hashing.remove_tree(temp)
                for directory in parents:
                    if os.path.isdir(directory) and not paths.is_reparse_point(directory) and not os.listdir(directory):
                        os.rmdir(directory)
            except (OSError, RuntimeError) as exc:
                self.log.append(f"已恢复，需检查暂存目录 {temp}：{exc}")

    def rollback(self) -> tuple[list[str], list[str]]:
        """逆序执行 undo；返回 (日志, 错误)。"""
        log: list[str] = []
        errors: list[str] = []
        for label, fn in reversed(self.undo_stack):
            try:
                fn()
                log.append(f"回滚：{label}")
            except Exception as exc:  # noqa: BLE001 - 回滚需尽力收集全部错误
                errors.append(f"回滚失败（{label}）：{exc}")
        self.undo_stack.clear()
        # 清理本次创建的空目录与空事务目录（尽力而为）
        for d in reversed(self.created_dirs):
            try:
                if os.path.isdir(d) and not os.listdir(d):
                    os.rmdir(d)
            except OSError:
                pass
        try:
            if os.path.isdir(self.txn_dir) and not os.listdir(self.txn_dir):
                os.rmdir(self.txn_dir)
        except OSError:
            pass
        return log, errors
