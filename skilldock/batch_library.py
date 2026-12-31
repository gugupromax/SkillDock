"""Batch public-library migration, reassignment and return to the previous layout."""
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
import json
import uuid

from . import hashing, paths
from .config import data_root
from .filesystem import GuardError
from .library import LibraryGuard, LibraryTransaction, location, registry, read_json
from .sources import plain, skill_name, inspect_package


@dataclass(frozen=True)
class BatchItem:
    name: str
    version: str
    digest: str
    size: int
    count: int
    before: tuple
    after: tuple
    prior: str


@dataclass(frozen=True)
class BatchPlan:
    mode: str
    items: tuple
    root: Path
    public: Path
    batch: str

    @property
    def backup(self):
        return self.root / "archive" / self.batch

    def summary(self, labels):
        rows = [f"{len(self.items)} 个技能，{sum(i.count for i in self.items)} 个文件，"
                f"{sum(i.size for i in self.items)/1048576:.1f} MiB"]
        if self.mode == "move":
            rows.extend([f"从 {self.public} 移到 {self.root / 'skills'}", f"先备份并校验  {self.backup}",
                         "公共目录将不再提供这些技能。未登记的客户端和外部链接可能受影响。",
                         "本次只做本地备份。原有备份脚本如只扫描旧目录，请将新原件库纳入后续备份。"])
        elif self.mode == "restore":
            rows.append(f"恢复到 {self.public}，撤销本批之后的分配，保留备份。")
        else:
            rows.append("只调整所选技能的客户端链接，原件留在独立原件库。")
        rows.append("客户端链接数量（操作前 → 操作后）")
        for aid, label in labels.items():
            before = sum(aid in it.before for it in self.items)
            after = sum(aid in it.after for it in self.items)
            if before or after:
                rows.append(f"{label}    {before} → {after}")
        rows.append("逐项分配")
        for item in self.items:
            dest = "、".join(labels[a] for a in item.after) or "无链接"
            rows.append(f"{item.name}    →    {dest}")
        return "\n".join(rows)


class BatchLibrary:
    def __init__(self, library):
        self.lib = library
        self.engine = library.engine
        self.cfg = library.cfg
        self.public = Path(self.cfg.public_library.path)
        self.root = library.root
        self.labels = library.destinations()
        if library.project or self.engine.guard is None:
            raise GuardError("请在可管理的全局原件库操作")
        if not paths.same_path(self.public, Path(self.cfg.home) / ".agents" / "skills"):
            raise GuardError("公共目录不符合当前用户的标准路径")
        if not self.cfg.is_sandbox and not paths.same_path(data_root(), self.cfg.data_dir):
            raise GuardError("用户数据目录不匹配")
        if not paths.same_path(location(self.cfg), self.root):
            raise GuardError("请使用当前独立原件库")

    def initial(self, names, mode):
        records = self.lib.records()
        result = {}
        for name in names:
            skill_name(name)
            if mode == "move":
                source = self.public / name
                result[name] = {a.id for a in self.cfg.agents if a.id in self.labels and
                                (a.native_public or paths.same_path(paths.resolve_real(Path(a.skill_dir) / name), source))}
            else:
                result[name] = set(records[name]["agents"])
        return result

    def groups(self):
        groups = {}
        for name, record in self.lib.records().items():
            if record.get("batch"):
                groups.setdefault(record["batch"], []).append(name)
        return groups

    def restore_plan(self, batch):
        if not batch or uuid.UUID(batch).hex != batch:
            raise ValueError("无效的迁移编号")
        original = read_json(self.root / "archive" / batch / "layout.json", {})
        if not original or set(original) != set(self.groups().get(batch, [])):
            raise GuardError("迁移记录不完整，无法整批恢复")
        return self.plan("restore", {n: i["agents"] for n, i in original.items()}, batch)

    def plan(self, mode, choices, batch=None):
        if mode not in ("move", "assign", "restore") or not choices:
            raise ValueError("请先选择技能")
        if mode == "restore" and not batch:
            raise ValueError("请选择整批恢复记录")
        if mode != "assign" and self.public.drive.lower() != self.root.drive.lower():
            raise GuardError("迁移与恢复需要同一磁盘，以便原子移动和回滚。")
        if not paths.same_path(location(self.cfg), self.root):
            raise GuardError("原件库位置发生变化，请重新打开")
        if len(set(n.casefold() for n in choices)) != len(choices):
            raise GuardError("存在同名选择")
        batch = batch or uuid.uuid4().hex
        if uuid.UUID(batch).hex != batch:
            raise GuardError("迁移编号无效")
        backup = plain(self.root / "archive" / batch)
        if mode == "move" and paths.lexists(backup):
            raise GuardError("备份位置已存在")
        scan = self.engine.scan_snapshot()
        records = self.lib.records()
        items = []
        for name, agents in sorted(choices.items()):
            skill_name(name)
            if set(agents) - self.labels.keys():
                raise GuardError(f"{name} 包含不支持的客户端")
            public = plain(self.public / name)
            managed = plain(self.root / "skills" / name)
            source = public if mode == "move" else managed
            record = records.get(name)
            if mode == "move":
                if record or paths.lexists(managed):
                    raise GuardError(f"独立原件库已有 {name}，不会覆盖")
            elif not record or paths.lexists(public):
                raise GuardError(f"{name} 未入库或公共目录同名位置已占用")
            meta, fp = inspect_package(source, local_library=True)
            if meta.name != name:
                raise GuardError(f"{name} 目录与技能声明名不一致，需单独核对")
            if mode == "restore":
                if (record.get("batch") != batch or record.get("migration_digest") != fp.digest or
                        inspect_package(backup / name, local_library=True)[1].digest != fp.digest):
                    raise GuardError(f"{name} 原件或备份已变更，不能自动恢复")
            before = set()
            known = set()
            for aid in self.labels:
                endpoint = self.lib.endpoint(aid, name)
                if not paths.lexists(endpoint):
                    continue
                if (paths.link_kind(endpoint) == "junction" and
                        paths.same_path(paths.read_link_target(endpoint) or "", source)):
                    before.add(aid)
                    known.add(paths.canon(endpoint))
                elif aid in agents or (record and aid in record["agents"]):
                    raise GuardError(f"同名入口被占用，不会覆盖 {endpoint}")
            if record and set(record["agents"]) != before:
                raise GuardError(f"{name} 的链接与登记不符，请先单独核对")
            if mode != "assign":
                for e in scan.entries.values():
                    if e.kind == "link" and e.target and paths.canon(e.path) not in known:
                        if paths.is_within(paths.resolve_real(e.target), source):
                            raise GuardError(f"存在其他关联链接，请先单独处理 {e.path}")
            items.append(BatchItem(name, meta.version, fp.digest, fp.total_bytes, fp.file_count,
                                   tuple(sorted(before)), tuple(sorted(set(agents))), json.dumps(record, sort_keys=True)))
        return BatchPlan(mode, tuple(items), self.root, self.public, batch)

    def apply(self, plan):
        guard = self.engine.guard
        if not guard:
            raise GuardError("当前只读")
        with (guard.exclusive() if self.engine.managing else nullcontext()):
            choices = {i.name: i.after for i in plan.items}
            fresh = (self.restore_plan(plan.batch) if plan.mode == "restore" else
                     self.plan(plan.mode, choices, plan.batch))
            if plan != fresh:
                raise GuardError("技能或分配已变更，请重新确认")
            self._commit(plan)

    def _commit(self, plan):
        token = uuid.uuid4().hex
        lib = self.lib
        reg = self.root / "registry.json"
        layout = plan.backup / "layout.json"
        data = registry(self.root)
        skills = data["skills"]
        allowed = [plan.backup, plan.backup.parent, plan.backup.parent / token]
        for file in [reg, layout, lib.pointer]:
            allowed += [file, file.with_name(file.name + "." + token)]
        for item in plan.items:
            allowed.extend([self.public / item.name, self.root / "skills" / item.name, plan.backup / item.name])
            allowed.extend(lib.endpoint(a, item.name) for a in set(item.before + item.after))
        for path in list(allowed):
            for parent in path.parents:
                allowed.append(parent)
                if parent.exists():
                    break
        guard = LibraryGuard(self.engine.guard, allowed)
        txn = LibraryTransaction(guard, str(plan.backup.parent), token)
        backup_actions = []
        try:
            if plan.mode == "move":
                txn.ensure_dir(plan.backup)
                checkpoint = len(txn.undo_stack)
                for item in plan.items:
                    dest = plan.backup / item.name
                    hashing.copy_tree_plain(guard.check(self.public / item.name), guard.check(dest))
                    txn._push_undo("清理本批备份", lambda d=dest: hashing.remove_tree(d))
                    if inspect_package(dest, local_library=True)[1].digest != item.digest:
                        raise GuardError(f"备份校验失败 {item.name}")
                txn.save(layout, {i.name: {"agents": list(i.before), "digest": i.digest} for i in plan.items})
                # Retain the verified backup if undoing a later step fails.
                backup_actions = txn.undo_stack[checkpoint:]
                del txn.undo_stack[checkpoint:]
            for item in plan.items:
                public, managed = self.public / item.name, self.root / "skills" / item.name
                source = public if plan.mode == "move" else managed
                target = public if plan.mode == "restore" else managed
                keep = set(item.before) & set(item.after) if plan.mode == "assign" else set()
                for aid in item.before:
                    if aid not in keep:
                        txn.detach(lib.endpoint(aid, item.name), source)
                if source != target:
                    txn.rename(str(source), str(target))
                if inspect_package(target, local_library=True)[1].digest != item.digest:
                    raise GuardError(f"{item.name} 的内容已变化")
                for aid in item.after:
                    if aid in keep:
                        continue
                    path = lib.endpoint(aid, item.name)
                    txn.create_junction(str(path), str(target))
                    if not paths.same_path(paths.resolve_real(path), target) or not (path / "SKILL.md").is_file():
                        raise GuardError(f"链接校验失败 {path}")
                if plan.mode == "restore":
                    del skills[item.name]
                else:
                    if plan.mode == "move":
                        skills[item.name] = dict(origin=str(public), batch=plan.batch, migration_digest=item.digest)
                    skills[item.name].update(agents=list(item.after), digest=item.digest, version=item.version)
            txn.save(reg, data)
            if plan.mode == "move":
                txn.save(lib.pointer, {**read_json(lib.pointer, {}), "root": str(self.root)})
            txn.commit()
        except Exception as exc:
            _, errors = txn.rollback()
            if not errors and backup_actions:
                txn.undo_stack.extend(backup_actions)
                _, errors = txn.rollback()
            if errors:
                raise GuardError(f"{exc}，部分步骤未能撤销 {errors}") from exc
            raise
