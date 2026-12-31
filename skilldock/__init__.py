"""SkillDock：跨 Agent 技能管理器（第一版）。

模块划分：
- domain: 数据模型
- adapters: 公共库 / Agent / 项目的目录规则
- scanner: 只读扫描与健康分析
- planner: 操作计划（干运行）与冲突检查
- filesystem: 写保护、事务、回滚、Junction 原语
- executor: 计划执行、归档与恢复
- engine: 面向 UI/CLI 的门面
- ui: tkinter 桌面界面（不直接操作文件）
"""

import sys

if sys.version_info < (3, 12):
    raise RuntimeError("SkillDock 源码需要 Python 3.12 或更高版本，也可使用 Windows 便携版。")

__version__ = "0.4.0-rc2"
__all__ = ["__version__"]
