"""命令行入口：启动 GUI、只读扫描、列出归档、生成模拟沙箱、打包自检。"""
from __future__ import annotations

import argparse
import os
import sys

from .config import FROZEN, load_config


def _fix_stdio() -> None:
    """便携版为 windowed 程序：从命令行启动时附着父控制台，双击启动时静默丢弃输出。"""
    if sys.stdout is None or sys.stderr is None:
        if os.name == "nt":
            try:
                import ctypes

                ctypes.windll.kernel32.AttachConsole(-1)
            except Exception:
                pass
        for name in ("stdout", "stderr"):
            if getattr(sys, name) is None:
                try:
                    setattr(sys, name, open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1))
                except Exception:
                    try:
                        setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
                    except Exception:
                        pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def _launch_hint() -> str:
    """命令行提示里展示的启动方式：源码运行是 python run.py，便携版是 SkillDock.exe。"""
    if FROZEN:
        return os.path.basename(sys.executable)
    return "python run.py"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="SkillDock", description="SkillDock · 跨 Agent 技能管理器（桌面管理 + 只读扫描 + 沙箱演练）")
    p.add_argument("--config", default=None, help="配置文件路径（默认 config/default.json）")
    p.add_argument("--sim-root", default=None, metavar="DIR", help="以隔离模拟沙箱目录运行（仅此处允许执行变更）")
    p.add_argument("--seed-sandbox", default=None, metavar="DIR", help="生成一个可丢弃的模拟沙箱（仅允许项目 sandbox/ 或系统临时目录）")
    p.add_argument("--reset", action="store_true", help="配合 --seed-sandbox 重建已存在的沙箱")
    p.add_argument("--scan-only", action="store_true", help="只做只读盘点并输出摘要，不启动界面")
    p.add_argument("--json", dest="json_path", default=None, metavar="FILE", help="配合 --scan-only 导出完整扫描 JSON")
    p.add_argument("--archive", action="store_true", help="列出归档/恢复事务（只读）")
    p.add_argument("--theme", choices=["light", "dark"], default=None, help="启动界面时强制主题（同时写入偏好；默认读取已保存偏好，首次为深色）")
    p.add_argument("--self-test", action="store_true", help="后台自检：真实只读扫描 + 沙箱目录操作与回滚 + 深色主题切换（不打开可见窗口）")
    p.add_argument("--self-test-out", default=None, metavar="FILE", help="配合 --self-test 把 JSON 结果写入文件")
    p.add_argument("command", nargs="?", choices=["install", "assign", "library"])
    p.add_argument("source", nargs="?", help="安装来源或已入库技能名")
    p.add_argument("--agents", help="客户端 ID，逗号分隔。留空表示不分配")
    p.add_argument("--library", default="", help="首次安装时指定独立原件库的绝对路径")
    p.add_argument("--project", default="", help="已登记项目 ID")
    p.add_argument("--subdir", default="", help="仓库或 ZIP 内技能子目录")
    p.add_argument("--adopt", default="", help="将客户端自有原件纳入管理，指定原客户端 ID")
    p.add_argument("--dry-run", action="store_true", help="只检查，不写入")
    return p


def main(argv: list[str] | None = None) -> int:
    _fix_stdio()
    args = build_parser().parse_args(argv)

    if args.self_test:
        from .selftest import run_self_test

        return run_self_test(args.self_test_out)

    if args.seed_sandbox:
        from .sandbox import seed_sandbox

        try:
            info = seed_sandbox(args.seed_sandbox, reset=args.reset)
        except Exception as exc:  # noqa: BLE001
            print(f"生成模拟沙箱失败：{exc}")
            return 2
        print(f"已生成模拟沙箱：{info['sim_root']}")
        print(f"启动沙箱界面：{_launch_hint()} --sim-root \"{info['sim_root']}\"")
        return 0

    cfg = load_config(args.config, sim_root=args.sim_root)
    if args.sim_root and not os.path.isdir(cfg.home):
        print(f"模拟沙箱尚未初始化：{cfg.sim_root}")
        print(f"请先运行：{_launch_hint()} --seed-sandbox \"{cfg.sim_root}\"")
        return 2

    from .engine import Engine

    if args.command:
        from .sources import source_folder, skill_name
        from contextlib import nullcontext
        try:
            if args.config or args.scan_only or args.archive:
                raise ValueError("安装命令不能混用其他模式或自定义配置文件")
            engine = Engine(cfg, manage=not cfg.is_sandbox)
            lib = engine.library(args.project, args.library)
            if args.command == "library":
                import json
                print(json.dumps({"root": str(lib.root), "skills": lib.records(), "agents": lib.destinations(),
                                  "projects": {p.id: p.name for p in cfg.projects}}, ensure_ascii=False, indent=2))
                return 0
            if not args.source:
                raise ValueError("请提供技能来源或已安装名称")
            existing = args.command == "assign"
            if existing and args.agents is None:
                raise ValueError("请明确指定 --agents，解除全部使用 --agents=")
            agents = [a.strip() for a in (args.agents or "").split(",") if a.strip()]
            context = (nullcontext(lib.root / "skills" / skill_name(args.source)) if existing
                       else source_folder(args.source, args.subdir))
            with context as folder:
                plan = lib.plan(folder, args.source, agents, args.adopt, existing)
                print(plan.summary())
                if not args.dry_run:
                    lib.apply(plan)
                    print("完成。请在目标客户端新建会话确认加载。")
            return 0
        except Exception as exc:
            print(f"操作未完成：{exc}", file=sys.stderr)
            return 2

    if args.archive:
        eng = Engine(cfg)
        recs = eng.archive_records()
        if not recs:
            print(f"暂无归档记录（模式：{eng.mode_label}）")
            return 0
        print(f"归档事务（模式：{eng.mode_label}）：")
        for r in recs:
            print(f"  {r.txn_id}  op={r.op}  status={r.status}  archived={r.archived_count}  created={r.created_count}  {r.created_at}")
        return 0

    if args.scan_only:
        eng = Engine(cfg)
        for line in eng.summary_lines():
            print(line)
        if args.json_path:
            out = eng.export_scan_json(args.json_path)
            print(f"已导出扫描 JSON：{out}")
        return 0

    from .ui.app import launch

    return launch(cfg, theme=args.theme)
