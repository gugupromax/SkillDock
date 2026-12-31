"""Local category overrides, one record per canonical skill directory."""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from .categories import CATEGORIES, OTHER


def parse_tags(text: str, choices=()) -> tuple[str, ...]:
    names = {tag.casefold(): tag for tag in (*CATEGORIES, *choices)}
    result = []
    for part in re.split(r"[,，、;；\n]+", text):
        tag = " ".join(part.split())
        if not tag:
            continue
        if len(tag) > 32 or tag == "全部分类":
            raise ValueError("单个标签最多 32 个字符，不能使用“全部分类”。")
        tag = names.setdefault(tag.casefold(), tag)
        if tag not in result:
            result.append(tag)
    return tuple(result)


class TagStore:
    def __init__(self, directory):
        self.file = Path(directory) / "skill-tags.sqlite3"

    def load(self):
        if not self.file.exists():
            return {}
        with closing(sqlite3.connect(self.file.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            result = {}
            for key, value in db.execute("SELECT path, labels FROM tags"):
                labels = json.loads(value)
                if not isinstance(labels, list) or not labels or not all(isinstance(v, str) and v for v in labels):
                    raise ValueError("标签格式错误")
                result[key] = tuple(labels)
            return result

    def save(self, changes, previous):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS tags(path TEXT PRIMARY KEY, labels TEXT NOT NULL)")
            for key, labels in changes.items():
                row = db.execute("SELECT labels FROM tags WHERE path=?", (key,)).fetchone()
                if (tuple(json.loads(row[0])) if row else None) != previous.get(key):
                    raise ValueError("其他窗口已修改标签，请按 F5 刷新后重试。")
                if labels is None:
                    db.execute("DELETE FROM tags WHERE path=?", (key,))
                else:
                    db.execute("INSERT OR REPLACE INTO tags VALUES(?,?)", (key, json.dumps(labels, ensure_ascii=False)))


def combine(current, tags, action):
    if action == "reset":
        return None
    if action == "add":
        labels = tuple(dict.fromkeys((*current, *tags)))
    elif action == "remove":
        labels = tuple(tag for tag in current if tag not in tags)
    elif action == "set":
        labels = tags
    else:
        raise ValueError("未知标签操作")
    return tuple(tag for tag in labels if tag != OTHER) or (OTHER,)
