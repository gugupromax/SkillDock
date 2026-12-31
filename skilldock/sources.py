"""Read untrusted skill sources as data only."""
import os
import re
import stat
import shutil
import tempfile
import urllib.request
import urllib.parse
import zipfile
from contextlib import contextmanager
from pathlib import Path

from . import paths, hashing, metadata

MAX = 128 * 1024 * 1024


def component(name):
    if (not name or name in (".", "..") or name.endswith((" ", ".")) or os.path.isreserved(name)
            or "/" in name or "\\" in name or ":" in name or any(ord(c) < 32 for c in name)):
        raise ValueError("不安全的文件名：" + repr(name))
    return name


def skill_name(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", name) or name.lower() == "plugins":
        raise ValueError("技能名称必须以字母或数字开头，只能包含字母、数字、点、短横线和下划线。")
    return component(name)


def plain(path):
    p = Path(path)
    if not p.is_absolute() or str(p).startswith("\\\\"):
        raise ValueError("请使用本机绝对路径")
    for part in (p, *p.parents):
        if part.name:
            component(part.name)
        if paths.is_reparse_point(part):
            raise ValueError(f"路径经过链接，请选择实际目录 {part}")
    if not paths.same_path(paths.resolve_real(p), p):
        raise ValueError(f"目录重定向 {p}")
    return p


def inspect_package(folder, *, local_library=False):
    plain(folder)
    md = plain(folder / "SKILL.md")
    if not md.is_file():
        raise ValueError("所选目录缺少 SKILL.md")
    walk = hashing.walk_package(str(folder))
    if walk.skipped_links or walk.errors:
        raise ValueError("技能包含链接或无法读取的文件")
    if any(".git" in Path(rel).parts for rel in walk.directories):
        raise ValueError("技能目录含 .git，请选择技能子目录或使用仓库 ZIP")
    if not local_library and sum(os.stat(full).st_size for _, full in walk.files) > MAX:
        raise ValueError("技能包超过 128 MiB")
    meta = metadata.read_skill_meta(str(md))
    if not meta.frontmatter_ok or not meta.name or not meta.description:
        raise ValueError("请在 SKILL.md 的 YAML 文件头中提供有效的 name 和 description")
    skill_name(meta.name)
    fp = hashing.fingerprint_package(str(folder))
    if fp.skipped_links:
        raise ValueError("技能包含链接")
    return meta, fp


class GithubOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urllib.parse.urlsplit(newurl)
        if dest.scheme != "https" or dest.netloc not in {"api.github.com", "codeload.github.com"}:
            raise ValueError("仅允许 GitHub 官方下载地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, dest):
    match = re.fullmatch(r"https://github\.com/([\w.-]+)/([\w.-]+)(?:/tree/([\w.-]+)(?:/(.+?))?)?/?", url)
    if not match:
        raise ValueError("请输入公开 GitHub 仓库地址或 /tree/分支/技能目录 地址")
    owner, repo, ref, folder = match.groups()
    endpoint = "https://api.github.com/repos/" + component(owner) + "/" + component(repo.removesuffix(".git")) + "/zipball"
    if ref:
        endpoint += "/" + component(ref)
    with urllib.request.build_opener(GithubOnly()).open(endpoint, timeout=25) as response, dest.open("xb") as out:
        while block := response.read(256 * 1024):
            if out.tell() + len(block) > MAX:
                raise ValueError("GitHub 压缩包超过 128 MiB")
            out.write(block)
    return urllib.parse.unquote(folder or "").strip("/")


def extract(archive, root):
    if archive.stat().st_size > MAX:
        raise ValueError("压缩包超过 128 MiB")
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        if len(entries) > 10000 or sum(i.file_size for i in entries) > MAX:
            raise ValueError("解压后超过 128 MiB 或 10000 项")
        seen = set()
        for info in entries:
            parts = [component(n) for n in info.filename.removesuffix("/").split("/")]
            key = "/".join(parts).casefold()
            typ = stat.S_IFMT(info.external_attr >> 16)
            if (key in seen or typ not in (0, stat.S_IFDIR, stat.S_IFREG)
                    or info.external_attr & 0x400 or info.orig_filename != info.filename):
                raise ValueError("压缩包包含重复路径、链接或特殊文件")
            seen.add(key)
            path = root.joinpath(*parts)
            if info.is_dir():
                path.mkdir(exist_ok=True, parents=True)
            else:
                path.parent.mkdir(exist_ok=True, parents=True)
                with z.open(info) as src, path.open("xb") as out:
                    shutil.copyfileobj(src, out)


@contextmanager
def source_folder(source, subdir=""):
    source = str(source).strip()
    if not source:
        raise ValueError("请选择技能来源")
    with tempfile.TemporaryDirectory(prefix="skilldock-src-") as temp:
        base = Path(temp)
        remote = source.startswith("https://")
        if remote:
            archive = base / "source.zip"
            folder = download(source, archive)
        else:
            if "://" in source or source.startswith(("\\\\", "//")):
                raise ValueError("仅支持本地目录、ZIP 或公开 GitHub 地址")
            archive = plain(Path(source).absolute())
            folder = ""
        if archive.is_dir():
            root = archive
        else:
            if archive.suffix.lower() != ".zip":
                raise ValueError("请选择文件夹或 ZIP")
            root = base / "files"
            root.mkdir()
            extract(archive, root)
            if remote:
                tops = list(root.iterdir())
                if len(tops) != 1 or not tops[0].is_dir():
                    raise ValueError("GitHub 压缩包结构异常")
                root = tops[0]
        for part in (folder, subdir.strip()):
            if part:
                root = plain(root.joinpath(*(component(x) for x in part.replace("\\", "/").split("/"))))
        if not root.is_dir():
            raise ValueError("找不到技能子目录")
        if not (root / "SKILL.md").is_file() and not archive.is_dir() and not (folder or subdir):
            choices = sorted(f.parent for f in root.rglob("SKILL.md"))
            if len(choices) != 1:
                examples = "\n".join(str(x.relative_to(root)) for x in choices[:8])
                raise ValueError("请在子目录栏指定一个含 SKILL.md 的目录。\n" + examples)
            root = choices[0]
        yield root
