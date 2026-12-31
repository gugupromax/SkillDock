"""打包自检：不依赖前台窗口，验证真实只读扫描、沙箱目录操作与深色主题切换。

由 `SkillDock.exe --self-test [--self-test-out FILE]` 调用；结果写 JSON（默认打印到 stdout）。
全部在系统临时目录内建沙箱，不写真实技能目录；真实环境只读取扫描结果并断言预演不可执行。
"""
from __future__ import annotations

import json
import os
import tempfile

from . import __version__


def _norm(color: object) -> str:
    s = str(color)
    return s.upper() if s.startswith("#") else s


def run_self_test(out_path: str | None = None) -> int:
    report: dict = {"ok": False, "version": __version__, "frozen": False, "checks": {}, "errors": []}
    try:
        import sys

        report["frozen"] = bool(getattr(sys, "frozen", False))
        checks = report["checks"]

        # ---------- 1. 真实环境只读扫描 ----------
        from .config import load_config
        from .domain.models import OperationRequest
        from .engine import Engine

        real_cfg = load_config()
        real_eng = Engine(real_cfg)
        stats = real_eng.scan.stats
        checks["real_scan"] = {
            "is_sandbox": real_eng.is_sandbox,
            "public_packages": stats.get("public_packages"),
            "packages_total": stats.get("packages_total"),
            "entries_total": stats.get("entries_total"),
            "broken_links": stats.get("broken_links"),
        }
        if real_eng.is_sandbox:
            raise AssertionError("真实模式被误判为沙箱")
        public_rows = real_eng.rows("public")
        if public_rows:
            plan = real_eng.plan(OperationRequest(op="bind", package_id=public_rows[0].package_id, agent_id="codex"))
            checks["real_readonly"] = {"plan_executable": bool(plan.executable)}
            if plan.executable:
                raise AssertionError("真实环境预演不应可执行")
        else:
            checks["real_readonly"] = {"plan_executable": False, "note": "公共库为空，跳过预演断言"}

        # ---------- 2. 隔离沙箱目录操作 + 回滚 ----------
        from . import paths
        from .sandbox import seed_sandbox

        with tempfile.TemporaryDirectory(prefix="skilldock-selftest-") as td:
            sim = os.path.join(td, "sim")
            seed_sandbox(sim, reset=True)
            cfg = load_config(sim_root=sim)
            eng = Engine(cfg)
            base_stats = dict(eng.scan.stats)
            trial_ids = [r.package_id for r in eng.rows("public")[:2]]
            eng.edit_tags(trial_ids, "add", "本地自检")
            reloaded = Engine(cfg)
            if not all("本地自检" in row.categories for row in reloaded.rows("public")[:2]):
                raise AssertionError("标签重启读取失败")
            reloaded.edit_tags(trial_ids, "remove", "本地自检")
            reloaded.edit_tags(trial_ids, "reset")
            eng.refresh()
            if any(eng.manual_tags(pid) for pid in trial_ids):
                raise AssertionError("标签恢复失败")
            checks["tag_persistence"] = True

            alpha2 = next(r for r in eng.rows("public") if r.name == "alpha2")
            plan = eng.plan(OperationRequest(op="bind", package_id=alpha2.package_id, agent_id="workbuddy"))
            if not plan.executable:
                raise AssertionError(f"沙箱 bind 预演被阻断：{[c.code for c in plan.conflicts]}")
            res_bind = eng.execute(plan)
            if res_bind.status != "committed":
                raise AssertionError(f"沙箱 bind 执行失败：{res_bind.errors}")
            link = os.path.join(cfg.agent("workbuddy").skill_dir or "", "alpha2")
            if paths.link_kind(link) not in ("junction", "symlink"):
                raise AssertionError("bind 后未创建 Junction")

            alpha = next(r for r in eng.rows("public") if r.name == "alpha")
            plan_del = eng.plan(OperationRequest(op="delete_public", package_id=alpha.package_id))
            if not plan_del.executable:
                raise AssertionError(f"沙箱 delete_public 预演被阻断：{[c.code for c in plan_del.conflicts]}")
            res_del = eng.execute(plan_del)
            if res_del.status != "committed":
                raise AssertionError(f"沙箱 delete_public 执行失败：{res_del.errors}")
            leftover = [r.name for r in eng.rows("overview") if r.name == "alpha" and r.kind == "link"]
            if leftover:
                raise AssertionError(f"delete_public 后仍残留链接行：{leftover}")

            # 逆序回滚两个事务，统计应回到基线
            rb1 = eng.restore(res_del.txn_id)
            rb2 = eng.restore(res_bind.txn_id)
            if rb1.status != "committed" or rb2.status != "committed":
                raise AssertionError(f"回滚失败：{rb1.errors} {rb2.errors}")
            after_stats = dict(eng.scan.stats)
            same = all(after_stats.get(k) == base_stats.get(k) for k in ("public_packages", "broken_links", "entries_total", "packages_total"))
            if not same:
                raise AssertionError("回滚后统计与基线不一致")
            checks["sandbox_ops"] = {
                "bind": res_bind.status,
                "delete_public": res_del.status,
                "restore": [rb1.status, rb2.status],
                "stats_restored": same,
                "public_packages": after_stats.get("public_packages"),
                "broken_links": after_stats.get("broken_links"),
            }

            # ---------- 3. 深色主题切换（隐藏 Tk 窗口，不抢焦点） ----------
            import tkinter as tk

            from .ui.app import SkillDockApp
            from .ui.dialogs import ArchiveDialog, PlanDialog
            from .ui.theme import DARK_PALETTE, LIGHT_PALETTE

            root = tk.Tk()
            root.withdraw()
            pref = os.path.join(td, "ui_preferences.json")
            app = SkillDockApp(root, Engine(cfg), theme="light", preferences_path=pref)
            root.update()
            try:
                light_ok = _norm(app.container.cget("bg")) == _norm(LIGHT_PALETTE["bg"])
                app.toggle_theme()
                root.update()
                root.update_idletasks()
                root.update()
                dark_ok = app.theme_mode == "dark" and _norm(app.container.cget("bg")) == _norm(DARK_PALETTE["bg"])
                saved = json.load(open(pref, encoding="utf-8")).get("theme") if os.path.isfile(pref) else None

                beta = next(r for r in app.engine.rows("public") if r.name == "beta")
                dlg = PlanDialog(root, app, app.engine.plan(OperationRequest(op="bind", package_id=beta.package_id, agent_id="workbuddy")))
                root.update()
                dlg_ok = _norm(dlg.cget("bg")) == _norm(DARK_PALETTE["bg"])
                dlg.close()
                arch = ArchiveDialog(root, app)
                root.update()
                arch_ok = _norm(arch.cget("bg")) == _norm(DARK_PALETTE["bg"])
                arch.close()
                if not (light_ok and dark_ok and saved == "dark" and dlg_ok and arch_ok):
                    raise AssertionError(f"主题切换校验失败：light={light_ok} dark={dark_ok} saved={saved} plan_dlg={dlg_ok} archive={arch_ok}")
                checks["theme"] = {
                    "light_applied": light_ok,
                    "dark_applied": dark_ok,
                    "preference_saved": saved,
                    "plan_dialog_dark": dlg_ok,
                    "archive_dialog_dark": arch_ok,
                }
            finally:
                try:
                    if app._sash_after_id:
                        root.after_cancel(app._sash_after_id)
                except Exception:
                    pass
                root.destroy()

            # Exercise the packaged management engine under a temporary profile only.
            old = {k: os.environ.get(k) for k in ("USERPROFILE", "LOCALAPPDATA")}
            try:
                trial = load_config(sim_root=sim)
                os.environ.update(USERPROFILE=trial.home, LOCALAPPDATA=os.path.join(td, "local"))
                trial.mode, trial.sim_root = "real", None
                trial.policy = {"allow_real_mutations": True}
                manager = Engine(trial, manage=True)
                row = next(r for r in manager.rows("public") if r.name == "alpha2")
                change = manager.plan(OperationRequest(op="bind", package_id=row.package_id, agent_id="workbuddy"))
                done = manager.execute(change)
                if done.status != "committed" or paths.link_kind(link) != "junction":
                    raise AssertionError("隔离管理模式绑定失败")
                restored = Engine(trial, manage=True).restore(done.txn_id)
                if restored.status != "committed" or paths.lexists(link):
                    raise AssertionError("隔离管理模式恢复失败")
                checks["isolated_management"] = True
            finally:
                for key, value in old.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value

        report["ok"] = True
    except Exception as exc:  # noqa: BLE001
        report["errors"].append(f"{type(exc).__name__}: {exc}")

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text + "\n")
    try:
        print(text)
    except Exception:
        pass
    return 0 if report["ok"] else 1
