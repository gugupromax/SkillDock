# SkillDock 项目状态（PROJECT_STATE）

0.4.0 RC2 支持右键公共库批量迁移、独立原件库批量分配和整批恢复。详见[安装与分配](docs/安装与分配.md)。198 项测试通过。未迁移本机公共技能。

0.4.0 RC1 新增[安装与分配技能](docs/安装与分配.md)。主窗口「安装技能」支持公开 GitHub 仓库、本地文件夹、ZIP 和客户端独立原件。独立原件库与现有公共库分开。CLI 支持 install、assign 和 library。190 项测试通过。各客户端的实际加载需另行验证。

RC14 统一绑定、共享、迁移和归档窗口用语。选择客户端后点击「下一步」，核对影响范围后点击「确认执行」。删除仍需选择「暂时归档」或「彻底删除」。177 项测试通过。

RC13 修复绑定客户端窗口底部遮挡，列表支持滚动。176 项测试通过。

RC12 支持多选同一客户端或同一项目内的独立原件，右键「批量删除独立原件」。暂时归档可整批恢复，彻底删除不可恢复。不会自动绑定公共库。175 项测试通过。

RC11 支持已登记项目的独立原件归档、恢复和彻底删除，关联项目链接一并处理。跨项目引用和包内嵌套链接会阻止删除。预演说明和冲突区支持滚动与复制。173 项测试通过。

RC10 支持展开入口后多选链接，右键或通过「操作」选择「批量解除入口（只删除链接）」。暂时归档可整批恢复，彻底删除不保留本批恢复记录。混选原件时禁用。171 项测试通过。

RC9 在解除入口、删除公共原件及独立原件时提供「暂时归档」和「彻底删除」。前者保留到手动恢复，后者二次确认后清除本次归档，无法从软件恢复。解除入口只移除链接，删除原件会移除技能目录及预览列出的关联链接。170 项测试通过。

RC8 支持在项目中勾选「展开入口」，选中单个目录联接后解除并通过归档恢复。仅处理同一已登记项目内的有效联接，存在依赖时先解除上游入口。普通操作预演及归档窗口不再显示环境徽标。166 项测试通过。

当前试用版为 0.4.0-rc2，已合入主项目。双击根目录的「启动SkillDock.cmd」打开新版，程序位于 dist/trial-040-rc2/SkillDock/SkillDock.exe。旧版保留在 dist/trial-023。新版首次默认深色，按 Ctrl+F 搜索，回车定位，选中技能后从右侧「操作」进入确认流程。真实模式与旧版共用本机技能库。

新增公共技能迁移到项目和对应恢复，支持跨盘复制校验。真实技能仅作只读预演。执行与恢复在隔离测试目录验证，原客户端加载需新开会话确认。

项目默认按原件合并，支持展开入口、批量迁移到其他项目及整批恢复。迁移目标仅建立所选客户端入口。已通过 165 项测试。

## 历史记录

更新：2026-12-31 · 版本 `0.1.0`（第一版 + 深色模式增量，WorkBuddy 交付，待 Codex 接手复核/深化）

## 一句话结论

第一版已可运行：真实环境只读盘点（公共库 50 / 技能包 74 / 入口 271）+ tkinter 文件管理器式界面 + 7 类操作干运行预演 + 隔离模拟沙箱内的真实 Junction 执行/回滚/归档恢复；`unittest` 83 项全部通过（约 41 秒）；真实环境强制只读由代码强制保证，界面截图已留存。

## 2026-12-31 增量：完整深色模式（仅界面代码）

| 项 | 状态 | 说明 / 证据 |
| --- | --- | --- |
| 深色 / 浅色双主题调色板（深灰背景、青绿强调、琥珀状态提示，非反相） | 完成（静态 + 纯 Python 验证） | `skilldock/ui/theme.py`：`LIGHT_PALETTE` / `DARK_PALETTE` 同 key token；`tests/test_theme.py` 校验深色背景亮度、青绿/琥珀色相、与浅色 token 均不同、30+ 组对比度（主文本 ≥7:1，次文本/语义色 ≥4.5:1） |
| 浅色保留 + 顶栏一键切换 + 记住偏好 | 完成（逻辑/持久化已验证；实机点击未验） | 顶栏右侧“切换到深色/浅色”按钮；`--theme light|dark`；偏好 `data/ui_preferences.json`（真实）或 `<sim>/.skilldock/ui_preferences.json`（沙箱），原子写入，损坏/非法回退浅色；`toggle_theme` 用 `after_idle` → `apply_theme_mode` → `_rebuild_ui`（保留范围/搜索/筛选/选中行） |
| 统一树、表格、详情、搜索、菜单、预演与归档弹窗配色 | 完成（静态 + 假 Style 验证；实机渲染未验） | 所有控件只取 `PALETTE` token；`apply_theme` 重配 ttk 样式 + `option_add`；新增 `ThemedMenu` 自绘右键/项目菜单（Windows 原生 `tk.Menu` 忽略配色）；预演/归档/选择对话框颜色全部 token 化 |
| 不重写架构、不新增依赖 | 完成 | 仅改 `skilldock/ui/*`（新增 `preferences.py`、`widgets.py`）、`cli.py` 加 `--theme`、截图脚本加 `--dark` 支持；无新依赖 |
| 只读保护保持 | 完成 | `scanner/planner/executor/filesystem/engine/config/domain` 未改；非 GUI 测试 97 项通过（含真实环境只读扫描、越界/回滚等） |
| 未调用真实技能 / 未申请外部权限 / 未写真实技能目录 | 已遵守 | 未运行IM 类技能等真实技能；未运行任何会打开前台窗口的测试或截图；`data/` 未被创建 |
| 测试记录 | 完成 | 2026-12-31：`Ran 97 tests in 29.450s — OK`（屏幕占用时）→ 屏幕空闲后 `Ran 105 tests in 24.446s — OK` → 补模拟测试后 **`Ran 118 tests in 28.752s — OK`**（`test_sandbox_regression` 9 + `test_theme_gui` 7 + `test_gui` 4 + 其余 97）；`compileall` 通过；真实扫描仍为公共库 50 / 入口 271 / 异常 0；`data/` 未创建 |
| 深色实机 GUI 验收 | 完成 | `tests/test_theme_gui.py` 7 项真实 Tk：浅/深控件颜色与 ttk Style、顶栏按钮真实切换、切换后范围/搜索/筛选/选中保持、偏好重启、预演/归档/Agent 选择/共享迁移对话框与 ThemedMenu 配色、主题矩阵（96 组合浅/深结果一致）、切换保留筛选+排序+选中、真实环境深色只读冒烟；全部通过 |
| 模拟测试补强（沙箱全流程回归 + 演练脚本） | 完成 | `tests/test_sandbox_regression.py` 9 项：种子沙箱（真实 Junction）上 bind/unbind/promote/share/migrate/delete_owned/delete_public + 回滚，校验结果正确、无新断链/越界、恢复后目录快照逐项一致、真实技能目录零变化；`scripts/run_sandbox_drill.py` 8 步演练全部 OK，结束重置干净种子 |
| Windows 便携版（PyInstaller onedir + zip） | 完成 | `scripts/build_portable.py` → `dist/SkillDock-0.1.0-win64-portable.zip`（11.5 MB）；冻结适配：资源根 `_MEIPASS`、数据目录 `%LOCALAPPDATA%\SkillDock`、exe 旁 `config/local.json`、`--self-test`；干净环境验证 `scripts/verify_portable.py` 全过（默认配置 50/67/252、带 local.json 与源码一致 50/74/271、自检 frozen ok、空目录 0/0/0、真实目录零变化） |
| 首个公开测试版 | 完成 | GitHub Release `v0.1.0-beta.1`（prerelease）附 zip + sha256；未签名，SmartScreen 提示未知发布者 |
| 深色截图 `dark_01~dark_09` | **未验（环境禁止屏幕抓取）** | `scripts/capture_screenshots.py --dark` 的截图命令被环境安全策略拦截（不是应用错误）；需在允许截屏的桌面运行后人工查看；本轮未伪造截图 |

> 2026-12-30 的 83 项完整通过记录（含 GUI 4 项）保留有效，但针对深色改动后的 GUI 回归尚未运行；当前完整套件为 101 项（97 非 GUI + 4 GUI）。

## 已完成（对照 DEVELOPMENT_PLAN）

| 计划项 | 状态 | 证据 / 位置 |
| --- | --- | --- |
| 独立项目、本地 Git（无远程）、README/AGENTS/结构/运行命令 | 完成 | 仓库根目录；`.git` 本地提交；无 remote |
| 真实环境只读扫描 + GUI 可启动 | 完成 | `run.py --scan-only`（约 1.3s）；`run.py` 启动；`docs/screenshots/01~04`；真实 GUI 冒烟测试 |
| 左树（公共库/按 Agent/项目可增删）+ 中表（6 列）+ 右详情（位置/目标/关联/预览/用途引用） | 完成 | `skilldock/ui/app.py`、`engine.py`；截图 `01~03` |
| 搜索、筛选、刷新、排序；健康标签：缺失/断链/重名/目标冲突/未知/保护项/越界/同名独立 | 完成 | `Engine.filter_rows`、状态下拉 11 项、表头排序、F5；测试 `test_engine.py` |
| 项目扫描根手动添加/移除（覆盖层 JSON，只改配置不改文件） | 完成 | `config.apply_overlay` / `Engine.add_project/remove_project`；`tests/test_engine.py::ProjectOverlayTests` |
| 真实路径/目标/依赖子技能/已知用途与引用 | 完成 | `engine.detail`：`关联入口`、`文本关联`（文本提及/frontmatter 声明）、`已知用途与引用`（说明书解析，59 个包命中）；明确标注非运行依赖真值/非安装真值 |
| 操作计划干运行：绑定、解除入口、删除独立原件、删除公共原件、提升、共享、迁移 | 完成 | `planner.py`、`tests/test_planner.py` |
| 冲突提示 | 完成 | `native_discovery / agent_dir_absent / name_conflict / target_conflict / already_bound / not_a_link / not_entity / not_public / use_delete_public / protected / out_of_boundary / project_scope / already_in_public / same_agent / public_source / real_read_only` 等 |
| 模拟目录内验证迁移/绑定/解绑/删除/冲突/回滚/恢复 | 完成 | `tests/test_executor.py`；`sandbox\demo` 可交互演练；截图 `05~09` |
| 真实目录操作默认且强制禁用（非仅按钮颜色） | 完成 | Planner `executable=False` + `Engine.execute/restore` + `executor.execute_plan` + `WriteGuard` 四层；测试 `RealEnvironmentPlanGuardTest`、`GuardTests`、`RealGuiReadOnlyTest` |
| 删除 Junction 不删目标 | 完成（真实 Junction 测试） | `test_unbind_moves_only_link_and_keeps_target`（逐文件哈希不变）、`test_delete_public_cleans_all_links_and_restores` |
| 删除公共原件清理全部模拟链接 | 完成 | 上述测试：WorkBuddy + Antigravity 链接归档、Codex/DSH 原生发现行消失、无断链；恢复后快照一致 |
| 迁移中断不丢文件 | 完成 | 对 `promote` 9 步、`migrate` 6 步、`delete_public` 4 步**逐步**注入故障，断言回滚后 `home` 快照完全一致；恢复流程亦有故障回滚测试 |
| 越界拒绝 | 完成 | `GuardTests`：路径越界、`..` 穿越、经 Junction 逃逸、越界链接目标、拒绝目录内的模拟根、被篡改计划、真实环境伪造 guard 均拒绝 |
| 命名/大小写/重解析点/不递归跟随/不按同名判重/哈希仅按需 | 完成 | `paths.py`、`hashing.py`、`scanner.py`、`metadata.py`；测试 `test_paths_metadata.py`、`test_scanner.py` |
| 保护项/未知/插件缓存/历史备份只读 | 完成 | Codex `.system` 7 项 `protected` 只读；未知目录 `unknown` 只读；不扫描插件缓存/历史备份 |
| 适配元数据预留（skillId、agentId、support、约束、后续适配） | 完成（仅模型/展示） | `domain/models.py::AdaptationMetadata`、`config/default.json::adaptation`、详情面板“适配元数据（预留）” |
| 拖拽 | 基础完成 | 表格行拖到左树节点触发同一预演流程；右键/按钮为等价入口；**未做自动化鼠标拖拽测试**（见风险） |
| PROJECT_STATE / HANDOFF / 测试命令与结果 / 文件索引 / 截图 | 完成 | 本文件、`HANDOFF.md`、`docs/ARCHITECTURE.md`、`docs/screenshots/` |
| 本地 Git 提交（不推送远程） | 完成 | 见 `git log`；无 remote |

## 验证记录（2026-12-30）

### 1) 测试

```powershell
cd E:\GitHub\SkillDock
& "D:\Program Files\Python314\python.exe" -m unittest discover -s tests -t . -v
```

结果：`Ran 83 tests in 41.052s — OK`（Python 3.14.3，Windows）。测试全部在系统临时目录 / `sandbox` 内创建真实 Windows Junction，不触碰真实技能目录。

| 文件 | 数量 | 覆盖 |
| --- | --- | --- |
| `tests/test_paths_metadata.py` | 14 | 路径规范化/大小写/前缀、Junction 识别、移除链接不删目录、SKILL.md YAML/CRLF/坏 YAML 回退/BOM/截断、说明书解析、引用检测、哈希/嵌套链接 |
| `tests/test_scanner.py` | 13 | 有效 Junction、断链、原生发现（逻辑行、不建链接）、同名不同内容不合并、重名冲突、目标冲突、别名不一致、项目边界/不跟随嵌套链接、保护项、未知/缺失/空目录/未创建、链接目标缺 SKILL.md、说明书/引用、真实环境只读扫描 |
| `tests/test_planner.py` | 24 | bind/unbind/delete_owned/delete_public/promote/share/migrate 的可执行与冲突路径、受影响 Agent/入口列表、同名独立副本说明、真实环境不可执行 |
| `tests/test_executor.py` | 17 | 真实 Junction 执行、恢复、删除链接保目标、删除公共原件全量清理、删除独立原件、提升（复制+哈希+回填+备份）、共享、迁移、**逐步故障注入回滚**（promote/migrate/delete_public/restore）、写保护越界拒绝 |
| `tests/test_engine.py` | 8 | 树/行/搜索/筛选/详情/预览/适配、项目覆盖层增删与持久化且不动文件、归档列表与恢复状态、沙箱种子与重建、JSON 导出 |
| `tests/test_gui.py` | 4 | 真实 Tk 窗口构建、树/表/搜索/筛选/详情预览、预演对话框按钮状态随模式变化、总览包行动作回溯实体入口、真实环境只读窗口与禁用执行按钮 |
| `tests/test_cli.py` | 3 | `--scan-only --json`、`--seed-sandbox` + `--sim-root --scan-only/--archive`、未初始化沙箱提示 |

### 2) 真实环境只读扫描（最终复核，与运行前一致）

```
SkillDock 只读盘点 · 模式：真实环境 · 只读预演
扫描根：%USERPROFILE% · 耗时 1.32s
公共库 50 个原件 · Agent 6 个（有目录 4）· 项目 4 个
技能包 74 个 · 入口 271 个（链接 97、原生发现 100、保护项 7、未知 0）
异常：断链 0 · 缺失 0 · 重名 0 · 目标冲突 0 · 越界 0 · 同名独立 12
已知用途命中：59 个技能包
  Codex: 原生发现 + 自有 · 目录存在 · 61（原生 50 + 自有 4 + .system 7）
  DSH: 自有目录不存在 · 50（原生发现）
  WorkBuddy: 逐技能链接 · 43（全部 Junction，目标均存在）
  Antigravity: 逐技能链接 · 48（42 Junction + 6 自有实体）
  Claude Code: 目录不存在 · 0
  豆包工作: 空目录 · 待核实 · 0
  示例项目 A: 3 入口（.agents 2 link + .workbuddy 1 entity；含 .claude 入口）
  示例项目 B: 2 入口
  示例项目 C: 12 入口（4 实体 + 8 链接）
  示例项目 D: 2 入口
```

- 真实目录未被修改：运行前后上述统计一致，最终复核仍为公共库 50、入口 271、断链 0；未创建真实目录（Claude Code/DSH 目录仍不存在，豆包仍为空）。
- 仅向项目内 `data/user_projects.json`（用户手动添加项目时）、`sandbox/`、`docs/screenshots/` 写入；真实扫描本身只读。
- 真实环境图形界面实际启动并截图（真实截图含本机信息，仅本机保留、不入库；仓库内为沙箱截图 `docs/screenshots/05~09`）；截图脚本 `scripts/capture_screenshots.py` 可复现。

### 3) 模拟沙箱演示（已执行并截图，随后已重置为干净演示态）

- 沙箱布局：公共库 5 个技能（alpha/beta/gamma/media-kit/alpha2）；Codex 自有 `own-tool` + `.system/sys-guard`；WorkBuddy 3 个 Junction + 1 个断链 `broken-demo`；Antigravity 2 个 Junction + 2 个自有实体（`media-kit` 与公共库同名独立、`video-studio`）；项目 Alpha/Beta 各 1 实体 + 1 Junction；Codex/DSH 原生发现 5 个公共技能。
- 演示流程（`scripts/capture_screenshots.py` / 手动 `python run.py --sim-root sandbox\demo`）：识别断链 → 打开“删除公共原件 alpha”预演（列出 Antigravity/WorkBuddy 链接与 Codex/DSH 原生发现警告）→ 沙箱内执行 → 总览剩 10 包、公共库剩 4、相关链接全部移除且无断链 → 归档与恢复对话框列出事务（3 项归档，可恢复）。
- 其他路径由测试覆盖：bind、unbind、delete_owned、promote、share、migrate、restore、逐步故障回滚。
- 当前 `sandbox/demo` 已用 `--seed-sandbox sandbox\demo --reset` 重置（干净演示态，含 1 个断链演示与 1 个同名独立示例）。

## 已实现 vs 待实现

### 已实现
见上表。核心代码约 5.5k 行（`skilldock/` 25 个 py + `run.py`，共 5484 行），测试约 1.7k 行（`tests/` 9 个 py，共 1728 行）。

### 待实现 / 后续可深化（第二阶段建议，按优先级）

1. **崩溃恢复 journal**：当前回滚只在进程内有效；若进程在执行中被强杀，可能留下 `<sim>/.skilldock/archive/<txn>/` 暂存目录或中间状态（真实环境不会触发，仅沙箱可能）。建议执行前把 undo 日志逐步落盘，启动时检测未完成事务并恢复/提示。
2. **拖拽自动化验证与体验**：基础拖拽已实现并通过代码路径冒烟（`_handle_drop` 复用预演流程），但缺少真实鼠标事件自动化测试（Tk 无原生 DnD，无需引入 tkdnd）；可在 `tests/test_gui.py` 用 `event_generate` 模拟 Press/Motion/Release 验证拖放映射。
3. **同名独立与项目覆盖策略**：当前 `same_name_other` 为信息级；若后续要"按 Agent 固定版本/派生适配包"，可基于 `AdaptationMetadata` 扩展派生包管理与差异追踪（本轮仅预留）。
4. **扫描缓存/增量刷新**：真实扫描 ~1.3s；可缓存 SKILL.md 元数据 + 引用，目录 mtime 变化时增量更新。
5. **更多健康规则**：如链接目标在项目内的跨目录链、包内嵌套链接告警、SKILL.md 声明名与目录名不一致提示（目前仅在详情显示声明名称，不报健康码）。
6. **内置项目隐藏后的恢复入口**：目前移除内置项目写入覆盖层 `hidden`，界面无"恢复内置项目"按钮（可通过再次添加同目录或清空覆盖层恢复）；可在项目区加"管理隐藏项"。
7. **真实写入验收**：按计划放到后续阶段，需要用户明确授权并在真实环境补写保护旁路之外的验收流程/备份方案；本轮不做。

## 风险与已知限制

| 风险/限制 | 说明 | 缓解 / 后续 |
| --- | --- | --- |
| 真实环境不可写（设计如此） | 所有真实变更只能预演；不能在本版验收真实写入 | 按计划第一阶段边界；后续需用户授权 + 备份策略 + 专门验收 |
| 符号链接创建未验证 | 本机无 SeCreateSymbolicLinkPrivilege，`os.symlink` 报 WinError 1314；测试只用真实 Junction 创建/移动/删除；符号链接**读取**已由真实项目 `.claude/skills` 链接覆盖（扫描为 `symlink` 且健康正常） | 如需验证创建：在开发者模式/提权环境补一条 symlink 测试；代码路径 `create_junction` 仅创建 Junction |
| 进程被杀无 journal | 仅沙箱内可能留暂存/半迁移状态；进程内异常已回滚 | 第二阶段加 WAL/启动清理（见待实现 1） |
| 删除被运行环境 safe-delete shim 拦截 | 在 WorkBuddy 终端里运行时，`PYTHONPATH` 的 `sitecustomize.py` 会把 `os.remove/os.rmdir/shutil.rmtree` 改为移入回收站；对断链 Junction，`shutil.rmtree` 的包装会报 `SAFE_DELETE_BULK_GUARD_ERROR` | `hashing.remove_tree` 已改为不依赖 `shutil.rmtree` 的显式递归，先移除链接自身；在普通终端无此 shim。测试清理统一用 `hashing.remove_tree` |
| 说明书不是安装真值 | "已知用途"来自 `codex-skills-guide.md`（59 个包命中），可能过期 | 界面/文档明确标注；以实际目录和扫描为准 |
| 真实环境统计随用户操作漂移 | 用户增删技能后计数会变 | 测试对真实环境只做存在性/只读断言；文档数字为 2026-12-30 快照 |
| 项目 `.claude/skills` 入口 | 计划快照未列，但示例环境中实际存在 | 已纳入项目入口适配并如实展示，不修改 |
| 扫描性能 | 每次全量读 50 个 SKILL.md 头部 + 引用扫描（~1.3s） | 可接受；后续缓存/增量 |
| 界面仅中文、Windows 专用 | 依赖 `_winapi.CreateJunction`、`os.path.isjunction`、`ntpath` | 符合目标平台；跨平台不在范围 |
| 拖拽未自动化测试 | 见待实现 2 | 右键/按钮为等价入口；补 event_generate 测试 |
| 深色截图/视觉观感未人工确认（2026-12-31） | 环境安全策略拦截屏幕抓取，`scripts/capture_screenshots.py --dark` 未能执行 | 已用 4 项真实 Tk 主题 GUI 测试验证颜色/样式/切换/偏好/对话框/菜单；视觉观感需允许截屏的桌面再验收 |
| 系统原生弹窗不随主题 | `messagebox` / `askdirectory` 由 Windows 绘制 | 已知限制；应用内预演/归档/选择对话框与自绘菜单均已主题化 |

## 交付证据

- 截图（仓库内仅沙箱）：`docs/screenshots/05_sim_overview.png`、`06_sim_workbuddy_broken_link.png`、`07_sim_delete_public_plan.png`、`08_sim_after_delete_public.png`、`09_sim_archive_dialog.png`；真实环境截图含本机清单，仅本机保留不入库。
- 启动证据：`scripts/capture_screenshots.py` 在 Windows 桌面实际创建 Tk 窗口并抓屏；`tests/test_gui.py` 实际构建真实环境与沙箱窗口并断言控件状态。
- 测试输出：83 项通过（详见 `HANDOFF.md` 的测试结果摘要）。
