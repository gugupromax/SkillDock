"""命令行入口：启动 GUI、只读扫描、列出归档、生成模拟沙箱。"""
from __future__ import annotations

import argparse
import os
import sys

from .config import load_config


def _fix_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="SkillDock", description="SkillDock · 跨 Agent 技能管理器（第一版，只读盘点 + 预演 + 沙箱演练）")
    p.add_argument("--config", default=None, help="配置文件路径（默认 config/default.json）")
    p.add_argument("--sim-root", default=None, metavar="DIR", help="以隔离模拟沙箱目录运行（仅此处允许执行变更）")
    p.add_argument("--seed-sandbox", default=None, metavar="DIR", help="生成一个可丢弃的模拟沙箱（仅允许项目 sandbox/ 或系统临时目录）")
    p.add_argument("--reset", action="store_true", help="配合 --seed-sandbox 重建已存在的沙箱")
    p.add_argument("--scan-only", action="store_true", help="只做只读盘点并输出摘要，不启动界面")
    p.add_argument("--json", dest="json_path", default=None, metavar="FILE", help="配合 --scan-only 导出完整扫描 JSON")
    p.add_argument("--archive", action="store_true", help="列出归档/恢复事务（只读）")
    p.add_argument("--theme", choices=["light", "dark"], default=None, help="启动界面时强制主题（同时写入偏好；默认读取已保存偏好，首次为浅色）")
    return p


def main(argv: list[str] | None = None) -> int:
    _fix_stdio()
    args = build_parser().parse_args(argv)

    if args.seed_sandbox:
        from .sandbox import seed_sandbox

        try:
            info = seed_sandbox(args.seed_sandbox, reset=args.reset)
        except Exception as exc:  # noqa: BLE001
            print(f"生成模拟沙箱失败：{exc}")
            return 2
        print(f"已生成模拟沙箱：{info['sim_root']}")
        print(f"启动沙箱界面：python run.py --sim-root \"{info['sim_root']}\"")
        return 0

    cfg = load_config(args.config, sim_root=args.sim_root)
    if args.sim_root and not os.path.isdir(cfg.home):
        print(f"模拟沙箱尚未初始化：{cfg.sim_root}")
        print(f"请先运行：python run.py --seed-sandbox \"{cfg.sim_root}\"")
        return 2

    from .engine import Engine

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
