"""Offline overrides, alias identity, persistence and concurrent edits."""
from pathlib import Path

from skilldock.engine import Engine
from skilldock.tags import parse_tags
from .helpers import SandboxFixture


class TagTests(SandboxFixture):
    def setUp(self):
        super().setUp()
        self.public_skill("guanvis")
        self.public_skill("frontend-design")
        self.bind_link("workbuddy", "guanvis")
        self.agent_skill("antigravity", "guanvis")
        self.eng = self.engine()
        self.ids = [r.package_id for r in self.eng.rows("public")]

    def test_shared_links_separate_copies_and_restart(self):
        before = self.snapshot()
        self.assertFalse(self.eng.tag_store.file.exists())
        row = next(r for r in self.eng.rows("public") if r.name == "guanvis")
        self.eng.edit_tags([row.package_id], "set", "常用，观远 BI,常用")
        self.eng.refresh()
        fresh = Engine(self.cfg)
        self.assertEqual(fresh.rows("agent:workbuddy")[0].categories, ("常用", "观远 BI"))
        self.assertNotIn("常用", fresh.rows("agent:antigravity")[0].categories)
        self.assertEqual(len(fresh.filter_rows(fresh.rows("overview"), "观远 BI")), 1)
        self.assertEqual(before, self.snapshot())
        fresh.edit_tags([row.package_id], "reset")
        self.assertEqual(Engine(self.cfg).rows("agent:workbuddy")[0].categories, row.categories)

    def test_batch_preserves_existing_categories_and_resets(self):
        before = [r.categories for r in self.eng.rows("public")]
        self.eng.edit_tags(self.ids, "add", "待研究,公司专用")
        self.eng.edit_tags(self.ids, "remove", "待研究")
        self.assertEqual([r.categories for r in self.eng.rows("public")], [(*v, "公司专用") for v in before])
        self.eng.edit_tags(self.ids, "reset")
        self.assertEqual([r.categories for r in self.eng.rows("public")], before)
        self.assertNotIn("公司专用", self.eng.tag_choices)

    def test_stale_batch_is_atomic(self):
        other = Engine(self.cfg)
        self.eng.edit_tags([self.ids[1]], "set", "保留")
        with self.assertRaises(ValueError):
            other.edit_tags(self.ids, "add", "冲突")
        fresh = Engine(self.cfg)
        self.assertFalse(fresh.manual_tags(self.ids[0]))
        self.assertTrue(fresh.manual_tags(self.ids[1]))
        self.assertNotIn("冲突", fresh.tag_choices)

    def test_validation_and_bad_file(self):
        self.assertEqual(parse_tags("ui 设计；UI 设计、 BI,bi "), ("UI 设计", "BI"))
        for text in ("，;", "全部分类", "a" * 33):
            with self.assertRaises(ValueError):
                self.eng.edit_tags(self.ids, "set", text)
        file = self.eng.tag_store.file
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(b"corrupt")
        self.eng.refresh()
        self.assertTrue(self.eng.tag_error)
        with self.assertRaises(ValueError):
            self.eng.edit_tags(self.ids, "reset")
        self.assertEqual(file.read_bytes(), b"corrupt")
