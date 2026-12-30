"""测试辅助：全部在系统临时目录内构建隔离模拟环境，绝不触碰真实技能目录。"""
from __future__ import annotations

import hashlib
import os
import tempfile
import unittest

from skilldock import hashing, paths
from skilldock.config import SANDBOX_AGENT_DIRS, SANDBOX_GUIDE_REL, AppConfig, load_config
from skilldock.engine import Engine
from skilldock.sandbox import GUIDE_TEMPLATE

SKILL_MD = """---
name: {name}
description: {description}
version: 1.0.0
---

# {name}

{body}
"""


class SandboxFixture(unittest.TestCase):
    """每个测试独立的临时沙箱根（系统临时目录，非项目、非真实用户目录）。"""

    def setUp(self) -> None:
        self.root = paths.norm_path(tempfile.mkdtemp(prefix="skilldock-test-"))
        self.addCleanup(self._cleanup)
        self.home = os.path.join(self.root, "home")
        self.public = os.path.join(self.home, ".agents", "skills")
        os.makedirs(self.public, exist_ok=True)
        self.cfg: AppConfig = load_config(sim_root=self.root)
        self._engine: Engine | None = None

    def _cleanup(self) -> None:
        # 用我们自己的 remove_tree：先移除 Junction/断链，不依赖 shutil.rmtree
        try:
            hashing.remove_tree(self.root)
        except OSError:
            pass

    # ---- 构建辅助 ----
    def make_skill(self, path: str, name: str | None = None, description: str = "测试技能", body: str = "", files: dict[str, str] | None = None) -> str:
        name = name or os.path.basename(path)
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "SKILL.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(SKILL_MD.format(name=name, description=description, body=body))
        for rel, content in (files or {}).items():
            full = os.path.join(path, *rel.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
        return path

    def public_skill(self, name: str, description: str = "公共测试技能", body: str = "", files: dict[str, str] | None = None) -> str:
        return self.make_skill(os.path.join(self.public, name), name=name, description=description, body=body, files=files)

    def agent_dir(self, agent_id: str) -> str:
        rel = SANDBOX_AGENT_DIRS[agent_id]
        d = os.path.join(self.home, *rel.split("/"))
        os.makedirs(d, exist_ok=True)
        return d

    def agent_skill(self, agent_id: str, name: str, description: str = "Agent 自有技能", files: dict[str, str] | None = None) -> str:
        d = self.agent_dir(agent_id)
        return self.make_skill(os.path.join(d, name), name=name, description=description, files=files)

    def junction(self, link: str, target: str) -> None:
        os.makedirs(os.path.dirname(link), exist_ok=True)
        paths.create_junction(link, target)

    def bind_link(self, agent_id: str, name: str) -> str:
        d = self.agent_dir(agent_id)
        link = os.path.join(d, name)
        self.junction(link, os.path.join(self.public, name))
        return link

    def broken_link(self, agent_id: str, name: str) -> str:
        target = self.public_skill(name, description="即将断链的目标")
        d = self.agent_dir(agent_id)
        link = os.path.join(d, name)
        self.junction(link, target)
        hashing.remove_tree(target)
        return link

    def project_skill(self, project_id: str, name: str, *, link_workbuddy: bool = True) -> tuple[str, str]:
        proj = self.cfg.project(project_id)
        assert proj is not None
        agents_dir = os.path.join(proj.root, ".agents", "skills")
        wb_dir = os.path.join(proj.root, ".workbuddy", "skills")
        entity = self.make_skill(os.path.join(agents_dir, name), name=name, description="项目技能")
        link = os.path.join(wb_dir, name)
        if link_workbuddy:
            self.junction(link, entity)
        return entity, link

    def write_guide(self, text: str = GUIDE_TEMPLATE) -> None:
        with open(os.path.join(self.home, SANDBOX_GUIDE_REL), "w", encoding="utf-8") as fh:
            fh.write(text)

    # ---- Engine ----
    def engine(self) -> Engine:
        if self._engine is None:
            self._engine = Engine(self.cfg)
        return self._engine

    # ---- 断言辅助 ----
    def row(self, scope: str, name: str, kind: str | None = None):
        eng = self.engine()
        for r in eng.rows(scope):
            if r.name == name and (kind is None or r.kind == kind):
                return r
        raise AssertionError(f"未找到行：scope={scope} name={name} kind={kind}；现有：{[(r.name, r.kind) for r in eng.rows(scope)]}")

    def snapshot(self, root: str | None = None) -> dict[str, tuple]:
        """对目录树做不跟随链接的快照：相对路径 -> (类型, 内容哈希/目标)。"""
        base = paths.norm_path(root or self.home)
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
                    result[rel] = ("link", paths.read_link_target(full) or "")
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
                        digest = hashlib.sha256(fh.read()).hexdigest()
                    result[rel] = ("file", digest)

        walk(base)
        return result


def assert_no_dangling_links(test: unittest.TestCase, root: str) -> None:
    """断言 root 下不存在断链或指向 root 之外的链接。"""
    base = paths.norm_path(root)
    for dp, dns, fns in os.walk(base, topdown=True, followlinks=False):
        # 不进入链接目录
        for d in list(dns):
            full = os.path.join(dp, d)
            if paths.link_kind(full) is not None:
                dns.remove(d)
                target = paths.read_link_target(full)
                test.assertTrue(target and os.path.isdir(target), f"发现断链：{full} -> {target}")
                test.assertTrue(paths.is_within(target, base), f"链接越界：{full} -> {target}")
