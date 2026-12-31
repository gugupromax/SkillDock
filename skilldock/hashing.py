"""技能包哈希与文件树复制。

- 仅在迁移 / 冲突判断时按文件计算哈希（不在全量扫描时递归哈希）。
- 遍历绝不跟随 Junction / 符号链接；遇到包内嵌套链接时哈希会跳过并在复制时显式拒绝。
- 哈希口径：包含空目录，按相对路径排序，逐文件 SHA256，再对 "relpath:hash\\n" 清单做 SHA256。
"""
from __future__ import annotations

import hashlib
import ntpath
import os
import shutil
from dataclasses import dataclass, field

from . import paths


class UnsafeTreeError(RuntimeError):
    """包内包含嵌套链接或其他不支持复制的条目。"""


class VerificationError(RuntimeError):
    """哈希校验失败。"""


@dataclass
class TreeWalk:
    directories: list[str] = field(default_factory=list)
    files: list[tuple[str, str]] = field(default_factory=list)  # (相对 posix 路径, 绝对路径)
    skipped_links: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def walk_package(root: str | os.PathLike[str], *, max_files: int = 20000) -> TreeWalk:
    """有界遍历包内普通文件，不跟随重解析点。"""
    root_s = paths.norm_path(root)
    result = TreeWalk()
    if not paths.is_dir(root_s) or paths.link_kind(root_s) is not None:
        result.errors.append(f"不是普通目录：{root_s}")
        return result
    stack = [root_s]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                entries = sorted(it, key=lambda e: ntpath.normcase(e.name))
        except OSError as exc:
            result.errors.append(f"无法读取目录 {cur}：{exc}")
            continue
        for entry in entries:
            full = paths.norm_path(entry.path)
            rel = os.path.relpath(full, root_s).replace(os.sep, "/")
            if paths.is_reparse_point(full):
                result.skipped_links.append(rel)
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                is_dir = False
            if is_dir:
                result.directories.append(rel)
                stack.append(full)
            else:
                if len(result.files) >= max_files:
                    result.errors.append(f"文件数超过上限 {max_files}，已截断")
                    return result
                result.files.append((rel, full))
    result.files.sort(key=lambda item: item[0])
    return result


def sha256_file(path: str | os.PathLike[str]) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


@dataclass(frozen=True)
class PackageFingerprint:
    digest: str
    file_count: int
    total_bytes: int
    skipped_links: tuple[str, ...] = ()


def fingerprint_package(root: str | os.PathLike[str]) -> PackageFingerprint:
    """计算整个包的内容指纹（逐文件 SHA256 后再汇总）。"""
    walk = walk_package(root)
    if walk.errors:
        raise VerificationError("；".join(walk.errors))
    lines = [f"dir/{rel}/" for rel in sorted(walk.directories)]
    total = 0
    for rel, full in walk.files:
        size = os.path.getsize(full)
        total += size
        lines.append(f"{rel}:{sha256_file(full)}")
    manifest = "\n".join(lines)
    digest = hashlib.sha256(manifest.encode("utf-8")).hexdigest().upper()
    return PackageFingerprint(digest=digest, file_count=len(walk.files), total_bytes=total, skipped_links=tuple(walk.skipped_links))


def hash_package(root: str | os.PathLike[str]) -> str:
    return fingerprint_package(root).digest


def copy_tree_plain(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
    """复制完整目录树（普通文件），拒绝跟随/复制包内嵌套链接。"""
    src_s = paths.norm_path(src)
    dst_s = paths.norm_path(dst)
    if not paths.is_dir(src_s) or paths.link_kind(src_s) is not None:
        raise UnsafeTreeError(f"源不是普通目录：{src_s}")
    if paths.lexists(dst_s):
        raise FileExistsError(f"目标已存在：{dst_s}")
    walk = walk_package(src_s)
    if walk.errors:
        raise UnsafeTreeError("；".join(walk.errors))
    if walk.skipped_links:
        raise UnsafeTreeError(f"源包内包含链接，拒绝复制：{', '.join(walk.skipped_links)}")
    os.makedirs(dst_s, exist_ok=False)
    try:
        for rel in walk.directories:
            os.mkdir(os.path.join(dst_s, *rel.split("/")))
        for rel, full in walk.files:
            shutil.copy2(full, os.path.join(dst_s, *rel.split("/")))
    except Exception:
        remove_tree(dst_s)
        raise


def remove_tree(path: str | os.PathLike[str]) -> None:
    """删除普通目录树（绝不跟随重解析点；遇到链接只移除链接自身）。

    不用 shutil.rmtree：部分运行环境会拦截 rmtree 并尝试遍历链接目标，遇到断链会失败。
    """
    p = paths.norm_path(path)
    if not paths.lexists(p):
        return
    if paths.link_kind(p) is not None:
        paths.remove_link(p)
        return
    if not paths.is_dir(p):
        os.unlink(p)
        return

    def _rm_dir(cur: str) -> None:
        try:
            with os.scandir(cur) as it:
                entries = list(it)
        except OSError:
            entries = []
        for entry in entries:
            full = paths.norm_path(entry.path)
            if paths.link_kind(full) is not None:
                paths.remove_link(full)
                continue
            try:
                is_dir_entry = entry.is_dir(follow_symlinks=False)
            except OSError:
                is_dir_entry = False
            if is_dir_entry:
                _rm_dir(full)
            else:
                try:
                    os.unlink(full)
                except PermissionError:
                    os.chmod(full, 0o666)
                    os.unlink(full)
        try:
            os.rmdir(cur)
        except PermissionError:
            os.chmod(cur, 0o777)
            os.rmdir(cur)

    _rm_dir(p)
