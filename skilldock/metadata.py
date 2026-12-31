"""SKILL.md 只读解析、Codex 使用说明书引用解析、技能间文本关联。

安全约定：只按文本读取 SKILL.md 头部/正文，绝不执行其中任何指令或脚本。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from . import paths
from .domain.models import KnownUsage as GuideEntry

try:  # PyYAML 6.x 已安装；缺失时退回正则解析
    import yaml  # type: ignore
except Exception:  # pragma: no cover - 环境缺 yaml 时
    yaml = None  # type: ignore

HEAD_BYTES = 128 * 1024
PREVIEW_CHARS = 60000
REF_SCAN_CHARS = 32000


@dataclass
class SkillMeta:
    name: str = ""
    description: str = ""
    version: str = ""
    license: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    frontmatter_ok: bool = False
    error: str = ""
    raw_head: str = ""


def read_text_head(path: str, max_bytes: int) -> str:
    """只读读取文件头部文本（UTF-8，替换非法字节）。"""
    return _read_text_head(path, max_bytes)


def _read_text_head(path: str, max_bytes: int) -> str:
    try:
        with open(path, "rb") as fh:
            data = fh.read(max_bytes)
    except OSError:
        return ""
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8", errors="replace")


def _clean_scalar(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "；".join(_clean_scalar(v) for v in value if v is not None)
    if isinstance(value, dict):
        return "；".join(f"{k}: {_clean_scalar(v)}" for k, v in value.items())
    return str(value).strip()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(value)


def split_frontmatter(text: str) -> tuple[str | None, str]:
    """拆分 YAML frontmatter 与正文。返回 (yaml_text 或 None, body)。"""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return None, text
    for idx in range(1, min(len(lines), 2000)):
        if lines[idx].strip() in ("---", "..."):
            return "\n".join(lines[1:idx]), "\n".join(lines[idx + 1:])
    return None, text


def _fallback_parse(yaml_text: str) -> dict[str, Any]:
    """极简回退：只提取 name / description / version / license 的首行。"""
    out: dict[str, Any] = {}
    current_key = ""
    buf: list[str] = []

    def flush() -> None:
        nonlocal current_key, buf
        if current_key:
            out.setdefault(current_key, " ".join(x.strip() for x in buf if x.strip()))
        current_key, buf = "", []

    for line in yaml_text.split("\n"):
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m:
            flush()
            current_key = m.group(1)
            val = m.group(2).strip()
            if val and val not in (">", "|", ">-", "|-"):
                out[current_key] = val.strip("\"'")
                current_key = ""
            elif val:
                pass
            else:
                current_key = m.group(1)
        elif current_key and (line.startswith(" ") or line.startswith("\t")):
            buf.append(line)
        elif not line.strip():
            continue
        else:
            flush()
    flush()
    return out


def parse_skill_text(text: str) -> SkillMeta:
    yaml_text, _body = split_frontmatter(text)
    meta = SkillMeta(raw_head=text[:HEAD_BYTES])
    if yaml_text is None:
        meta.error = "未找到 YAML frontmatter"
        return meta
    data: dict[str, Any] = {}
    if yaml is not None:
        try:
            loaded = yaml.safe_load(yaml_text)
            if isinstance(loaded, dict):
                data = loaded
                meta.frontmatter_ok = True
            else:
                meta.error = "frontmatter 不是映射"
        except Exception as exc:  # YAML 语法错误：回退正则
            meta.error = f"YAML 解析失败，已回退文本解析：{exc}"
            data = _fallback_parse(yaml_text)
    else:  # pragma: no cover
        data = _fallback_parse(yaml_text)
        meta.frontmatter_ok = bool(data)
    meta.name = _clean_scalar(data.get("name", ""))
    meta.description = _clean_scalar(data.get("description", ""))
    meta.version = _clean_scalar(data.get("version", ""))
    meta.license = _clean_scalar(data.get("license", ""))
    known = {"name", "description", "version", "license"}
    meta.extra = {str(k): _json_safe(v) for k, v in data.items() if k not in known}
    return meta


def read_skill_meta(skill_md_path: str) -> SkillMeta:
    text = _read_text_head(skill_md_path, HEAD_BYTES)
    return parse_skill_text(text)


def read_skill_preview(skill_md_path: str, max_chars: int = PREVIEW_CHARS) -> tuple[str, bool]:
    """只读预览 SKILL.md；返回 (文本, 是否截断)。"""
    text = _read_text_head(skill_md_path, max_chars * 4)
    truncated = len(text) > max_chars
    return (text[:max_chars], truncated)


# ---------------------------------------------------------------------------
# Codex 技能使用说明书（已知用途与引用；不是安装状态真值）
# ---------------------------------------------------------------------------

def _split_md_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    # 允许单元格内出现转义竖线
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def parse_codex_guide(path: str) -> dict[str, GuideEntry]:
    """解析 codex-skills-guide.md 中的四列表格：技能 | 可见端 | 适合做什么 | 示例。"""
    result: dict[str, GuideEntry] = {}
    if not path or not os.path.isfile(path):
        return result
    text = _read_text_head(path, 1024 * 1024)
    section = ""
    lines = text.replace("\r\n", "\n").split("\n")
    in_table = False
    cols = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            section = stripped[3:].strip()
            in_table = False
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = _split_md_row(stripped)
            if not in_table:
                # 表头行
                in_table = True
                cols = len(cells)
                continue
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            if cols != 4 or len(cells) != 4:
                continue
            raw_skill = cells[0]
            m = re.search(r"`([^`]+)`", raw_skill)
            skill = (m.group(1) if m else raw_skill).strip()
            if not skill or skill == "技能":
                continue
            entry = GuideEntry(
                skill=skill,
                section=section,
                ends=cells[1],
                suitable=cells[2],
                example=cells[3],
                source=path,
            )
            result.setdefault(skill.casefold(), entry)
        else:
            in_table = False
    return result


def find_guide_usage(guide: dict[str, GuideEntry], name: str, declared_name: str = "") -> GuideEntry | None:
    for candidate in (name, declared_name):
        if candidate and candidate.casefold() in guide:
            return guide[candidate.casefold()]
    return None


# ---------------------------------------------------------------------------
# 技能间文本关联（仅文本提及 / frontmatter 声明，不代表运行依赖真值）
# ---------------------------------------------------------------------------

DECLARED_DEP_KEYS = ("dependencies", "requires", "related_skills", "subskills", "depends_on")


def _name_pattern(names, min_len: int = 1) -> re.Pattern | None:
    """把已知技能名编译成带边界的正则：长名优先，避免短名吞掉长名。"""
    keys = sorted((k for k in names if len(k) >= min_len), key=len, reverse=True)
    if not keys:
        return None
    return re.compile(r"(?<![A-Za-z0-9_-])(?:" + "|".join(map(re.escape, keys))
                      + r")(?![A-Za-z0-9_-])", re.IGNORECASE)


def reference_pattern(names: dict[str, str]) -> re.Pattern | None:
    return _name_pattern(names, 3)


def detect_references(
    self_name: str,
    text: str,
    known_names: dict[str, str],
    extra: dict[str, Any] | None = None,
    limit: int = 15,
    pattern: re.Pattern | None = None,
) -> list[dict[str, Any]]:
    """在 SKILL.md 文本中查找其他技能名的提及，并读取 frontmatter 声明字段。

    known_names: {casefold 名称: 显示名称}
    """
    refs: dict[str, dict[str, Any]] = {}
    self_key = self_name.casefold()
    if extra:
        declared = _name_pattern(known_names)
        for key in DECLARED_DEP_KEYS:
            val = extra.get(key)
            if not val:
                continue
            items = val if isinstance(val, (list, tuple)) else [val]
            for item in items:
                s = _clean_scalar(item)
                if not declared or not s:
                    continue
                # 按完整词元匹配：hyperframes-cli 不能被当成 hyperframes。
                for match in declared.finditer(s):
                    known_key = match.group().casefold()
                    if known_key == self_key or known_key not in known_names:
                        continue
                    display = known_names[known_key]
                    ref = refs.setdefault(display, {"skill": display, "kind": "declared", "detail": f"frontmatter `{key}` 声明"})
                    if ref["kind"] != "declared":
                        ref["kind"] = "declared"
    body = text[:REF_SCAN_CHARS]
    pattern = pattern or reference_pattern(known_names)
    if pattern:
        from collections import Counter
        counts = Counter(m.group().casefold() for m in pattern.finditer(body))
        for key, count in counts.items():
            if key != self_key and key in known_names:
                display = known_names[key]
                refs.setdefault(display, {"skill": display, "kind": "mention",
                                          "detail": f"SKILL.md 文本提及 {count} 次"})
    ordered = sorted(refs.values(), key=lambda r: (0 if r["kind"] == "declared" else 1, r["skill"].casefold()))
    return ordered[:limit]
