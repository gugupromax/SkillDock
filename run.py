#!/usr/bin/env python
"""SkillDock 启动脚本（Windows 桌面应用）。

用法：
  python run.py                          # 启动界面（真实环境：只读盘点 + 操作预演）
  python run.py --scan-only              # 只读扫描并打印摘要
  python run.py --scan-only --json data/latest_scan.json
  python run.py --seed-sandbox sandbox/demo --reset   # 生成隔离模拟沙箱
  python run.py --sim-root sandbox/demo  # 在模拟沙箱中运行（允许在沙箱内演练执行/恢复）
"""
from __future__ import annotations

import sys

from skilldock.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
