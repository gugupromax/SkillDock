"""构建 Windows 便携版：PyInstaller onedir + windowed，打包成 zip 并生成 sha256。

用法：
    & "D:\\Program Files\\Python314\\python.exe" scripts\\build_portable.py
产物：
    dist\\SkillDock\\SkillDock.exe                       （解压后的可执行文件）
    dist\\SkillDock-<version>-win64-portable.zip          （发布用压缩包）
    dist\\SkillDock-<version>-win64-portable.zip.sha256
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from skilldock import __version__  # noqa: E402


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 SkillDock Windows 便携版")
    parser.add_argument("--out", default="", help="输出目录（默认 dist/；候选版指定独立目录，不覆盖现有产物）")
    parser.add_argument("--label", default="", help="候选版标签，追加到 zip 文件名和工作目录名")
    args = parser.parse_args(argv)
    suffix = f"-{args.label}" if args.label else ""
    dist = os.path.abspath(args.out) if args.out else os.path.join(ROOT, "dist")
    work = os.path.join(ROOT, "build", "work" + suffix)
    spec_dir = os.path.join(ROOT, "build")
    app_dir = os.path.join(dist, "SkillDock")
    for p in (app_dir, work):
        if os.path.isdir(p):
            shutil.rmtree(p)
    os.makedirs(dist, exist_ok=True)
    os.makedirs(work, exist_ok=True)

    icon = os.path.join(ROOT, "assets", "skilldock.ico")
    # Keep the Explorer version, title, and archive tied to the same version.
    base, _, rc = __version__.partition("-rc")
    numbers = (*map(int, base.split(".")), int(rc or "0"))
    resource = os.path.join(work, "version.txt")
    with open(resource, "w", encoding="utf-8") as fh:
        fh.write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, flags={2 if rc else 0}),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('FileDescription', 'SkillDock'),
    StringStruct('FileVersion', '{__version__}'),
    StringStruct('ProductName', 'SkillDock'),
    StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])""")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        "--name", "SkillDock", "--version-file", resource,
        "--distpath", dist,
        "--workpath", work,
        "--specpath", spec_dir,
        "--add-data", f"{os.path.join(ROOT, 'config', 'default.json')};config",
        "--exclude-module", "PIL",
        "--exclude-module", "numpy",
        "--exclude-module", "unittest",
        "--exclude-module", "pytest",
    ]
    if os.path.isfile(icon):
        cmd += ["--icon", icon]
    cmd.append(os.path.join(ROOT, "run.py"))

    print("running:", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=ROOT)
    if proc.returncode != 0:
        print("PyInstaller 失败，返回码", proc.returncode)
        return proc.returncode

    exe = os.path.join(app_dir, "SkillDock.exe")
    if not os.path.isfile(exe):
        print("未生成可执行文件：", exe)
        return 2

    docs = os.path.join(ROOT, "docs")
    with open(os.path.join(docs, "先读我.txt"), encoding="utf-8") as fh:
        readme = fh.read().replace("{version}", __version__)
    with open(os.path.join(app_dir, "先读我.txt"), "w", encoding="utf-8-sig") as fh:
        fh.write(readme)
    shutil.copyfile(os.path.join(docs, "安装与分配.md"), os.path.join(app_dir, "安装与分配.md"))

    zip_name = f"SkillDock-{__version__}{suffix}-win64-portable.zip"
    zip_path = os.path.join(dist, zip_name)
    if os.path.isfile(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for dp, dns, fns in os.walk(app_dir):
            for fn in sorted(fns):
                full = os.path.join(dp, fn)
                rel = os.path.relpath(full, dist)
                zf.write(full, rel)
    digest = sha256_file(zip_path)
    sha_path = zip_path + ".sha256"
    with open(sha_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"{digest}  {zip_name}\n")

    exe_size = os.path.getsize(exe)
    zip_size = os.path.getsize(zip_path)
    print(f"\nEXE:   {exe}  ({exe_size / 1024 / 1024:.1f} MB)")
    print(f"ZIP:   {zip_path}  ({zip_size / 1024 / 1024:.1f} MB)")
    print(f"SHA256:{digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
