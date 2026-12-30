"""Windows 路径规范化、大小写不敏感比较、重解析点 / Junction / 符号链接识别。

纪律：
- 不递归跟随链接；链接只读取自身与一层目标。
- 所有路径比较使用大小写不敏感的规范化形式（ntpath.normcase）。
- 扩展路径前缀 ``\\\\?\\`` 统一剥离，避免与普通路径比较失败。
"""
from __future__ import annotations

import ntpath
import os
import stat
from dataclasses import dataclass
from typing import Iterator

EXT_PREFIX = "\\\\?\\"
UNC_EXT_PREFIX = "\\\\?\\UNC\\"
FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def strip_extended_prefix(path: str) -> str:
    """去掉 Windows 扩展路径前缀 ``\\\\?\\`` / ``\\\\?\\UNC\\``。"""
    if not path:
        return path
    if path.startswith(UNC_EXT_PREFIX):
        return "\\\\" + path[len(UNC_EXT_PREFIX):]
    if path.startswith(EXT_PREFIX):
        return path[len(EXT_PREFIX):]
    return path


def norm_path(path: os.PathLike[str] | str) -> str:
    """绝对化、规范化路径（保留原始大小写，去掉扩展前缀）。"""
    s = os.fspath(path)
    s = strip_extended_prefix(s)
    s = ntpath.normpath(ntpath.abspath(s))
    return strip_extended_prefix(s)


def canon(path: os.PathLike[str] | str) -> str:
    """用于比较的规范化键：大小写不敏感。"""
    return ntpath.normcase(norm_path(path))


def same_path(a: os.PathLike[str] | str, b: os.PathLike[str] | str) -> bool:
    return canon(a) == canon(b)


def is_within(child: os.PathLike[str] | str, parent: os.PathLike[str] | str, *, strict: bool = False) -> bool:
    """child 是否位于 parent 之内（大小写不敏感）。strict=True 时不含相等。"""
    c = canon(child)
    p = canon(parent)
    if c == p:
        return not strict
    if not p.endswith(os.sep):
        p = p + os.sep
    return c.startswith(p)


def lexists(path: os.PathLike[str] | str) -> bool:
    """入口自身是否存在（断链也返回 True）。"""
    return os.path.lexists(os.fspath(path))


def path_exists(path: os.PathLike[str] | str) -> bool:
    """目标是否存在（跟随链接；断链返回 False）。"""
    try:
        return os.path.exists(os.fspath(path))
    except OSError:
        return False


def is_dir(path: os.PathLike[str] | str) -> bool:
    try:
        return os.path.isdir(os.fspath(path))
    except OSError:
        return False


def is_reparse_point(path: os.PathLike[str] | str) -> bool:
    """入口自身是否是重解析点（Junction / 符号链接 / 其他）。不跟随。"""
    try:
        st = os.lstat(os.fspath(path))
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def link_kind(path: os.PathLike[str] | str) -> str | None:
    """返回 ``junction`` / ``symlink`` / ``reparse``；普通文件或目录返回 None。"""
    if not lexists(path):
        return None
    p = os.fspath(path)
    try:
        if os.path.isjunction(p):
            return "junction"
        if os.path.islink(p):
            return "symlink"
        st = os.lstat(p)
        if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
            return "reparse"
    except OSError:
        return None
    return None


def is_junction(path: os.PathLike[str] | str) -> bool:
    """入口是否是 Junction。"""
    try:
        return bool(os.path.isjunction(os.fspath(path)))
    except (OSError, AttributeError):
        return False


def read_link_target(path: os.PathLike[str] | str) -> str | None:
    """读取链接目标并规范化为普通绝对路径；失败返回 None。"""
    p = os.fspath(path)
    try:
        raw = os.readlink(p)
    except OSError:
        return None
    raw = strip_extended_prefix(raw)
    if not ntpath.isabs(raw):
        raw = ntpath.join(ntpath.dirname(norm_path(p)), raw)
    return ntpath.normpath(strip_extended_prefix(raw))


def resolve_real(path: os.PathLike[str] | str) -> str:
    """解析链接链后的真实路径（不要求存在；失败时退回规范化路径）。"""
    p = strip_extended_prefix(os.fspath(path))
    try:
        real = os.path.realpath(p)
    except OSError:
        real = ntpath.abspath(p)
    return ntpath.normpath(strip_extended_prefix(real))


def create_junction(link: os.PathLike[str] | str, target: os.PathLike[str] | str) -> None:
    """创建目录 Junction（无需管理员权限）。失败抛 OSError。"""
    import _winapi  # Windows 专用标准库扩展

    link_s = norm_path(link)
    target_s = norm_path(target)
    if lexists(link_s):
        raise FileExistsError(f"入口已存在：{link_s}")
    if not is_dir(target_s):
        raise FileNotFoundError(f"Junction 目标目录不存在：{target_s}")
    _winapi.CreateJunction(target_s, link_s)


def remove_link(path: os.PathLike[str] | str) -> None:
    """只删除链接入口自身，不触碰目标。要求入口确实是链接。"""
    p = norm_path(path)
    kind = link_kind(p)
    if kind is None:
        raise ValueError(f"不是链接入口，拒绝按链接删除：{p}")
    if kind == "junction":
        os.rmdir(p)
        return
    # 符号链接：目录链接用 rmdir，文件链接用 unlink；断链时按 rmdir 再退回 unlink。
    errors: list[OSError] = []
    for fn in (os.rmdir, os.unlink):
        try:
            fn(p)
            return
        except OSError as exc:  # pragma: no cover - 依平台行为
            errors.append(exc)
    raise errors[-1]


@dataclass(frozen=True)
class EntryStat:
    exists: bool
    is_dir: bool
    is_file: bool
    link: str | None
    size: int = 0
    mtime: float = 0.0


def entry_stat(path: os.PathLike[str] | str) -> EntryStat:
    """不跟随链接的入口信息（用 lstat）。"""
    p = os.fspath(path)
    lk = link_kind(p)
    if not lexists(p):
        return EntryStat(False, False, False, None)
    try:
        st = os.lstat(p)
    except OSError:
        return EntryStat(True, False, False, lk)
    is_dir_entry = stat.S_ISDIR(st.st_mode) or lk is not None
    return EntryStat(
        exists=True,
        is_dir=bool(is_dir_entry),
        is_file=stat.S_ISREG(st.st_mode),
        link=lk,
        size=st.st_size,
        mtime=st.st_mtime,
    )


def iter_dir_entries(root: os.PathLike[str] | str) -> Iterator[os.DirEntry[str]]:
    """有界列出目录的直接子项（不递归）。目录不存在时返回空迭代。"""
    root_s = norm_path(root)
    if not is_dir(root_s):
        return iter(())
    try:
        with os.scandir(root_s) as it:
            items = sorted(it, key=lambda e: ntpath.normcase(e.name))
        return iter(items)
    except OSError:
        return iter(())
