"""干净环境验证便携版：解压 zip 到临时目录，剥离 Python 环境变量后运行 EXE。

验证项：
1. 真实环境只读扫描（`--scan-only --json`）：统计与源码运行一致，且扫描前后真实技能目录的文件内容、目录结构和链接指向不变；
2. 打包自检（`--self-test`）：真实只读预演不可执行 + 沙箱 bind/delete_public/restore + 深色主题切换与弹窗配色；
3. 空用户目录（模拟一台没有装任何 Agent 的干净机器）：扫描不崩溃、自检仍通过。

用法：
    & "D:\\Program Files\\Python314\\python.exe" scripts\\verify_portable.py [zip 路径]
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _find_zip() -> str:
    dist = os.path.join(ROOT, "dist")
    cands = sorted(f for f in os.listdir(dist) if f.endswith("-portable.zip")) if os.path.isdir(dist) else []
    if not cands:
        raise SystemExit("dist/ 下没有 portable zip，请先运行 scripts/build_portable.py")
    return os.path.join(dist, cands[-1])


def _clean_env(profile: str, local_appdata: str, temp_dir: str) -> dict[str, str]:
    """只保留 Windows 运行必需变量：不含 PYTHONPATH/PYTHONHOME，PATH 里没有 Python。"""
    env = {
        "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
        "WINDIR": os.environ.get("WINDIR", r"C:\Windows"),
        "SystemDrive": os.environ.get("SystemDrive", "C:"),
        "ComSpec": os.environ.get("ComSpec", r"C:\Windows\System32\cmd.exe"),
        "PATHEXT": ".COM;.EXE;.BAT;.CMD",
        "PATH": r"C:\Windows\System32;C:\Windows",
        "TEMP": temp_dir,
        "TMP": temp_dir,
        "USERPROFILE": profile,
        "LOCALAPPDATA": local_appdata,
        "APPDATA": os.path.join(local_appdata, "Roaming"),
        "HOMEDRIVE": os.path.splitdrive(profile)[0] or "C:",
        "HOMEPATH": os.path.splitdrive(profile)[1] or "\\",
    }
    return env


def _tree_state(root: str) -> tuple:
    """Compare content, empty directories and link targets without traversing links."""
    from skilldock import hashing, paths
    if paths.is_reparse_point(root):
        return ("link", paths.link_kind(root), paths.read_link_target(root))
    if not paths.lexists(root):
        return ("absent",)
    fp = hashing.fingerprint_package(root)
    links = tuple(sorted((rel, paths.link_kind(os.path.join(root, rel)),
                          paths.read_link_target(os.path.join(root, rel))) for rel in fp.skipped_links))
    return ("dir", fp.digest, links)


def _listing() -> dict[str, tuple]:
    sys.path.insert(0, ROOT)
    from skilldock.config import load_config
    cfg = load_config()
    roots = {cfg.public_library.path, *(a.skill_dir for a in cfg.agents if a.skill_dir)}
    roots.update(path for project in cfg.projects for _, path in project.resolved_entry_dirs())
    return {root: _tree_state(root) for root in roots if root}


def main() -> int:
    zip_path = sys.argv[1] if len(sys.argv) > 1 else _find_zip()
    report: dict = {"zip": zip_path, "ok": False, "steps": {}, "errors": []}
    tmp = tempfile.mkdtemp(prefix="skilldock-portable-verify-")
    try:
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(tmp)
        exe = os.path.join(tmp, "SkillDock", "SkillDock.exe")
        if not os.path.isfile(exe):
            raise AssertionError(f"解压后找不到 exe：{exe}")
        internal = os.path.join(tmp, "SkillDock", "_internal")
        has_python_dll = any(n.lower().startswith("python3") and n.lower().endswith(".dll") for n in os.listdir(internal))
        report["steps"]["bundle"] = {
            "exe": os.path.relpath(exe, tmp),
            "exe_bytes": os.path.getsize(exe),
            "has_python_dll": has_python_dll,
            "has_tk": any("tcl" in n.lower() or "tk" in n.lower() for n in os.listdir(internal)),
        }

        out_dir = os.path.join(tmp, "out")
        os.makedirs(out_dir, exist_ok=True)
        before = _listing()

        # ---- A. 真实用户目录（只读扫描 + 自检）----
        appdata_a = os.path.join(tmp, "appdata_real")
        os.makedirs(appdata_a, exist_ok=True)
        env_a = _clean_env(os.environ.get("USERPROFILE", ""), appdata_a, tmp)

        # A0：仅内置脱敏示例配置（无 local.json）——应能正常扫描本机公共库与 Agent 目录，项目节点为空
        scan_json0 = os.path.join(out_dir, "scan_default_only.json")
        r = subprocess.run([exe, "--scan-only", "--json", scan_json0], cwd=os.path.dirname(exe), env=env_a, capture_output=True, text=True, timeout=180)
        if r.returncode != 0 or not os.path.isfile(scan_json0):
            raise AssertionError(f"默认配置 --scan-only 失败 rc={r.returncode} stderr={r.stderr[:300]}")
        s0 = json.load(open(scan_json0, encoding="utf-8")).get("stats", {})
        report["steps"]["default_config_scan"] = {k: s0.get(k) for k in ("public_packages", "packages_total", "entries_total", "links", "broken_links")}
        if s0.get("public_packages", 0) <= 0:
            raise AssertionError("默认配置扫描公共库为空（真实用户目录下应能扫到技能）")

        # A1：把本机 config/local.json 放进便携目录 config/（模拟用户本机覆盖）——应与源码运行统计一致
        local_src = os.path.join(ROOT, "config", "local.json")
        if os.path.isfile(local_src):
            os.makedirs(os.path.join(tmp, "SkillDock", "config"), exist_ok=True)
            import shutil as _sh

            _sh.copy2(local_src, os.path.join(tmp, "SkillDock", "config", "local.json"))
        sys.path.insert(0, ROOT)
        from skilldock.config import load_config as _load_cfg
        from skilldock.engine import Engine as _Engine

        src_stats = _Engine(_load_cfg()).scan.stats
        expected = {k: src_stats.get(k) for k in ("public_packages", "packages_total", "entries_total", "links", "broken_links")}

        scan_json = os.path.join(out_dir, "scan_real.json")
        r = subprocess.run([exe, "--scan-only", "--json", scan_json], cwd=os.path.dirname(exe), env=env_a, capture_output=True, text=True, timeout=180)
        report["steps"]["real_scan"] = {"returncode": r.returncode, "json_exists": os.path.isfile(scan_json)}
        if r.returncode != 0 or not os.path.isfile(scan_json):
            raise AssertionError(f"--scan-only 失败 rc={r.returncode} stderr={r.stderr[:200]}")
        scan = json.load(open(scan_json, encoding="utf-8"))
        stats = scan.get("stats", {})
        got = {k: stats.get(k) for k in ("public_packages", "packages_total", "entries_total", "links", "broken_links")}
        report["steps"]["real_scan"]["stats"] = got
        report["steps"]["real_scan"]["matches_source"] = got == expected
        report["steps"]["real_scan"]["expected_from_source"] = expected
        if got != expected:
            raise AssertionError(f"便携版扫描统计与源码运行不一致：{got} != {expected}")

        st_json = os.path.join(out_dir, "selftest_real.json")
        r = subprocess.run([exe, "--self-test", "--self-test-out", st_json], cwd=os.path.dirname(exe), env=env_a, capture_output=True, text=True, timeout=300)
        report["steps"]["self_test"] = {"returncode": r.returncode, "json_exists": os.path.isfile(st_json)}
        if not os.path.isfile(st_json):
            raise AssertionError(f"--self-test 未写出结果 rc={r.returncode} stderr={r.stderr[:300]}")
        st = json.load(open(st_json, encoding="utf-8"))
        report["steps"]["self_test"]["ok"] = st.get("ok")
        report["steps"]["self_test"]["frozen"] = st.get("frozen")
        report["steps"]["self_test"]["checks"] = st.get("checks")
        if r.returncode != 0 or not st.get("ok") or not st.get("frozen"):
            raise AssertionError(f"打包自检失败：{st.get('errors')}")

        # ---- B. 空用户目录（模拟干净机器：移除刚复制的 local.json，只用内置示例配置）----
        copied_local = os.path.join(tmp, "SkillDock", "config", "local.json")
        if os.path.isfile(copied_local):
            os.remove(copied_local)
        empty_home = os.path.join(tmp, "empty_home")
        os.makedirs(empty_home, exist_ok=True)
        appdata_b = os.path.join(tmp, "appdata_empty")
        os.makedirs(appdata_b, exist_ok=True)
        env_b = _clean_env(empty_home, appdata_b, tmp)

        scan_empty = os.path.join(out_dir, "scan_empty.json")
        r = subprocess.run([exe, "--scan-only", "--json", scan_empty], cwd=os.path.dirname(exe), env=env_b, capture_output=True, text=True, timeout=180)
        report["steps"]["empty_home_scan"] = {"returncode": r.returncode, "json_exists": os.path.isfile(scan_empty)}
        if r.returncode != 0 or not os.path.isfile(scan_empty):
            raise AssertionError(f"空目录 --scan-only 失败 rc={r.returncode} stderr={r.stderr[:300]}")
        se = json.load(open(scan_empty, encoding="utf-8")).get("stats", {})
        report["steps"]["empty_home_scan"]["stats"] = {k: se.get(k) for k in ("public_packages", "packages_total", "entries_total")}

        if any(se.get(k) != 0 for k in ("public_packages", "packages_total", "entries_total")):
            raise AssertionError("空环境扫描出现意外条目")
        st_empty = os.path.join(out_dir, "selftest_empty.json")
        r = subprocess.run([exe, "--self-test", "--self-test-out", st_empty], cwd=os.path.dirname(exe), env=env_b, capture_output=True, text=True, timeout=300)
        ste = json.load(open(st_empty, encoding="utf-8")) if os.path.isfile(st_empty) else {}
        report["steps"]["empty_home_self_test"] = {"returncode": r.returncode, "ok": ste.get("ok"), "errors": ste.get("errors")}
        if r.returncode != 0 or not ste.get("ok"):
            raise AssertionError(f"空目录自检失败：{ste.get('errors')}")

        # ---- C. 真实目录只读校验 ----
        after = _listing()
        report["steps"]["real_dirs_unchanged"] = before == after
        if before != after:
            raise AssertionError("验证期间技能目录内容或链接发生变化")
        report["ok"] = True
    except Exception as exc:  # noqa: BLE001
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)

    out_json = os.path.join(ROOT, "build", "verify_portable.json")
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    with open(out_json, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
