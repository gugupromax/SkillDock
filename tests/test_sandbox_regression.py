"""模拟沙箱全流程回归：用带真实 Windows Junction 的种子沙箱跑完整操作链并校验不变量。

每个用例都在系统临时目录内重新生成种子沙箱（`sandbox.seed_sandbox`），不读写任何真实技能目录。
校验的三类不变量：
1. 结果正确：操作后链接/Junction、公共原件、Agent 原件状态符合预期，哈希一致；
2. 无副作用残留：除种子自带的 `broken-demo` 断链外不产生新的断链，不产生越界链接；
3. 可回滚：恢复事务后目录快照（路径 / 类型 / 链接目标 / 内容 SHA256）与操作前逐项相同。
"""
from __future__ import annotations

import hashlib
import os
import tempfile
import unittest

from skilldock import hashing, paths
from skilldock.config import load_config
from skilldock.domain.models import OperationRequest
from skilldock.engine import Engine
from skilldock.sandbox import seed_sandbox


def snapshot_tree(root: str) -> dict[str, tuple]:
    """不跟随链接的目录快照：相对路径 -> (类型, 内容哈希 / 链接目标)。"""
    base = paths.norm_path(root)
    result: dict[str, tuple] = {}

    def walk(cur: str) -> None:
        try:
            with os.scandir(cur) as it:
                entries = sorted(it, key=lambda e: e.name.casefold())
        except OSError:
            return
        for entry in entries:
            full = paths.norm_path(entry.path)
            rel = os.path.relpath(full, base).replace(os.sep, "/")
            lk = paths.link_kind(full)
            if lk is not None:
                result[rel] = (lk, paths.read_link_target(full) or "")
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                is_dir = False
            if is_dir:
                result[rel] = ("dir",)
                walk(full)
            else:
                with open(full, "rb") as fh:
                    result[rel] = ("file", hashlib.sha256(fh.read()).hexdigest())

    walk(base)
    return result


def dangling_links(root: str) -> list[str]:
    """列出 root 下的断链与越界链接（不跟随链接）。"""
    base = paths.norm_path(root)
    bad: list[str] = []
    for dp, dns, _fns in os.walk(base, topdown=True, followlinks=False):
        for d in list(dns):
            full = os.path.join(dp, d)
            if paths.link_kind(full) is not None:
                dns.remove(d)
                target = paths.read_link_target(full)
                if not target or not os.path.isdir(target) or not paths.is_within(target, base):
                    bad.append(full)
    return sorted(bad)


def diff_snapshots(before: dict[str, tuple], after: dict[str, tuple]) -> list[str]:
    keys = sorted(set(before) | set(after))
    return [k for k in keys if before.get(k) != after.get(k)]


class SeededSandboxDrillTests(unittest.TestCase):
    """真实种子沙箱（真实 Junction）上的完整操作演练。"""

    def setUp(self) -> None:
        self.root = paths.norm_path(tempfile.mkdtemp(prefix="skilldock-drill-"))
        self.addCleanup(self._cleanup)
        info = seed_sandbox(self.root, reset=True)
        self.home = info["home"]
        self.public = info["public"]
        self.cfg = load_config(sim_root=self.root)
        self.eng = Engine(self.cfg)

    def _cleanup(self) -> None:
        try:
            hashing.remove_tree(self.root)
        except OSError:
            pass

    # ---- 辅助 ----
    def row(self, scope: str, name: str, kind: str | None = None):
        for r in self.eng.rows(scope):
            if r.name == name and (kind is None or r.kind == kind):
                return r
        raise AssertionError(f"未找到行 scope={scope} name={name} kind={kind}")

    def run_op(self, req: OperationRequest, label: str):
        plan = self.eng.plan(req)
        self.assertTrue(plan.executable, f"{label} 预演应可执行，实际冲突：{[(c.code, c.severity, c.message) for c in plan.conflicts]}")
        result = self.eng.execute(plan)
        self.assertEqual(result.status, "committed", f"{label} 执行失败：{result.errors}")
        return result

    def restore_op(self, txn_id: str, label: str):
        result = self.eng.restore(txn_id)
        self.assertEqual(result.status, "committed", f"{label} 恢复失败：{result.errors}")
        return result

    def assert_only_seeded_broken(self) -> None:
        """种子自带一条 broken-demo 断链；除此之外不允许出现新的断链/越界链接。"""
        bad = dangling_links(self.home)
        self.assertEqual(len(bad), 1, f"断链/越界链接异常：{bad}")
        self.assertTrue(bad[0].endswith("broken-demo"), f"断链应为种子 broken-demo：{bad}")
        self.assertEqual(self.eng.scan.stats["broken_links"], 1)

    def assert_restored(self, txn_id: str, before: dict[str, tuple], label: str) -> None:
        self.restore_op(txn_id, label)
        after = snapshot_tree(self.home)
        diff = diff_snapshots(before, after)
        self.assertEqual(diff, [], f"{label} 恢复后快照不一致：{diff[:10]}")

    # ---- 1. 种子基线 ----
    def test_seed_baseline(self) -> None:
        stats = self.eng.scan.stats
        self.assertEqual(stats["public_packages"], 5)
        self.assertEqual(stats["broken_links"], 1)
        self.assert_only_seeded_broken()
        # 公共库 alpha 在 workbuddy / antigravity 各有真实 Junction
        wb = self.cfg.agent("workbuddy").skill_dir or ""
        self.assertTrue(paths.link_kind(os.path.join(wb, "alpha")) in ("junction", "symlink"))
        self.assertEqual(paths.canon(paths.read_link_target(os.path.join(wb, "alpha")) or ""), paths.canon(os.path.join(self.public, "alpha")))
        # 真实扫描无异常告警的硬失败
        self.assertEqual(self.eng.scan.stats.get("unknown_entries", 0), 0)

    # ---- 2. bind：执行后校验，回滚回到操作前快照；再 bind + unbind 也回到同一快照 ----
    def test_bind_then_unbind_restores_exact_snapshot(self) -> None:
        before = snapshot_tree(self.home)
        before_fp = hashing.fingerprint_package(os.path.join(self.public, "alpha2"))
        row = self.row("public", "alpha2")
        res = self.run_op(OperationRequest(op="bind", package_id=row.package_id, agent_id="workbuddy"), "bind alpha2")
        link = os.path.join(self.cfg.agent("workbuddy").skill_dir or "", "alpha2")
        self.assertEqual(paths.link_kind(link), "junction")
        self.assertEqual(paths.canon(paths.read_link_target(link) or ""), paths.canon(os.path.join(self.public, "alpha2")))
        self.assertEqual(hashing.fingerprint_package(paths.read_link_target(link) or "").digest, before_fp.digest)
        self.assert_only_seeded_broken()

        # 回滚 bind：新建的链接被移除，公共原件与其余目录不变
        self.assert_restored(res.txn_id, before, "restore bind alpha2")
        self.assertFalse(paths.lexists(link), "回滚 bind 后链接应消失")
        self.assertEqual(hashing.fingerprint_package(os.path.join(self.public, "alpha2")).digest, before_fp.digest, "回滚不得删除公共原件")
        self.assert_only_seeded_broken()

        # 再 bind 一次然后 unbind：只移除链接，不删目标，结果应与初始快照完全一致
        self.run_op(OperationRequest(op="bind", package_id=row.package_id, agent_id="workbuddy"), "bind alpha2 again")
        new_row = self.row("agent:workbuddy", "alpha2")
        self.run_op(OperationRequest(op="unbind", entry_id=new_row.entry_id), "unbind alpha2")
        self.assertFalse(paths.lexists(link), "解除入口后链接应消失")
        self.assertEqual(hashing.fingerprint_package(os.path.join(self.public, "alpha2")).digest, before_fp.digest, "解除入口不得删除公共原件")
        self.assertEqual(diff_snapshots(before, snapshot_tree(self.home)), [], "bind+unbind 后目录应回到初始状态")
        self.assert_only_seeded_broken()

    # ---- 3. 断链解除可回滚 ----
    def test_unbind_broken_link_then_restore(self) -> None:
        before = snapshot_tree(self.home)
        row = self.row("agent:workbuddy", "broken-demo")
        res = self.run_op(OperationRequest(op="unbind", entry_id=row.entry_id), "unbind broken-demo")
        self.assertEqual(self.eng.scan.stats["broken_links"], 0)
        self.assert_restored(res.txn_id, before, "restore broken-demo")
        self.assert_only_seeded_broken()

    # ---- 4. 删除公共原件：清理全部链接/原生引用，可回滚 ----
    def test_delete_public_cleans_every_reference_and_restores(self) -> None:
        before = snapshot_tree(self.home)
        row = self.row("public", "alpha")
        plan = self.eng.plan(OperationRequest(op="delete_public", package_id=row.package_id))
        self.assertTrue(plan.executable, f"delete_public alpha 应可执行：{[(c.code, c.message) for c in plan.conflicts]}")
        # 预演必须列出受影响的入口（workbuddy / antigravity 的链接 + 原生发现）
        self.assertTrue(plan.affected_entries, "预演必须列出受影响的入口")
        res = self.eng.execute(plan)
        self.assertEqual(res.status, "committed", res.errors)

        self.assertFalse(os.path.exists(os.path.join(self.public, "alpha")))
        for scope in ("overview", "public", "agent:workbuddy", "agent:antigravity"):
            leftover = [r for r in self.eng.rows(scope) if r.name == "alpha" and r.kind == "link"]
            self.assertEqual(leftover, [], f"{scope} 仍残留指向已删公共原件的链接行：{[(r.name, r.kind) for r in leftover]}")
        self.assertTrue(all(r.name != "alpha" for r in self.eng.rows("public")))
        self.assert_only_seeded_broken()

        self.assert_restored(res.txn_id, before, "restore delete_public alpha")
        self.assert_only_seeded_broken()
        restored = self.row("public", "alpha")
        self.assertEqual(hashing.fingerprint_package(restored.path).digest, hashing.fingerprint_package(os.path.join(self.public, "alpha")).digest)

    # ---- 5. promote：复制 + 哈希校验 + 回填链接，可回滚 ----
    def test_promote_copies_verifies_backfills_and_restores(self) -> None:
        own_dir = os.path.join(self.cfg.agent("codex").skill_dir or "", "own-tool")
        before = snapshot_tree(self.home)
        fp_before = hashing.fingerprint_package(own_dir).digest
        row = self.row("agent:codex", "own-tool")
        res = self.run_op(OperationRequest(op="promote", entry_id=row.entry_id), "promote own-tool")

        public_copy = os.path.join(self.public, "own-tool")
        self.assertTrue(os.path.isdir(public_copy))
        self.assertEqual(hashing.fingerprint_package(public_copy).digest, fp_before, "提升后公共原件内容应与原 Agent 原件一致")
        self.assertEqual(paths.link_kind(own_dir), "junction", "原 Agent 目录应回填为指向公共库的 Junction")
        self.assertEqual(paths.canon(paths.read_link_target(own_dir) or ""), paths.canon(public_copy))
        resolved = paths.read_link_target(own_dir) or ""
        self.assertEqual(hashing.fingerprint_package(resolved).digest, fp_before, "通过回填链接读到的内容不应变化")
        self.assert_only_seeded_broken()

        self.assert_restored(res.txn_id, before, "restore promote own-tool")
        self.assertEqual(paths.link_kind(own_dir), None, "恢复后原目录应回到独立原件")
        self.assertFalse(os.path.exists(public_copy))
        self.assert_only_seeded_broken()

    # ---- 6. share / migrate 共享与迁移 ----
    def test_share_keeps_source_and_migrate_moves(self) -> None:
        src_dir = os.path.join(self.cfg.agent("antigravity").skill_dir or "", "video-studio")
        before = snapshot_tree(self.home)
        fp = hashing.fingerprint_package(src_dir).digest
        row = self.row("agent:antigravity", "video-studio")

        share_res = self.run_op(OperationRequest(op="share", entry_id=row.entry_id, agent_id="workbuddy", mode="share"), "share video-studio")
        wb_link = os.path.join(self.cfg.agent("workbuddy").skill_dir or "", "video-studio")
        self.assertEqual(paths.link_kind(wb_link), "junction", "共享应在目标 Agent 建 Junction")
        self.assertEqual(hashing.fingerprint_package(paths.read_link_target(wb_link) or "").digest, fp)
        self.assertEqual(hashing.fingerprint_package(src_dir).digest, fp, "共享后源原件内容不变")
        self.assertEqual(paths.link_kind(src_dir), None, "共享不移动源原件")
        self.assert_only_seeded_broken()

        # 目标已存在指向同一原件的链接时，migrate 应给出阻塞冲突（已共享无需迁移）
        blocked = self.eng.plan(OperationRequest(op="migrate", entry_id=row.entry_id, agent_id="workbuddy", mode="migrate"))
        self.assertFalse(blocked.executable, "目标已有指向该原件的共享链接时 migrate 必须阻断")
        self.assertIn("already_shared", [c.code for c in blocked.conflicts])

        # 恢复共享后回到操作前快照
        self.assert_restored(share_res.txn_id, before, "restore share")
        self.assertEqual(paths.link_kind(wb_link), None, "恢复共享后目标位置应干净")
        self.assert_only_seeded_broken()

        # 迁移：原件移到目标 Agent，源位置回填为指向原件的链接
        row = self.row("agent:antigravity", "video-studio")
        mig = self.run_op(OperationRequest(op="migrate", entry_id=row.entry_id, agent_id="workbuddy", mode="migrate"), "migrate video-studio")
        self.assertEqual(paths.link_kind(src_dir), "junction", "迁移后源位置应回填为指向目标原件的链接")
        self.assertTrue(os.path.isdir(wb_link) and paths.link_kind(wb_link) is None, "迁移后目标应为实体目录")
        self.assertEqual(hashing.fingerprint_package(wb_link).digest, fp, "迁移后内容一致")
        self.assert_only_seeded_broken()
        self.assert_restored(mig.txn_id, before, "restore migrate")

    # ---- 7. 删除 Agent 独立原件可回滚 ----
    def test_delete_owned_then_restore(self) -> None:
        own_dir = os.path.join(self.cfg.agent("codex").skill_dir or "", "own-tool")
        before = snapshot_tree(self.home)
        fp = hashing.fingerprint_package(own_dir).digest
        row = self.row("agent:codex", "own-tool")
        res = self.run_op(OperationRequest(op="delete_owned", entry_id=row.entry_id), "delete_owned own-tool")
        self.assertFalse(os.path.exists(own_dir))
        self.assert_only_seeded_broken()
        self.assert_restored(res.txn_id, before, "restore delete_owned own-tool")
        self.assertEqual(hashing.fingerprint_package(own_dir).digest, fp)

    # ---- 8. 归档记录状态随恢复更新 ----
    def test_archive_status_flows(self) -> None:
        row = self.row("agent:workbuddy", "broken-demo")
        res = self.run_op(OperationRequest(op="unbind", entry_id=row.entry_id), "unbind broken-demo")
        rec = [r for r in self.eng.archive_records() if r.txn_id == res.txn_id]
        self.assertEqual(len(rec), 1)
        self.assertEqual(rec[0].status, "committed")
        self.restore_op(res.txn_id, "restore broken-demo")
        rec = [r for r in self.eng.archive_records() if r.txn_id == res.txn_id]
        self.assertEqual(rec[0].status, "restored")
        self.assertTrue(rec[0].restored_at)

    # ---- 9. 真实环境在整个演练期间未被写入 ----
    def test_real_environment_untouched_by_drill(self) -> None:
        real = load_config()

        def listing() -> dict[str, tuple]:
            out: dict[str, tuple] = {}
            roots = [real.public_library.path] + [a.skill_dir for a in real.agents if a.skill_dir]
            for root in roots:
                try:
                    entries = sorted(os.listdir(root))
                except OSError:
                    out[root] = ()
                    continue
                items = []
                for name in entries:
                    full = os.path.join(root, name)
                    items.append((name, paths.link_kind(full), paths.read_link_target(full)))
                out[root] = tuple(items)
            return out

        before = listing()
        # 在沙箱里跑一轮会产生写入的操作
        row = self.row("public", "beta")
        res = self.run_op(OperationRequest(op="bind", package_id=row.package_id, agent_id="doubao"), "bind beta -> doubao")
        self.restore_op(res.txn_id, "restore bind beta")
        after = listing()
        self.assertEqual(before, after, "演练期间真实技能目录列表发生了变化：只读保护被破坏")


if __name__ == "__main__":
    unittest.main()
