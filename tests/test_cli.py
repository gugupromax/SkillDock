"""CLI 测试：只读扫描输出、JSON 导出、模拟沙箱种子（全部临时目录）。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

from skilldock import hashing, paths

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_PY = os.path.join(PROJECT_ROOT, "run.py")


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return subprocess.run([sys.executable, RUN_PY, *args], cwd=PROJECT_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120)


class CliTests(unittest.TestCase):
    def test_scan_only_and_json_export(self) -> None:
        with tempfile.TemporaryDirectory(prefix="skilldock-cli-") as td:
            out = os.path.join(td, "scan.json")
            res = run_cli("--scan-only", "--json", out)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("只读盘点", res.stdout)
            self.assertTrue(os.path.isfile(out))
            with open(out, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["environment"], "real")
            self.assertIn("stats", data)
            self.assertGreater(len(data["packages"]), 0)
            self.assertGreater(len(data["entries"]), 0)

    def test_seed_sandbox_and_scan_and_archive(self) -> None:
        td = paths.norm_path(tempfile.mkdtemp(prefix="skilldock-cli-sim-"))
        self.addCleanup(lambda: hashing.remove_tree(td))
        sim = os.path.join(td, "sim")
        res = run_cli("--seed-sandbox", sim)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("已生成模拟沙箱", res.stdout)
        res2 = run_cli("--sim-root", sim, "--scan-only")
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertIn("模拟沙箱", res2.stdout)
        self.assertIn("断链 1", res2.stdout)
        res3 = run_cli("--sim-root", sim, "--archive")
        self.assertEqual(res3.returncode, 0, res3.stderr)
        self.assertIn("暂无归档记录", res3.stdout)

    def test_sim_root_not_initialized(self) -> None:
        td = paths.norm_path(tempfile.mkdtemp(prefix="skilldock-cli-missing-"))
        self.addCleanup(lambda: hashing.remove_tree(td))
        res = run_cli("--sim-root", os.path.join(td, "not-seeded"), "--scan-only")
        self.assertEqual(res.returncode, 2)
        self.assertIn("尚未初始化", res.stdout)


if __name__ == "__main__":
    unittest.main()
