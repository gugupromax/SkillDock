"""本机管理模式。技能仅允许操作标准根目录下的一层入口，归档独立存放。"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

from . import hashing, paths
from .config import SANDBOX_AGENT_DIRS, project_skill_dir
from .filesystem import GuardError


class ManagementGuard:
    environment = "real"

    def __init__(self, cfg):
        self.cfg = cfg
        home = os.environ["USERPROFILE"]
        self.archive = paths.norm_path(os.path.join(os.environ["LOCALAPPDATA"], "SkillDock", "archive"))
        if not paths.same_path(home, cfg.home) or not paths.same_path(cfg.archive_dir, self.archive):
            raise GuardError("管理模式只允许当前用户及其专用归档目录")
        self.roots = set()
        self.protected = {".system", "plugins"}
        expected = os.path.join(home, ".agents", "skills")
        if paths.same_path(expected, cfg.public_library.path):
            self.roots.add(paths.canon(expected))
        for agent in cfg.agents:
            rel = SANDBOX_AGENT_DIRS.get(agent.id)
            if rel and paths.same_path(agent.skill_dir, os.path.join(home, rel)):
                self.roots.add(paths.canon(agent.skill_dir))
                self.protected.update(n.casefold() for n in agent.protected_subdirs)

    project_scope = None

    def _project_guard(self, created, originals, links, txn_id, restoring=False):
        import copy
        scoped = copy.copy(self)
        scoped.source_paths = {}
        deleting = created is None
        if deleting:
            if (not originals or not originals[0].get("source_id")
                    or len({i.get("source_id") for i in originals}) != 1
                    or len({paths.canon(i["original_path" if restoring else "path"]) for i in originals}) != len(originals)):
                raise GuardError("项目原件删除记录异常")
            scoped.source_scope = True
            project_id = root = None
        else:
            if not created or len(created) != len(originals):
                raise GuardError("项目迁移记录不完整")
            project_id, agent_id = created[0]["project_id"], created[0]["agent_id"]
            try:
                root = project_skill_dir(self.cfg, project_id, agent_id)
            except ValueError as exc:
                raise GuardError(str(exc)) from exc
            targets = {paths.canon(os.path.join(root, ".skilldock-" + txn_id))}

        def register(path, pid, link=False):
            project = self.cfg.project(pid)
            parent, name = os.path.split(path)
            if (not project or pid == project_id or name.startswith(".") or ":" in name
                    or name.endswith((" ", ".")) or name.casefold() in self.protected):
                raise GuardError("无效的项目来源或目标与来源相同")
            for entry, folder in project.resolved_entry_dirs():
                if paths.same_path(folder, parent):
                    try:
                        checked = project_skill_dir(self.cfg, pid, entry.agent_id)
                    except ValueError as exc:
                        raise GuardError(str(exc)) from exc
                    if not os.path.isdir(checked) or (root and paths.same_path(checked, root)):
                        raise GuardError("原项目入口不可用或与目标重叠")
                    scoped.source_paths[paths.canon(path)] = (pid, entry.agent_id, link)
                    return
            raise GuardError("原件不在登记的项目入口内")

        sources = {}
        for index, original in enumerate(originals):
            source = original["original_path"] if restoring else original["path"]
            name = os.path.basename(source)
            if not deleting:
                item = created[index]
                target = item["path"] if restoring else item["dst"]
                if (item["project_id"] != project_id or item["agent_id"] != agent_id
                        or not paths.same_path(target, os.path.join(root, name)) or paths.canon(target) in targets
                        or (restoring and (item["kind"] != "dir" or item.get("move_back_to")
                            or not item.get("digest") or item["digest"] != original.get("digest")))):
                    raise GuardError("迁移目标、原件或指纹不匹配")
                targets.add(paths.canon(target))
                targets.add(paths.canon(os.path.join(root, ".skilldock-" + txn_id + "-" + name)))
            if original.get("source_id"):
                pid = original["source_id"]
                register(source, pid)
                temp = os.path.join(os.path.dirname(source), ".skilldock-" + txn_id + "-" + name)
                scoped.source_paths[paths.canon(temp)] = scoped.source_paths[paths.canon(source)]
                sources[paths.canon(source)] = pid
            elif not paths.same_path(os.path.dirname(self.leaf(source)), self.cfg.public_library.path):
                raise GuardError("迁移来源必须是公共库或已登记项目")
        scoped.project_links = {}
        for ref in reversed(links):
            if sources.get(paths.canon(ref["target"])) != ref["source_id"]:
                raise GuardError("链接与原项目不匹配")
            link = ref["original_path"] if restoring else ref["path"]
            if paths.canon(link) in sources:
                raise GuardError("项目链接与其他入口重复")
            register(link, ref["source_id"], True)
            sources[paths.canon(link)] = ref["source_id"]
            scoped.project_links[paths.canon(link)] = paths.canon(ref["target"])
        if not deleting:
            scoped.project_scope = (project_id, agent_id, root, *targets)
        return scoped

    source_scope = False

    def _unbind_guard(self, ref, restoring=False):
        import copy
        scoped = copy.copy(self)
        scoped.source_scope = True
        scoped.source_paths = {}
        scoped.project_links = {}
        pid = ref["source_id"]
        project = self.cfg.project(pid)
        link = ref["original_path"] if restoring else ref["path"]
        target = ref["target"]
        current = link
        while True:
            key = paths.canon(current)
            parent, name = os.path.split(current)
            if (not project or key in scoped.source_paths or not name or name.startswith(".")
                    or name.casefold() in self.protected or name.endswith((" ", ".")) or ":" in name):
                raise GuardError("项目入口无效或存在循环链接")
            aid = next((e.agent_id for e, folder in project.resolved_entry_dirs()
                        if paths.same_path(folder, parent)), None)
            if not aid or not os.path.isdir(parent):
                raise GuardError("入口和目标必须在同一已登记项目的技能目录中")
            is_link = current == link or paths.is_reparse_point(current)
            scoped.source_paths[key] = (pid, aid, is_link)
            scoped.leaf(current)
            if not is_link:
                break
            dest = target if current == link else paths.read_link_target(current)
            if not dest or (current != link and paths.link_kind(current) != "junction"):
                raise GuardError("项目链接目标不可用")
            scoped.project_links[key] = paths.canon(dest)
            current = dest
        scoped.check_link_target(link, target)
        return scoped

    def _unbind_batch_guard(self, refs, restoring=False):
        if len({ref["source_id"] for ref in refs}) != 1:
            raise GuardError("批量解除仅限同一项目")
        keys = {paths.canon(ref["original_path"] if restoring else ref["path"]) for ref in refs}
        if len(keys) != len(refs) or any(paths.canon(ref["target"]) in keys for ref in refs):
            raise GuardError("解除入口重复或互相依赖")
        guards = [self._unbind_guard(ref, restoring) for ref in refs]
        scoped = guards[0]
        for other in guards[1:]:
            scoped.source_paths.update(other.source_paths)
            scoped.project_links.update(other.project_links)
        return scoped

    def for_plan(self, plan):
        if plan.op == "delete_owned" and any(s.action == "project_entity" for s in plan.steps):
            refs = [s.params for s in plan.steps if s.action == "project_link"]
            originals = [s.params for s in plan.steps if s.action == "project_entity"]
            expected = ["project_link"] * len(refs) + ["project_entity"] * len(originals) + ["write_manifest"]
            if [s.action for s in plan.steps] != expected:
                raise GuardError("项目删除计划异常")
            return self._project_guard(None, originals, refs, plan.txn_id)
        if plan.op == "unbind":
            refs = [s.params for s in plan.steps if s.action == "project_link"]
            if refs:
                if [s.action for s in plan.steps] != ["assert_link", "project_link"] * len(refs) + ["write_manifest"]:
                    raise GuardError("项目解除计划异常")
                return self._unbind_batch_guard(refs)
        if plan.op != "to_project":
            return self
        return self._project_guard([s.params for s in plan.steps if s.action == "rename"],
            [s.params for s in plan.steps if s.action in ("archive_entity", "project_entity")],
            [s.params for s in plan.steps if s.action == "project_link"], plan.txn_id)

    def for_restore(self, manifest, txn_id):
        if manifest.get("op") == "delete_owned" and any(i.get("source_id") for i in manifest["archived"]):
            items = manifest["archived"]
            links = [i for i in items if i["kind"] == "project_link"]
            originals = [i for i in items if i["kind"] == "entity"]
            if manifest["created"] or manifest["repointed"] or items != links + originals:
                raise GuardError("项目删除归档异常")
            return self._project_guard(None, originals, links, txn_id, True)
        if manifest.get("op") == "unbind" and any(i["kind"] == "project_link" for i in manifest["archived"]):
            if any(i["kind"] != "project_link" for i in manifest["archived"]) or manifest["created"] or manifest["repointed"]:
                raise GuardError("解除记录异常")
            return self._unbind_batch_guard(manifest["archived"], True)
        if manifest.get("op") != "to_project":
            return self
        if manifest["repointed"]:
            raise GuardError("项目迁移不应包含改指向记录")
        return self._project_guard(manifest["created"],
            [i for i in manifest["archived"] if i["kind"] == "entity"],
            [i for i in manifest["archived"] if i["kind"] == "project_link"], txn_id, True)

    def check_project_root(self):
        pid, aid, root = self.project_scope[:3]
        try:
            current = project_skill_dir(self.cfg, pid, aid)
        except ValueError as exc:
            raise GuardError(str(exc)) from exc
        if not paths.same_path(current, root):
            raise GuardError("项目路径已变化")
        return root

    def leaf(self, path):
        p = paths.norm_path(path)
        if (self.project_scope or self.source_scope) and paths.canon(p) in self.source_paths:
            pid, aid, link = self.source_paths[paths.canon(p)]
            try:
                root = project_skill_dir(self.cfg, pid, aid)
            except ValueError as exc:
                raise GuardError(str(exc)) from exc
            if not paths.same_path(root, os.path.dirname(p)) or (not link and paths.is_reparse_point(p)):
                raise GuardError("原项目目录或技能已被替换")
            return p
        if self.project_scope and paths.canon(p) in self.project_scope[3:]:
            self.check_project_root()
            if paths.is_reparse_point(p):
                raise GuardError("项目技能不能是链接")
            return p
        root, name = os.path.split(p)
        if (paths.canon(root) not in self.roots or not os.path.isdir(root)
                or not paths.same_path(paths.resolve_real(root), root)
                or paths.is_reparse_point(root) or name.startswith(".")
                or name.casefold() in self.protected or name.endswith((" ", ".")) or ":" in name):
            raise GuardError(f"仅允许管理公共库或客户端标准目录下的单个普通技能：{p}")
        if os.path.splitdrive(root)[0].casefold() != os.path.splitdrive(self.archive)[0].casefold():
            raise GuardError("技能与归档不在同一卷，无法安全移动")
        return p

    def check(self, path, *, follow_final=True):
        p = paths.norm_path(path)
        if paths.is_within(p, self.archive):
            # Archived junctions may themselves be moved, never traversed.
            parent = os.path.dirname(p)
            if not paths.same_path(paths.resolve_real(parent), parent):
                raise GuardError("归档路径经过链接，拒绝操作")
            if paths.is_reparse_point(p) and (follow_final or paths.same_path(p, self.archive)):
                raise GuardError("归档目录不能是链接")
            return p
        return self.leaf(p)

    def check_link_target(self, link, target):
        self.leaf(link)
        self.leaf(target)
        if (self.project_scope or self.source_scope) and self.project_links.get(paths.canon(link)) == paths.canon(target):
            current = paths.canon(target)
            while current in self.project_links:
                self.leaf(current)
                if (paths.link_kind(current) != "junction" or
                        paths.canon(paths.read_link_target(current) or "") != self.project_links[current]):
                    raise GuardError("项目中间链接已变化")
                current = self.project_links[current]
            target = self.leaf(current)
        if paths.is_reparse_point(target) or not os.path.isfile(os.path.join(target, "SKILL.md")):
            raise GuardError("链接必须指向已识别的技能原件")

    def snapshot(self, plan):
        if plan.op == "delete_owned" and not self.source_scope and any(s.action == "project_entity" for s in plan.steps):
            return self.for_plan(plan).snapshot(plan)
        if plan.op == "unbind" and not self.source_scope and any(s.action == "project_link" for s in plan.steps):
            return self.for_plan(plan).snapshot(plan)
        if plan.op == "to_project" and self.project_scope is None:
            return self.for_plan(plan).snapshot(plan)
        self.check(self.archive)
        base = os.path.join(self.archive, plan.txn_id)
        if paths.lexists(base):
            raise GuardError("操作记录已存在，请重新确认。")
        states = {}
        for step in plan.steps:
            for key, value in step.params.items():
                if key not in {"path","link","target","src","dst","staging","archive_path","a","b","old_target","new_target"}:
                    continue
                if paths.is_within(value, base, strict=True):
                    continue
                p = self.leaf(value)
                if p in states:
                    continue
                if not paths.lexists(p):
                    states[p] = None
                elif paths.is_reparse_point(p):
                    if paths.link_kind(p) != "junction" or not paths.read_link_target(p):
                        raise GuardError(f"不支持修改此类链接：{p}")
                    states[p] = ("junction", paths.canon(paths.read_link_target(p)))
                else:
                    if not os.path.isfile(os.path.join(p, "SKILL.md")):
                        raise GuardError(f"无法识别技能：{p}")
                    fp = hashing.fingerprint_package(p)
                    if fp.skipped_links and (plan.op in {"promote", "migrate", "to_project"} or (plan.op == "delete_owned" and self.source_scope)):
                        raise GuardError("包内含嵌套链接，不能安全迁移")
                    states[p] = (fp.digest, fp.skipped_links)
        return states

    def validate_restore(self, manifest, txn_id):
        if manifest.get("txn_id") != txn_id or manifest.get("environment") != "real":
            raise GuardError("归档与当前环境不匹配")
        base = os.path.join(self.archive, txn_id)
        from .scanner import scan_environment
        removed = {paths.canon(i["path"]) for i in manifest["created"] if i["kind"] == "junction"}
        removed.update(paths.canon(i["path"]) for i in manifest["repointed"])
        live = None
        for item in manifest["created"]:
            p = self.leaf(item["path"])
            if item["kind"] == "junction":
                self.leaf(item["target"])
                if paths.link_kind(p) != "junction" or not paths.same_path(paths.read_link_target(p) or "", item["target"]):
                    raise GuardError("链接已被替换")
            elif item["kind"] == "dir":
                if live is None:
                    live = scan_environment(self.cfg)
                for entry in live.entries.values():
                    if (entry.kind == "link" and entry.target and paths.same_path(entry.target, p)
                            and paths.canon(entry.path) not in removed):
                        raise GuardError(f"存在后来添加的链接，请先解除或恢复该操作：{entry.path}")
                if item.get("move_back_to"):
                    self.leaf(item["move_back_to"])
            else:
                raise GuardError("未知归档操作")
        for item in manifest["archived"]:
            self.leaf(item["original_path"])
            if item["kind"] == "project_link" and (self.project_scope or self.source_scope):
                self.leaf(item["target"])
                continue
            src = self.check(item["archive_path"], follow_final=False)
            if not paths.is_within(src, base, strict=True):
                raise GuardError("归档内容与所选记录不符")
            if item["kind"] == "entity":
                if paths.is_reparse_point(src) or hashing.hash_package(src) != item.get("digest"):
                    raise GuardError("归档原件已变化")
            elif item["kind"] != "link" or paths.link_kind(src) != "junction" or paths.read_link_target(src) != item["target"]:
                raise GuardError("归档链接已变化")
        for item in manifest["repointed"]:
            if paths.link_kind(self.leaf(item["path"])) != "junction":
                raise GuardError("原链接已变化")
            for key in ("path", "old_target", "new_target"):
                self.leaf(item[key])

    @contextmanager
    def exclusive(self):
        import msvcrt
        root = Path(self.check(self.archive))
        root.mkdir(parents=True, exist_ok=True)
        lock = self.check(root / ".operation.lock")
        with open(lock, "a+b") as stream:
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise GuardError("另一窗口正在修改技能，请稍后重试") from exc
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
