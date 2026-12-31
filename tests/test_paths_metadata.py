"""路径工具与 SKILL.md / 使用说明书解析测试。"""
from __future__ import annotations

import ntpath
import os
import tempfile
import unittest

from skilldock import hashing, paths
from skilldock.metadata import (
    detect_references,
    parse_codex_guide,
    parse_skill_text,
    read_skill_preview,
    split_frontmatter,
)


class PathTests(unittest.TestCase):
    def test_strip_extended_prefix(self) -> None:
        base = ntpath.join("C:\\", "Users", "Test" + "User", "a")
        raw = "\\\\?\\" + base
        self.assertEqual(paths.strip_extended_prefix(raw), base)
        self.assertEqual(paths.strip_extended_prefix("\\\\?\\UNC\\server\\share\\a"), "\\\\server\\share\\a")
        self.assertEqual(paths.strip_extended_prefix(base), base)

    def test_norm_and_case_insensitive_compare(self) -> None:
        u = "Test" + "User"
        root = ntpath.join("C:\\", "Users", u)
        a = paths.norm_path(ntpath.join(root, ".agents", "skills", "alpha", "..", "alpha"))
        b = paths.norm_path(ntpath.join(root.lower(), ".AGENTS", "skills", "ALPHA"))
        self.assertTrue(paths.same_path(a, b))
        self.assertTrue(paths.is_within(ntpath.join(root, "x", "y"), root.lower()))
        self.assertFalse(paths.is_within(root + "2", root))
        self.assertFalse(paths.is_within(root, root, strict=True))

    def test_junction_detection_and_readlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            target = os.path.join(td, "target")
            os.makedirs(target)
            link = os.path.join(td, "link")
            paths.create_junction(link, target)
            self.assertEqual(paths.link_kind(link), "junction")
            self.assertEqual(paths.canon(paths.read_link_target(link) or ""), paths.canon(target))
            # 删除链接不删目标
            paths.remove_link(link)
            self.assertFalse(paths.lexists(link))
            self.assertTrue(os.path.isdir(target))

    def test_remove_link_refuses_plain_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = os.path.join(td, "plain")
            os.makedirs(d)
            with self.assertRaises(ValueError):
                paths.remove_link(d)
            self.assertTrue(os.path.isdir(d))


class SkillMetaTests(unittest.TestCase):
    def test_multiline_yaml_and_crlf(self) -> None:
        text = "---\r\nname: demo\r\ndescription: >\r\n  第一行描述\r\n  第二行描述\r\nversion: 2.0.0\r\n---\r\n# 正文\r\n"
        meta = parse_skill_text(text)
        self.assertTrue(meta.frontmatter_ok)
        self.assertEqual(meta.name, "demo")
        self.assertIn("第一行描述", meta.description)
        self.assertIn("第二行描述", meta.description)
        self.assertEqual(meta.version, "2.0.0")

    def test_invalid_yaml_falls_back(self) -> None:
        text = "---\nname: broken\ndescription: 回退描述: 带冒号: 未加引号\n  bad: [unclosed\n---\nbody\n"
        meta = parse_skill_text(text)
        # YAML 解析失败时回退文本解析，仍能拿到 name / description
        self.assertEqual(meta.name, "broken")
        self.assertTrue(meta.description)
        self.assertTrue(meta.error or meta.frontmatter_ok)

    def test_missing_frontmatter(self) -> None:
        meta = parse_skill_text("# 只有正文\n没有 frontmatter\n")
        self.assertFalse(meta.frontmatter_ok)
        self.assertIn("frontmatter", meta.error)
        self.assertEqual(meta.name, "")

    def test_split_frontmatter_bom(self) -> None:
        yaml_text, body = split_frontmatter("\ufeff---\nname: x\n---\nbody\n")
        self.assertEqual(yaml_text, "name: x")
        self.assertEqual(body, "body\n")

    def test_preview_truncates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "SKILL.md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("x" * 500)
            text, truncated = read_skill_preview(p, max_chars=100)
            self.assertEqual(len(text), 100)
            self.assertTrue(truncated)


class GuideTests(unittest.TestCase):
    def test_parse_codex_guide_tables(self) -> None:
        md = """# 说明书

## 界面与图形

| 技能 | 可见端 | 适合做什么 | 示例 |
| --- | --- | --- | --- |
| `impeccable` | 两端 | 评审、简化和打磨已有界面 | 用 distill 精简筛选区。 |
| `visualize:visualize` | 两端 | 做交互图解 | 做一个模拟器。 |

## 核对范围

| 本次核对 | 结果 |
| --- | --- |
| 桌面 | 98 个 |
"""
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "guide.md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(md)
            guide = parse_codex_guide(p)
            self.assertIn("impeccable", guide)
            self.assertEqual(guide["impeccable"].section, "界面与图形")
            self.assertEqual(guide["impeccable"].ends, "两端")
            self.assertIn("评审", guide["impeccable"].suitable)
            self.assertIn("visualize:visualize", guide)
            self.assertNotIn("本次核对", guide)

    def test_guide_missing_returns_empty(self) -> None:
        self.assertEqual(parse_codex_guide(r"C:\definitely\missing\guide.md"), {})


class ReferenceTests(unittest.TestCase):
    def test_detect_mentions_and_declared(self) -> None:
        names = {"alpha": "alpha", "beta-tool": "beta-tool", "gamma": "gamma"}
        text = "Use alpha and ALPHA, also beta-tool; not alphabet or my-gamma-x."
        refs = detect_references("gamma", text, names, {"dependencies": ["beta-tool"]})
        by = {r["skill"]: r for r in refs}
        self.assertEqual(by["beta-tool"]["kind"], "declared")
        self.assertEqual(by["alpha"]["kind"], "mention")
        self.assertNotIn("gamma", by)
        self.assertIn("2", by["alpha"]["detail"])


class HashTests(unittest.TestCase):
    def test_fingerprint_changes_with_content_and_includes_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "pkg")
            os.makedirs(os.path.join(p, "scripts"))
            with open(os.path.join(p, "SKILL.md"), "w", encoding="utf-8") as fh:
                fh.write("a")
            with open(os.path.join(p, "scripts", "run.py"), "w", encoding="utf-8") as fh:
                fh.write("print(1)")
            fp1 = hashing.fingerprint_package(p)
            os.makedirs(os.path.join(p, "__pycache__"))
            with open(os.path.join(p, "__pycache__", "x.pyc"), "w", encoding="utf-8") as fh:
                fh.write("cache")
            fp2 = hashing.fingerprint_package(p)
            self.assertNotEqual(fp1.digest, fp2.digest)
            with open(os.path.join(p, "scripts", "run.py"), "w", encoding="utf-8") as fh:
                fh.write("print(2)")
            fp3 = hashing.fingerprint_package(p)
            self.assertNotEqual(fp2.digest, fp3.digest)

    def test_hash_does_not_follow_nested_junction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pkg = os.path.join(td, "pkg")
            os.makedirs(pkg)
            with open(os.path.join(pkg, "SKILL.md"), "w", encoding="utf-8") as fh:
                fh.write("a")
            outside = os.path.join(td, "outside")
            os.makedirs(outside)
            with open(os.path.join(outside, "big.txt"), "w", encoding="utf-8") as fh:
                fh.write("outside")
            paths.create_junction(os.path.join(pkg, "linked"), outside)
            fp = hashing.fingerprint_package(pkg)
            self.assertEqual(fp.file_count, 1)
            self.assertEqual(fp.skipped_links, ("linked",))
            # 复制时显式拒绝包含嵌套链接的包
            with self.assertRaises(hashing.UnsafeTreeError):
                hashing.copy_tree_plain(pkg, os.path.join(td, "copy"))
            # 清理链接后再清理目录
            paths.remove_link(os.path.join(pkg, "linked"))


if __name__ == "__main__":
    unittest.main()
