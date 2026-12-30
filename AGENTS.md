# SkillDock 开发约束（给 Codex / 后续 Agent）

先读 [PROJECT_STATE.md](PROJECT_STATE.md)、[HANDOFF.md](HANDOFF.md)、[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 绝对不变量（任何改动都不能破坏）

1. **不修改真实用户环境**：`C:\Users\<user>\.agents\skills`、`.codex`、`.workbuddy`、`.dsh`、`.gemini`、`.claude`、`DoubaoWork`、各项目目录，以及客户端规则/配置/权限/插件/连接器/账号/业务资料，一律只读；不运行任何 SKILL.md 指令、安装器或技能脚本；不推送远程仓库（除非用户明确要求）。
2. **真实环境强制只读**：真实环境计划永远 `executable=False`；`Engine.execute/restore` 与 `executor.execute_plan` 对非沙箱环境或缺失 `WriteGuard` 直接抛 `RealWriteForbidden`。禁止把真实路径加入模拟根、禁止绕过 `WriteGuard` 直接 `os.rename/rmdir/unlink/create_junction` 写盘。
3. **写入只允许在隔离模拟根内**：`--sim-root` 指向 `sandbox/` 或系统临时目录；所有写操作通过 `filesystem.Transaction`（带 undo 栈、失败回滚、归档清单）。
4. **不跟随链接**：扫描、哈希、复制、删除都不得递归跟随 Junction / 符号链接；包内嵌套链接在哈希中跳过、复制时显式拒绝。
5. **同名不等于相同**：包身份 = 规范化真实路径；`same_name_other` 是信息级，只有同一 Agent/项目可见集合中出现多个同名不同包才算 `duplicate_name`。
6. **不伪造客户端行为**：原生发现客户端（Codex/DSH）是逻辑可见，不创建、不删除"假链接"，不通过改 AGENTS.md/客户端规则假装启用/禁用；`.system` 与未知/缺失项只读。
7. **不重复造依赖**：不安装/升级/卸载全局 Python/Node 包，不引入 PySide6/pytest 等新依赖；界面只用 Python 3.14 + tkinter/ttk + 标准库 + 已装 PyYAML。截图脚本可用已装 PIL（仅脚本，不是运行依赖）。
8. **UI 不直接操作文件系统**：`skilldock/ui/*` 只调用 `Engine`；业务判断放在 scanner/planner/executor。

## 代码结构约定

- `domain/models.py`：纯数据模型，不依赖文件系统写操作与 UI。
- `adapters/`：目录规则（公共库 / Agent / 项目）。新增客户端先改 `config/default.json` 与适配器，不在扫描器里写死路径。
- `scanner.py`：只读扫描 + 健康分析；不计算全量哈希；只读 SKILL.md 头部与有界正文。
- `metadata.py`：SKILL.md frontmatter 解析（失败回退正则）、Codex 说明书解析、文本关联。
- `planner.py`：纯函数式生成 `OperationPlan`（步骤 + 冲突 + 受影响项），不触碰文件系统；步骤使用 `assert_absent / assert_link / assert_skill / stage_copy / verify_hash / rename / create_junction / verify_link / archive_link / archive_entity / repoint_link / write_manifest` 动作集合。
- `filesystem.py`：`WriteGuard` + `Transaction`；新增步骤动作必须同时实现 undo 并写测试。
- `executor.py`：执行计划、写归档清单、恢复；故障注入 `fault_injector` 用于测试中断回滚。
- `engine.py`：UI/CLI 门面（行、筛选、详情、项目覆盖层、归档）。
- `ui/`：tkinter；`app.py` 主窗口，`dialogs.py` 预演/归档/选择对话框，`theme.py` 浅色/深色调色板与 ttk 样式，`preferences.py` 主题偏好持久化，`widgets.py` 自绘主题化弹出菜单 `ThemedMenu`。
- **主题纪律（0.1.x 起）**：界面颜色只能引用 `ui/theme.py` 中 `PALETTE` 的语义 token；`LIGHT_PALETTE` 与 `DARK_PALETTE` 必须保持相同 key 集合，新增 token 两套都要定义并满足 `tests/test_theme.py` 的对比度要求；`app.py / dialogs.py / widgets.py / preferences.py` 中禁止写死十六进制颜色。原生 `tk.Menu` 在 Windows 忽略配色，弹出菜单统一用 `ThemedMenu`。主题切换通过重建 `self.container` 实现，不要在构建控件时缓存颜色常量或绕过 `PALETTE`。
- **屏幕占用纪律**：当用户桌面被游戏/全屏长测占用时，禁止运行会创建 Tk 窗口的测试/截图脚本（`tests/test_gui.py`、`scripts/capture_screenshots.py`）；只运行不创建窗口的测试（`tests/test_theme.py` 及其它非 GUI 模块）。

## 修改后必须运行

```powershell
cd E:\GitHub\SkillDock
& "D:\Program Files\Python314\python.exe" -m unittest discover -s tests -t . -v
& "D:\Program Files\Python314\python.exe" run.py --scan-only
& "D:\Program Files\Python314\python.exe" scripts\capture_screenshots.py   # 需要可用的桌面会话；会重建 sandbox\demo 并做一次沙箱内 delete_public 演示
```

- 测试必须全部在系统临时目录 / `sandbox/` 内运行，禁止把真实目录写入测试夹具。
- 新增写操作或恢复路径时，至少增加"每一步注入故障后状态完全复原"的回滚测试。
- 不要提交 `sandbox/`、`data/`、`__pycache__/`、真实扫描导出或任何凭据/业务数据；`docs/screenshots/` 作为交付证据保留。

## 本轮明确不做

技能市场、安装/下载新技能、MCP 管理、AI 推荐、低频延迟发现、Token 优化、团队同步、多设备、全盘自动发现、正式安装包、真实目录写入验收；不恢复已卸载工具；不改客户端规则或权限。后续扩展（同技能跨客户端适配层）只保留元数据模型，不实现自动改写/注入/路由。
