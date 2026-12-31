"""Local, display-only skill tags. Never write tags into SKILL.md."""
from __future__ import annotations

import re

DATA, UI, VIS, DEV = "数据分析", "UI 设计", "图表可视化", "开发测试"
DOC, MEDIA, TEAM, KNOW, AUTOMATION, TOOL = "文档写作", "影音图像", "协同办公", "知识管理", "自动化", "技能工具"
LIFE, OTHER = "生活助手", "未分类"
CATEGORIES = (DATA, UI, VIS, DEV, DOC, MEDIA, TEAM, KNOW, AUTOMATION, TOOL, LIFE, OTHER)

# First label is the default display category. Extra labels remain searchable.
_GROUPS = {
    (DATA,): "guancli guands guanetl guanmetric",
    (UI,): "frontend-design impeccable",
    (VIS,): "diagram-design guanvis",
    (DOC,): "humanizer doc-coauthoring markitdown-skill office-local",
    (MEDIA,): "imagegen hyperframes hyperframes-cli hyperframes-registry media-use reverse-any-video style-sampling",
    (AUTOMATION,): "browser-skill",
    # These skills support independent analysis or knowledge management tasks.
    # Other DingTalk skills inherit TEAM, including cards, documents and transcripts.
    (TEAM, DATA): "dingtalk-aitable",
    (TEAM, KNOW): "dingtalk-wiki",
    (DEV,): "review-agent systematic-debugging verification-loop openai-docs douyin-interact-bridge-skill",
    (KNOW,): "icm-architect deep-agents-memory proactive-self-improving-agent",
    (TOOL,): "skill-creator skill-installer local-skills-ops create-statusline match-settings-to-the-task dsh-expert-teams",
}
KNOWN = {name: labels for labels, names in _GROUPS.items() for name in names.split()}
DWS = "钉钉 CLI"
DWS_SUITE = "钉钉官方套件"
# Product names in dws-skills.zip, separate from integrations that also use dws.
DWS_PRODUCTS = frozenset("dingtalk-" + name for name in (
    "aicard aisearch aitable calendar chat contact doc drive event mail minutes misc shared tag todo wiki"
).split())


def _dingtalk_tags(key, extra):
    tags = KNOWN.get(key, (TEAM,))
    metadata = extra.get("metadata")
    requires = metadata.get("requires") if isinstance(metadata, dict) else None
    bins = requires.get("bins") if isinstance(requires, dict) else None
    uses_dws = isinstance(bins, list) and "dws" in bins
    if key in DWS_PRODUCTS and uses_dws:
        return (*tags, DWS, DWS_SUITE)
    if uses_dws or extra.get("dws_cli_version"):
        return (*tags, DWS)
    return tags


FAMILIES = {"ponytail": DEV, "obsidian": KNOW, "ctx-": TOOL,
            "data-analytics:": DATA, "hyperframes-": MEDIA}
RULES = {
    DATA: r"数据分析|统计分析|经营分析|数据清洗|数据集|指标分析|数据质量|对账|观远|\b(?:bi|etl|sql|kpi|data analy\w*|analytics|pandas)\b",
    UI: r"界面设计|用户体验|交互设计|前端设计|网页设计|设计系统|\b(?:ui|ux|figma|frontend|interface design|web design|design system)\b",
    VIS: r"可视化|仪表[盘板]|看板|流程图|图表|\b(?:visuali[sz]ation|dashboards?|charts?|diagram)\b",
    DEV: r"代码审查|排查故障|软件开发|单元测试|调试|\b(?:debugging|code review|unit tests?|programming)\b",
    DOC: r"撰写|写作|周报|月报|文档编辑|文档转换|\b(?:writing|weekly report|word|powerpoint|pdf|docx)\b",
    MEDIA: r"视频|音频|配音|图片生成|图像编辑|\b(?:audio|video|image generation|image editing)\b",
    TEAM: r"钉钉|飞书|会议纪要|日程管理|\b(?:dingtalk|calendar|meeting notes)\b",
    KNOW: r"知识库|知识管理|笔记管理|\b(?:obsidian|knowledge base)\b",
    AUTOMATION: r"自动化|浏览器操作|\b(?:automation|automate|workflow|playwright)\b",
    LIFE: r"情绪支持|恋爱|旅行规划|行程安排|生活助手|travel planning",
    TOOL: r"技能管理|安装技能|创建技能|\b(?:skill installer|skill creator)\b",
}


# Explicit work products take precedence over source formats and incidental tools.
_TASKS = {
    DOC: r"(?:生成|撰写|编写|整理|输出|制作|起草)[^，。；\n]{0,28}?(?:周报|月报|报告|文档|文章|简报)|文档转换|文档写作|\b(?:write|draft|generate) (?:\w+ ){0,3}reports?\b",
    VIS: r"(?:绘制|制作|设计|创建|搭建|生成|调整)[^，。；\n]{0,12}?(?:图表|看板|仪表[盘板]|流程图)|图表可视化|数据可视化|\b(?:build|create|design) (?:\w+ ){0,3}(?:dashboards?|charts?|diagrams?)\b",
    DATA: r"数据分析|统计分析|数据清洗|分析数据|分析[^，。；\n]{0,8}(?:趋势|差异|指标)|数据核对|对账|\bdata analysis\b",
    UI: r"\b(?:ui|ux)\s*设计|界面设计|设计界面|交互设计|网页设计|前端设计|(?:设计|优化|重做)[^，。；\n]{0,8}界面|\b(?:ui|ux|web|interface) design\b",
    DEV: r"代码审查|单元测试|调试|排查故障|\b(?:code review|unit tests?|debugging)\b",
    MEDIA: r"(?:剪辑|渲染|制作|生成|编辑)(?:视频|图片|图像|音频)|视频剪辑|\b(?:image generation|video editing)\b",
    TEAM: r"管理日程|发送消息|会议安排|管理会议|收发邮件",
    KNOW: r"知识管理|笔记管理|(?:管理|整理|维护|构建)知识库",
    AUTOMATION: r"流程自动化|浏览器自动化|自动化流程|\bbrowser automation\b",
    TOOL: RULES[TOOL],
    LIFE: RULES[LIFE],
}
_SPLIT_TASK = re.compile(r"并且|同时|并|以及|兼具|与|和|[，,；;]|\band\b")
_EXCLUSION = re.compile(r"不适用于|不负责|不支持|不包含|无需|不用于|\b(?:not for|excluding)\b")


def _first(text, patterns):
    hits = [(match.start(), -len(match.group()), label)
            for label, pattern in patterns.items() if (match := re.search(pattern, text))]
    return min(hits)[2] if hits else None


def classify(name: str, declared: str = "", description: str = "", purpose: str = "", *, extra: dict | None = None) -> tuple[str, ...]:
    """One primary task, up to one secondary task, plus tool and suite tags."""
    key = (declared or name).strip().casefold()
    if key.startswith("dingtalk-"):
        return _dingtalk_tags(key, extra or {})
    if key in KNOWN:
        return KNOWN[key]
    for prefix, label in FAMILIES.items():
        if key.startswith(prefix):
            return (label,)

    fields = [re.sub("[-_:/]+", " ", t).casefold() for t in (purpose, description, key)]
    fields = [_EXCLUSION.split(t, maxsplit=1)[0] for t in fields]
    for field in fields:
        primary = _first(field, _TASKS)
        if primary:
            # Only an explicit additional task qualifies. A tool, input file or
            # passing mention of an adjacent domain never creates another tag.
            summary = re.split(r"[。！？]|\.\s", field, maxsplit=1)[0]
            for clause in _SPLIT_TASK.split(summary)[1:]:
                task = re.sub(r"^(?:还可|可独立|支持|提供|可)\s*", "", clause.strip())
                secondary = _first(task, _TASKS)
                if secondary and not re.match(_TASKS[secondary], task):
                    continue
                if secondary and secondary != primary:
                    return primary, secondary
            return (primary,)
    for field in fields:
        primary = _first(field, RULES)
        if primary:
            return (primary,)
    return (OTHER,)
