"""写保护、事务与 Windows 文件系统原语。

核心安全不变量：
1. 任何写入（创建/移动/删除/复制/建 Junction）都必须经过 WriteGuard；
2. WriteGuard 只允许在隔离模拟根（sim_root）内操作，并拒绝真实/受保护目录；
3. 真实环境没有可用的 WriteGuard（executor 直接拒绝），不是靠界面按钮置灰；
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
        self.log: list[str] = []
        self.fault_injector = fault_injector
        self.manifest_path = os.path.join(self.txn_dir, "manifest.json")

    # ---- 内部辅助 ----
    def _push_undo(self, label: str, fn: Callable[[], None]) -> None:
        self.undo_stack.append((label, fn))

    def ensure_dir(self, path: str) -> str:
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
        kind = paths.link_kind(p)
        if kind is None:
            raise PreconditionError(f"不是链接入口：{p}")
        target = paths.read_link_target(p)
        paths.remove_link(p)
        if kind == "junction" and target and os.path.isdir(target):
            self._push_undo(f"重建被移除的 Junction {p}", lambda: paths.create_junction(p, target))
        self.log.append(f"移除链接：{p}")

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
        self.log.append(f"归档原件：{src_p} -> {dst_p}")

    def repoint_link(self, path: str, old_target: str, new_target: str) -> None:
        p = self.guard.check(path, follow_final=False)
        if paths.link_kind(p) is None:
            raise PreconditionError(f"不是链接入口：{p}")
        self.guard.check_link_target(p, new_target)
        paths.remove_link(p)
        paths.create_junction(p, new_target)
        self._push_undo(
            f"把链接改回旧目标 {p}",
            lambda: (paths.remove_link(p), paths.create_junction(p, old_target)),
        )
        self.repointed.append({"path": p, "old_target": paths.norm_path(old_target), "new_target": paths.norm_path(new_target)})
        self.log.append(f"重定向链接：{p} -> {new_target}")

    def write_manifest(self, plan_meta: dict) -> str:
        manifest = {
            "txn_id": self.txn_id,
            "environment": "sandbox",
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
    def commit(self) -> None:
        """提交：删除事务 trash 中的内容；归档内容保留以便恢复。"""
        if self.trash_dir and os.path.isdir(self.trash_dir):
            hashing.remove_tree(self.trash_dir)
        self.undo_stack.clear()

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
