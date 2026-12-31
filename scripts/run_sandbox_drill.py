"""模拟沙箱演练脚本：在隔离沙箱里跑一遍 bind / unbind / promote / share / migrate / delete_public / restore。

只在 `sandbox/` 或系统临时目录内的模拟环境操作；真实技能目录全程只读。
输出每一步的：预演可否执行、冲突、执行状态、断链数、与操作前快照的差异数、恢复后快照是否一致。

用法：
    & "D:\\Program Files\\Python314\\python.exe" scripts\\run_sandbox_drill.py
    & "D:\\Program Files\\Python314\\python.exe" scripts\\run_sandbox_drill.py --keep
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from skilldock import hashing, paths  # noqa: E402
from skilldock.config import load_config  # noqa: E402
from skilldock.domain.models import OperationRequest  # noqa: E402
from skilldock.engine import Engine  # noqa: E402
from skilldock.sandbox import seed_sandbox  # noqa: E402
from tests.test_sandbox_regression import dangling_links, diff_snapshots, snapshot_tree  # noqa: E402


def find(eng: Engine, scope: str, name: str, kind: str | None = None):
    for r in eng.rows(scope):
        if r.name == name and (kind is None or r.kind == kind):
            return r
    raise SystemExit(f"[FAIL] 找不到行 scope={scope} name={name} kind={kind}")


class Drill:
    def __init__(self, root: str) -> None:
        info = seed_sandbox(root, reset=True)
        self.home = info["home"]
        self.cfg = load_config(sim_root=root)
        self.eng = Engine(self.cfg)
        self.rows: list[tuple[str, str, str, str, str, str]] = []
        self.failed = 0

    def step(self, label: str, req: OperationRequest, expect_exec: bool = True) -> tuple[str | None, dict | None]:
        before = snapshot_tree(self.home)
        broken_before = len(dangling_links(self.home))
        plan = self.eng.plan(req)
        codes = sorted({c.code for c in plan.conflicts})
        if not plan.executable:
            ok = (not expect_exec)
            self.rows.append((label, "阻断" if not expect_exec else "阻断(意外)", ",".join(codes) or "-", "-", "-", "OK" if ok else "FAIL"))
            if not ok:
                self.failed += 1
            return None, None
        if not expect_exec:
            self.rows.append((label, "可执行(意外)", ",".join(codes) or "-", "-", "-", "FAIL"))
            self.failed += 1
            return None, None
        res = self.eng.execute(plan)
        diff_after = diff_snapshots(before, snapshot_tree(self.home))
        broken = len(dangling_links(self.home))
        ok1 = res.status == "committed"
        rr = self.eng.restore(res.txn_id)
        restored_ok = (
            diff_snapshots(before, snapshot_tree(self.home)) == []
            and rr.status == "committed"
            and len(dangling_links(self.home)) == broken_before
        )
        verdict = "OK" if (ok1 and restored_ok) else "FAIL"
        if verdict == "FAIL":
            self.failed += 1
        self.rows.append((label, res.status, ",".join(codes) or "-", f"{len(diff_after)}", f"{broken}", verdict))
        return res.txn_id, {"diff": diff_after, "broken": broken, "restored": restored_ok, "errors": res.errors}

    def report(self) -> None:
        head = ("步骤", "执行", "冲突码", "变更项", "断链", "回滚一致")
        widths = [max(len(str(r[i])) for r in ([head] + [tuple(x) if len(x) == 6 else x for x in self.rows])) for i in range(6)]
        def fmt(row):
            return " | ".join(str(c).ljust(widths[i]) for i, c in enumerate(row))
        print(fmt(head))
        print("-+-".join("-" * w for w in widths))
        for r in self.rows:
            print(fmt(r))
        print(f"\n共 {len(self.rows)} 步，失败 {self.failed} 步")


def main() -> int:
    ap = argparse.ArgumentParser(description="SkillDock 模拟沙箱演练")
    ap.add_argument("--sim-root", default="", help="沙箱根（默认 sandbox/drill-011）")
    ap.add_argument("--keep", action="store_true", help="保留演练后的沙箱目录（默认结束时清空为干净种子）")
    args = ap.parse_args()
    root = paths.norm_path(args.sim_root or os.path.join(ROOT, "sandbox", "drill-011"))
    if not paths.is_within(root, os.path.join(ROOT, "sandbox"), strict=True):
        # 非项目 sandbox/ 时仅允许临时目录，交给 seed_sandbox 校验
        pass
    d = Drill(root)
    eng = d.eng

    # 1. bind 公共 alpha2 到 workbuddy
    d.step("bind alpha2 -> workbuddy", OperationRequest(op="bind", package_id=find(eng, "public", "alpha2").package_id, agent_id="workbuddy"))
    # 2. unbind 断链
    d.step("unbind broken-demo", OperationRequest(op="unbind", entry_id=find(eng, "agent:workbuddy", "broken-demo").entry_id))
    # 3. promote 自有原件
    d.step("promote own-tool", OperationRequest(op="promote", entry_id=find(eng, "agent:codex", "own-tool").entry_id))
    # 4. share 自有原件
    d.step("share video-studio -> workbuddy", OperationRequest(op="share", entry_id=find(eng, "agent:antigravity", "video-studio").entry_id, agent_id="workbuddy", mode="share"))
    # 5. migrate 自有原件
    d.step("migrate video-studio -> workbuddy", OperationRequest(op="migrate", entry_id=find(eng, "agent:antigravity", "video-studio").entry_id, agent_id="workbuddy", mode="migrate"))
    # 6. delete_owned
    d.step("delete_owned media-kit(antigravity)", OperationRequest(op="delete_owned", entry_id=find(eng, "agent:antigravity", "media-kit").entry_id))
    # 7. delete_public（会清理 workbuddy/antigravity 链接与原生发现）
    d.step("delete_public alpha", OperationRequest(op="delete_public", package_id=find(eng, "public", "alpha").package_id))
    # 8. 冲突路径：目标 Agent 自有目录不存在时应阻断（不自动建目录）
    d.step("bind alpha2 -> dsh（无自有目录，应阻断）", OperationRequest(op="bind", package_id=find(eng, "public", "alpha2").package_id, agent_id="dsh"), expect_exec=False)

    d.report()
    print(f"演练沙箱：{root}")
    if not args.keep:
        seed_sandbox(root, reset=True)
        print("已重置为干净种子沙箱")
    return 1 if d.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
