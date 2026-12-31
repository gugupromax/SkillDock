import unittest

from skilldock.categories import (classify, TEAM, DATA, UI, VIS, DOC, KNOW, DEV, OTHER)


class ClassificationTests(unittest.TestCase):
    def test_platform_tools(self):
        for name in ("aicard", "minutes", "event", "doc", "calendar"):
            self.assertEqual(classify("dingtalk-" + name, description="UI 设计、写作、视频会议"), (TEAM,))
        self.assertEqual(classify("alias", "DingTalk-AITable"), (TEAM, DATA))
        self.assertEqual(classify("dingtalk-wiki"), (TEAM, KNOW))

    def test_work_product(self):
        for key, expected in (("guanvis", VIS), ("frontend-design", UI),
                              ("office-local", DOC), ("douyin-interact-bridge-skill", DEV)):
            self.assertEqual(classify(key), (expected,))
        self.assertEqual(classify("x", description="根据 BI 仪表盘生成项目周报。包含数据核对和归档。"), (DOC,))
        self.assertEqual(classify("x", description="对 UI 项目做代码审查，不负责界面设计"), (DEV,))
        self.assertEqual(classify("x", description="SQL 数据集", purpose="制作仪表板"), (VIS,))
        self.assertEqual(classify("x", description="不支持 UI 设计"), (OTHER,))

    def test_secondary_requires_another_task(self):
        self.assertEqual(classify("x", description="数据分析并制作图表，同时撰写报告"), (DATA, VIS))
        self.assertEqual(classify("x", description="UI 设计与图表可视化"), (UI, VIS))
        self.assertEqual(classify("x", description="图表可视化与 UI 设计"), (VIS, UI))
        self.assertEqual(classify("x", description="撰写周报，引用数据分析结果和 UI 截图"), (DOC,))

    def test_dingtalk_suite_and_cli_are_distinct(self):
        from skilldock.categories import DWS_PRODUCTS, DWS, DWS_SUITE
        meta = {"metadata": {"requires": {"bins": ["dws"]}}}
        self.assertEqual(len(DWS_PRODUCTS), 16)
        for name in DWS_PRODUCTS:
            tags = classify(name, extra=meta)
            self.assertEqual(tags[0], TEAM)
            self.assertEqual(tags[-2:], (DWS, DWS_SUITE))
        self.assertEqual(classify("dingtalk-aitable", extra=meta), (TEAM, DATA, DWS, DWS_SUITE))
        self.assertEqual(classify("dingtalk-wiki", extra=meta), (TEAM, KNOW, DWS, DWS_SUITE))
        self.assertEqual(classify("dingtalk-unified", extra={"dws_cli_version": ">=1.0.24"}), (TEAM, DWS))
        self.assertEqual(classify("dingtalk-other", extra=meta), (TEAM, DWS))
        self.assertEqual(classify("dingtalk-other"), (TEAM,))
        self.assertEqual(classify("dingtalk-chat", extra={"metadata": "bad"}), (TEAM,))
