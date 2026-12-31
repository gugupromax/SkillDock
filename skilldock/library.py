"""SkillDock independent storage. No package code is executed."""
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
import json
import os
import uuid

from . import paths, hashing
from .config import project_skill_dir, SANDBOX_AGENT_DIRS
from .filesystem import GuardError, Transaction
from .sources import plain, inspect_package, skill_name


def read_json(file, default):
    plain(file)
    if not file.exists():
        return default
    value = json.loads(file.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"配置格式异常 {file}")
    return value


def default_library(cfg):
    return Path(cfg.sim_root or cfg.home) / "SkillDockLibrary"


def location(cfg, project="", custom=""):
    if project:
        proj = cfg.project(project)
        if not proj or not Path(proj.root).is_dir() or paths.same_path(proj.root, cfg.home):
            raise ValueError("请先登记并检查项目目录")
        root = Path(proj.root) / ".skilldock" / "library"
    else:
        saved = read_json(Path(cfg.data_dir) / "library-path.json", {})
        root = Path(custom or saved.get("root") or default_library(cfg))
    plain(root)
    if not project and any(paths.is_within(root, Path(p.root) / ".skilldock") for p in cfg.projects):
        raise ValueError("请勿将全局原件库存放在项目配置目录")
    blocked = [cfg.public_library.path, cfg.archive_dir, cfg.data_dir, *(a.skill_dir for a in cfg.agents)]
    blocked.extend(path for proj in cfg.projects for _, path in proj.resolved_entry_dirs())
    if (not root.name or (cfg.is_sandbox and not paths.is_within(root, cfg.sim_root, strict=True))
            or any(paths.is_within(root, p) or paths.is_within(p, root) for p in blocked)
            or any(n.casefold() in {".agents", ".codex", ".dsh", ".workbuddy", ".gemini", ".claude", ".git"}
                   for n in root.parts)):
        raise ValueError("原件库必须独立于客户端技能目录、归档和配置目录")
    return root


def registry(root):
    file = root / "registry.json"
    if root.exists() and not file.exists() and any(root.iterdir()):
        raise ValueError("请选择空文件夹或现有的 SkillDock 原件库")
    records = read_json(file, {"format": "SkillDockLibrary/1", "skills": {}})
    if records.get("format") != "SkillDockLibrary/1" or not isinstance(records.get("skills"), dict):
        raise ValueError("原件库登记文件无效")
    for name, record in records["skills"].items():
        skill_name(name)
        if not isinstance(record, dict) or not isinstance(record.get("agents"), list):
            raise ValueError("技能登记信息不完整")
    return records


def catalog(cfg):
    result = {}
    for pid in [""] + [p.id for p in cfg.projects]:
        try:
            root = location(cfg, pid)
            for name in registry(root)["skills"]:
                path = plain(root / "skills" / name)
                if plain(path / "SKILL.md").is_file():
                    result[paths.canon(path)] = (path, pid)
        except (OSError, ValueError, TypeError):
            continue
    return result


@dataclass(frozen=True)
class InstallPlan:
    root: Path
    source: Path
    origin: str
    project: str
    name: str
    version: str
    description: str
    digest: str
    count: int
    size: int
    agents: tuple
    add: tuple
    remove: tuple
    adopt: str
    existing: bool
    previous: str

    @property
    def target(self):
        return self.root / "skills" / self.name

    def summary(self):
        lines = [f"{self.name}   {self.version}", self.description[:180],
                 f"{self.count} 个文件 · {self.size:,} 字节", f"原件  {self.target}"]
        if self.adopt:
            lines.append(f"将备份独立原件，并在原位置建立链接  {self.source}")
        for link in self.add:
            lines.append(f"建立链接  {link}")
        for link in self.remove:
            lines.append(f"解除链接  {link}")
        if not self.agents:
            lines.append("仅保留库内原件，不分配客户端。")
        if self.project and "codex" in self.agents:
            lines.append("项目 .agents/skills 是共享入口，其他支持它的客户端也可能读取。")
        return "\n".join(lines)


class LibraryGuard:
    """Transaction capability for the exact paths of one validated installation."""
    environment = "library"

    def __init__(self, parent, allowed):
        self.parent = parent
        self.allowed = {paths.canon(p) for p in allowed}

    def check(self, path, *, follow_final=True):
        p = Path(path)
        if paths.canon(p) not in self.allowed:
            raise GuardError(f"超出安装范围 {p}")
        if self.parent.environment == "sandbox":
            self.parent.check(str(p), follow_final=follow_final)
        plain(p if follow_final else p.parent)
        return str(p)

    def check_link_target(self, link, target):
        self.check(link, follow_final=False)
        self.check(target)
        if not plain(Path(target) / "SKILL.md").is_file():
            raise GuardError("找不到技能原件")


class LibraryTransaction(Transaction):
    def ensure_dir(self, path):
        p = Path(self.guard.check(path))
        if not p.exists():
            if not p.parent.exists():
                self.ensure_dir(p.parent)
            p.mkdir()
            self.created_dirs.append(str(p))
        if not p.is_dir():
            raise GuardError(f"目录被占用 {p}")
        return str(p)

    def save(self, file, value):
        file = Path(self.guard.check(file))
        self.ensure_dir(file.parent)
        old = file.read_bytes() if file.exists() else None
        temp = file.with_name(file.name + "." + self.txn_id)
        self.guard.check(temp)
        with temp.open("xb") as stream:
            self._push_undo("清理登记暂存", lambda: temp.unlink(missing_ok=True))
            stream.write(json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))
        os.replace(temp, file)
        self._push_undo("恢复原登记", lambda: file.unlink() if old is None else file.write_bytes(old))

    def detach(self, link, target):
        self.guard.check(link, follow_final=False)
        if paths.link_kind(link) != "junction" or not paths.same_path(paths.read_link_target(link) or "", target):
            raise GuardError(f"链接发生变化 {link}")
        paths.remove_link(link)
        self._push_undo("恢复链接", lambda: paths.create_junction(link, target))


class Library:
    def __init__(self, engine, project="", custom=""):
        self.engine = engine
        self.cfg = engine.cfg
        self.project = project
        self.root = location(self.cfg, project, custom)
        self.pointer = Path(self.cfg.data_dir) / "library-path.json"

    def records(self):
        return registry(self.root)["skills"]

    def candidates(self, ignored=False):
        hidden = read_json(self.pointer, {}).get("ignored", [])
        return {f"{p.name}  ·  {p.owner_label}": p for p in self.engine.scan.packages.values()
                if p.origin == "agent" and not p.protected and p.owner_id in self.destinations()
                and (paths.canon(p.canonical_path) in hidden) == ignored}

    def ignore(self, package, ignored):
        if not self.engine.guard or self.project:
            raise GuardError("请重新选择客户端独立原件")
        with (self.engine.guard.exclusive() if self.engine.managing else nullcontext()):
            if package not in self.candidates(not ignored).values():
                raise GuardError("请重新选择客户端独立原件")
            if self.cfg.is_sandbox:
                self.engine.guard.check(str(self.pointer), follow_final=False)
            else:
                from .config import data_root
                if not paths.same_path(self.pointer.parent, data_root()):
                    raise GuardError("偏好路径无效")
            settings = read_json(self.pointer, {})
            values = set(settings.get("ignored", []))
            (values.add if ignored else values.discard)(paths.canon(package.canonical_path))
            settings["ignored"] = sorted(values)
            token = uuid.uuid4().hex
            root = self.pointer.parent
            guard = LibraryGuard(self.engine.guard, [root, root / token, self.pointer,
                                  self.pointer.with_name(self.pointer.name + "." + token)])
            txn = LibraryTransaction(guard, str(root), token)
            try:
                txn.save(self.pointer, settings)
                txn.commit()
            except Exception:
                txn.rollback()
                raise

    def restore_independent(self, name):
        """Return a verified adopted client original, retaining the library copy as backup."""
        guard = self.engine.guard
        if guard is None or self.project:
            raise GuardError("当前无法恢复客户端原件")
        with (guard.exclusive() if self.engine.managing else nullcontext()):
            data = registry(self.root)
            record = data["skills"][skill_name(name)]
            aid = record.get("adopted")
            if not aid or set(record["agents"]) - {aid}:
                raise ValueError("请先取消其他客户端的分配并保存，再恢复独立原件。")
            dest = self.endpoint(aid, name)
            saved = plain(Path(record["backup"]))
            if (saved.name != name or not paths.same_path(saved.parent.parent, self.root / "archive")
                    or len(saved.parent.name) != 32 or not all(c in "0123456789abcdef" for c in saved.parent.name)):
                raise GuardError("原件备份路径不符")
            target = plain(self.root / "skills" / name)
            if any(inspect_package(p)[1].digest != record.get("original_digest") for p in (saved, target)):
                raise GuardError("技能或备份已被修改，未覆盖任何文件")
            scan = self.engine.scan_snapshot()
            for e in scan.entries.values():
                if e.kind == "link" and e.target and paths.same_path(e.target, target) and not paths.same_path(e.path, dest):
                    raise GuardError(f"请先处理关联链接 {e.path}")
            token = uuid.uuid4().hex
            archive = self.root / "archive"
            retained = archive / token / name
            file = self.root / "registry.json"
            allowed = [dest, dest.parent, target, saved, retained, retained.parent, archive, file,
                       file.with_name(file.name + "." + token), self.root]
            txn = LibraryTransaction(LibraryGuard(guard, allowed), str(archive), token)
            try:
                if paths.lexists(dest):
                    txn.detach(dest, target)
                txn.rename(str(saved), str(dest))
                txn.rename(str(target), str(retained))
                del data["skills"][name]
                txn.save(file, data)
                txn.commit()
            except Exception as exc:
                _, errors = txn.rollback()
                if errors:
                    raise GuardError(str(errors)) from exc
                raise
            return retained

    def prepare(self, mode, source, subdir, agents, adopt):
        from .sources import source_folder
        from contextlib import ExitStack
        stack = ExitStack()
        try:
            existing = mode == "assign"
            if existing:
                folder = self.root / "skills" / skill_name(source)
            else:
                folder = stack.enter_context(source_folder(source, subdir))
            plan = self.plan(folder, source, agents, adopt, existing)
            return stack, plan
        except Exception:
            stack.close()
            raise

    def destinations(self):
        if self.project:
            return {e.agent_id: e.label for e in self.cfg.project(self.project).entry_dirs}
        return {a.id: a.name for a in self.cfg.agents if a.id in SANDBOX_AGENT_DIRS and not a.needs_verification}

    def endpoint(self, aid, name):
        if aid not in self.destinations():
            raise ValueError(f"不支持或尚未确认的客户端 {aid}")
        if self.project:
            folder = Path(project_skill_dir(self.cfg, self.project, aid))
        else:
            folder = Path(self.cfg.agent(aid).skill_dir)
            if not paths.same_path(folder, Path(self.cfg.home) / SANDBOX_AGENT_DIRS[aid]):
                raise GuardError("客户端目录与标准路径不符")
        plain(folder)
        if folder.exists() and not folder.is_dir():
            raise GuardError(f"客户端路径被占用 {folder}")
        return folder / name

    def plan(self, folder, origin, agents=(), adopt="", existing=False):
        if self.engine.guard is None:
            raise GuardError("当前为只读模式")
        if not self.cfg.is_sandbox:
            from .config import data_root
            if not paths.same_path(self.cfg.data_dir, data_root()):
                raise GuardError("安装配置路径不符合当前用户目录")
        source = Path(folder)
        if any(paths.is_within(source, Path(a.skill_dir) / sub)
               for a in self.cfg.agents for sub in a.protected_subdirs):
            raise GuardError("系统内置技能不能导入")
        meta, fp = inspect_package(source, local_library=existing)
        name = meta.name
        target = plain(self.root / "skills" / name)
        if self.project and not existing:
            proj = self.cfg.project(self.project)
            if any(paths.lexists(Path(folder) / name) for _, folder in proj.resolved_entry_dirs()):
                raise ValueError("项目中已有同名技能，未修改任何入口。")
        if not self.project:
            active = location(self.cfg)
            if not paths.same_path(active, self.root) and registry(active)["skills"]:
                raise ValueError("已有技能入库，不能直接切换原件库。")
        current = self.records()
        rec = current.get(name)
        agents = tuple(sorted(set(agents)))
        if existing:
            if not rec or not paths.same_path(source, target) or adopt:
                raise ValueError("请选择已登记的库内技能")
            origin = rec["origin"]
            if any(aid not in self.destinations() for aid in rec["agents"]):
                raise ValueError("原有分配包含当前不可用的客户端，未修改。")
        else:
            if rec or paths.lexists(target) or any(n.casefold() == name.casefold() for n in current):
                raise ValueError("库中已有同名技能，请从「已安装」调整分配。")
            if paths.is_within(self.root, source) or paths.is_within(source, self.root):
                raise ValueError("来源与原件库重叠")
            if not self.project and paths.lexists(Path(self.cfg.public_library.path) / name):
                raise ValueError("自动发现目录已有同名技能。为避免重复加载，未安装。")
        if not existing and not adopt:
            for client in self.cfg.agents:
                if paths.same_path(Path(client.skill_dir) / name, source):
                    raise ValueError("客户端自有原件请用「纳入管理」导入。")
        if adopt:
            if self.project or adopt not in agents or not paths.same_path(self.endpoint(adopt, name), source):
                raise ValueError("只能纳入所选客户端的同名独立原件，并保留该客户端入口。")
            if source.drive.lower() != self.root.drive.lower():
                raise ValueError("纳入管理需要同盘原件库，以便安全备份。")
            scan = self.engine.scan_snapshot()
            pkg = next((p for p in scan.packages.values() if paths.same_path(p.canonical_path, source)), None)
            if not pkg or pkg.protected or pkg.origin != "agent" or any(
                    e.kind == "link" for e in scan.entries_for_package(pkg.id)):
                raise ValueError("请选择没有关联链接的客户端独立原件。")
        add, remove = [], []
        old = set(rec["agents"]) if rec else set()
        for aid in sorted(old | set(agents)):
            path = self.endpoint(aid, name)
            if paths.lexists(path) and aid != adopt:
                if (paths.link_kind(path) != "junction" or aid not in old or
                        not paths.same_path(paths.read_link_target(path) or "", target)):
                    raise ValueError(f"同名入口已存在或已改变，不会覆盖 {path}")
                if aid not in agents:
                    remove.append(path)
            elif aid in agents:
                add.append(path)
        return InstallPlan(self.root, source, origin, self.project, name, meta.version, meta.description,
                           fp.digest, fp.file_count, fp.total_bytes, agents, tuple(add), tuple(remove),
                           adopt, existing, json.dumps(rec, sort_keys=True))

    def apply(self, plan):
        guard = self.engine.guard
        if guard is None:
            raise GuardError("当前为只读模式")
        with (guard.exclusive() if self.engine.managing else nullcontext()):
            fresh = self.plan(plan.source, plan.origin, plan.agents, plan.adopt, plan.existing)
            if fresh != plan:
                raise GuardError("来源或入口已变化，请重新确认")
            self._commit(plan)

    def _commit(self, p):
        token = uuid.uuid4().hex
        stage = p.root / "staging" / token
        archive = p.root / "archive" / token
        backup = archive / p.name
        registry_path = p.root / "registry.json"
        allowed = [p.target, stage, backup, *p.add, *p.remove]
        for file in [registry_path, self.pointer]:
            allowed.extend([file, file.with_name(file.name + "." + token)])
        for path in list(allowed):
            parent = path.parent
            while True:
                allowed.append(parent)
                if parent.exists() or parent == parent.parent:
                    break
                parent = parent.parent
        allowed.extend([archive, archive.parent])
        guard = LibraryGuard(self.engine.guard, allowed)
        txn = LibraryTransaction(guard, str(archive.parent), token)
        data = registry(p.root)
        record = data["skills"].setdefault(p.name, {})
        try:
            if not p.existing:
                txn.ensure_dir(stage.parent)
                hashing.copy_tree_plain(str(p.source), guard.check(stage))
                txn._push_undo("移除安装暂存", lambda: hashing.remove_tree(stage))
                if inspect_package(stage)[1].digest != p.digest:
                    raise GuardError("安装内容校验失败")
                txn.rename(str(stage), str(p.target))
            if p.adopt:
                txn.rename(str(p.source), str(backup))
                if inspect_package(backup)[1].digest != p.digest:
                    raise GuardError("原件在安装时发生变化")
                record.update(backup=str(backup), adopted=p.adopt, original_digest=p.digest)
            for path in p.remove:
                txn.detach(path, p.target)
            for path in p.add:
                txn.create_junction(str(path), str(p.target))
                if not paths.same_path(paths.resolve_real(path), p.target) or not (path / "SKILL.md").is_file():
                    raise GuardError(f"链接校验失败 {path}")
            record.update(origin=p.origin, version=p.version, digest=p.digest, agents=list(p.agents))
            txn.save(registry_path, data)
            if not p.project:
                txn.save(self.pointer, {**read_json(self.pointer, {}), "root": str(p.root)})
            txn.commit()
        except Exception as exc:
            _, errors = txn.rollback()
            if errors:
                raise GuardError(f"{exc}；{'；'.join(errors)}") from exc
            raise
