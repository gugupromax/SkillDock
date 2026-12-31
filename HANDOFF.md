# SkillDock 交接说明（HANDOFF · 给 Codex）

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

接手日期基准：2026-12-30 · 深色模式增量：2026-12-31 · 版本 `0.1.0` · 状态见 [PROJECT_STATE.md](PROJECT_STATE.md) · 架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## 1. 接手前 5 分钟

```powershell
cd E:\GitHub\SkillDock
git status
git log --oneline -5

# 1) 只读盘点（安全，不写任何真实目录）
& "D:\Program Files\Python314\python.exe" run.py --scan-only

# 2) 全部测试（系统临时目录 + 真实 Junction，约 40 秒；会创建 Tk 窗口，屏幕被占用时不要跑）
& "D:\Program Files\Python314\python.exe" -m unittest discover -s tests -t . -v

# 2b) 屏幕被游戏/全屏长测占用时的后台安全测试（不创建任何 Tk 窗口，当前 97 项）
& "D:\Program Files\Python314\python.exe" -m unittest tests.test_theme tests.test_paths_metadata tests.test_scanner tests.test_planner tests.test_executor tests.test_engine tests.test_cli

# 3) 启动真实环境界面（只读预演；默认读取已保存主题偏好，首次浅色）
& "D:\Program Files\Python314\python.exe" run.py
& "D:\Program Files\Python314\python.exe" run.py --theme dark     # 强制深色并记住偏好

# 4) 重置并启动模拟沙箱（唯一允许执行写入的地方）
& "D:\Program Files\Python314\python.exe" run.py --seed-sandbox sandbox\demo --reset
& "D:\Program Files\Python314\python.exe" run.py --sim-root sandbox\demo
```

> ⚠️ 屏幕占用约束（2026-12-31）：当用户桌面正在跑全屏游戏/长测时，**禁止运行 `tests/test_gui.py`、`scripts/capture_screenshots.py` 或任何会打开前台 Tk 窗口/需要鼠标操作的测试**；只运行 2b 的非 GUI 测试。深色实机渲染与交互因此列为未验项（见 §5.1）。

- Python 解释器：`D:\Program Files\Python314\python.exe`（3.14.3；tkinter 8.6、PyYAML 6.0.3 已装；**没有** pytest/PySide6/PyQt6，也不应安装）。
- 截图脚本需要已装的 Pillow（仅 `scripts/capture_screenshots.py` 使用，应用运行不依赖它）。
- 仓库无 remote；本阶段不推送远程。

## 2. 硬性边界（先读 AGENTS.md）

1. **真实技能目录 / 客户端配置 / 规则 / 权限 / 业务数据只读**；不执行任何 SKILL.md 或技能脚本；不恢复已卸载工具；不安装/升级/卸载全局依赖；不联网、不接 AI API、不登录账号。
2. **写盘只允许在隔离模拟根**（`sandbox/` 或系统临时目录，`--sim-root` / 测试夹具）。真实环境计划 `executable=False`，`Engine.execute/restore` 与 `executor.execute_plan` 抛 `RealWriteForbidden`；`WriteGuard` 校验每个写入路径与链接目标。
3. 不绕过 `WriteGuard`、不直接 `os.rename/rmdir/unlink` 写盘；新增写动作必须走 `Transaction` 并实现 undo + 测试。
4. 不跟随链接、不按同名判重、不在全量扫描时算哈希、不动 `AGENTS.md`/客户端规则。
5. 测试只用临时目录，不写真实目录；清理用 `hashing.remove_tree`（见 §5 说明）。

## 3. 测试命令与结果

```powershell
& "D:\Program Files\Python314\python.exe" -m unittest discover -s tests -t . -v
```

结果记录（本机 Windows / Python 3.14.3）：

- 2026-12-30（0.1.0 首次交付，完整套件含 GUI）：`Ran 83 tests in 41.052s — OK`
- 2026-12-31（深色模式增量；屏幕被占用时先跑非 GUI）：`Ran 97 tests in 29.450s — OK`
- 2026-12-31（屏幕空闲后完整套件，含全部 GUI）：`Ran 105 tests in 24.446s — OK`（97 非 GUI + `test_gui` 4 + `test_theme_gui` 4）
- 2026-12-31（补模拟测试后完整套件）：`Ran 118 tests in 28.752s — OK`（`test_sandbox_regression` 9 + `test_theme_gui` 7 + `test_gui` 4 + 其余 97）
  - 命令：`& "D://Program Files//Python314//python.exe" -m unittest tests.test_theme tests.test_paths_metadata tests.test_scanner tests.test_planner tests.test_executor tests.test_engine tests.test_cli`
  - 其中 `tests/test_theme.py` 18 项（调色板 key/对比度/深色设计特征/偏好读写/`apply_theme` 假样式记录器/UI 静态一致性）
  - `tests/test_gui.py` 4 项在屏幕占用时未运行；屏幕空闲后已与 `test_theme_gui` 4 项一起通过（见上一条）

当前完整套件共 **117** 项（106 非 GUI + 11 GUI）；`python -m unittest discover -s tests -t .` 全部通过。

分模块（`unittest discover` 默认按文件名排序）：

| 模块 | 用例数 | 关键断言 |
| --- | --- | --- |
| `tests/test_theme_gui.py` | 7 | 真实 Tk：浅/深控件颜色与 ttk Style、顶栏按钮真实切换、切换后范围/搜索/筛选/选中行保持、偏好重启、预演/归档/Agent 选择/共享迁移对话框与 ThemedMenu 配色、**主题矩阵（4 范围 × 4 状态筛选 × 2 搜索 × 3 排序 = 96 组合在浅/深下结果一致）**、**切换保留筛选+排序+选中**、**真实环境深色只读冒烟（预演不可执行、不写真实 data 偏好）** |
| `tests/test_sandbox_regression.py` | 9 | 种子沙箱（真实 Junction）全流程回归：bind 回滚/解绑快照一致、断链解除可回滚、delete_public 清理全部引用并恢复、promote 哈希+回填+恢复、share/migrate 冲突与恢复、delete_owned 恢复、归档状态流转、**演练期间真实技能目录只读**；每步都校验“除种子 broken-demo 外无新断链/越界链接”及恢复后目录快照逐项相同 |
| `tests/test_theme.py` | 18 | 浅/深调色板 key 一致与合法十六进制；共享字典原地更新；深色为深灰背景 + 青绿强调 + 琥珀提示且非反相；30+ 组前景/背景对比度；偏好保存/读取/损坏回退/优先级/沙箱与真实路径；假 `ttk.Style` 记录器验证 `apply_theme` 对 Treeview/表头/按钮/Accent/Entry/Combobox/滚动条/下拉列表/菜单选项的深浅配置；UI 文件无硬编码颜色、token 引用全部存在、主题切换钩子与 `--theme` 存在 |
| `tests/test_cli.py` | 3 | `--scan-only --json` 输出与 JSON 结构；`--seed-sandbox` + `--sim-root --scan-only/--archive`；未初始化提示 |
| `tests/test_engine.py` | 8 | 行/筛选/详情/预览/适配元数据；项目覆盖层添加/移除/持久化且技能文件快照不变；归档记录与恢复状态；沙箱种子统计与 reset |
| `tests/test_executor.py` | 17 | 真实 Junction bind/unbind/share/migrate/promote/delete_public/delete_owned 执行与恢复；删除链接后目标哈希不变；delete_public 清理全部模拟链接且无断链；**promote/migrate/delete_public 每一步故障注入后 home 快照与执行前完全一致**；restore 故障回滚；Guard 越界/穿越/Junction 逃逸/篡改计划/拒绝目录/缺 guard 全拒绝 |
| `tests/test_gui.py` | 4 | 真实 Tk 窗口：树/表/搜索/筛选/详情预览；对话框执行按钮在沙箱可用、被阻塞/真实环境禁用；总览包行回溯实体入口；真实环境窗口构建 |
| `tests/test_paths_metadata.py` | 14 | 前缀/规范化/大小写比较；Junction 识别与删除保目标；SKILL.md YAML 多行/CRLF/坏 YAML 回退/BOM/截断；说明书解析；文本关联；哈希对 `__pycache__` 不敏感且不跟随嵌套链接、复制拒绝嵌套链接 |
| `tests/test_planner.py` | 24 | 各操作正常计划步骤与受影响项；原生发现阻断；目录不存在阻断；同名/目标冲突/已绑定/已存在同内容/项目边界/受保护/越界；真实环境不可执行 |
| `tests/test_scanner.py` | 13 | 有效 Junction、断链、原生发现为逻辑行不建链接、同名不同内容不合并、重名冲突、目标冲突、链接名与目标目录名不一致、项目越界/不跟随嵌套链接、`.system` 保护项、未知/缺失/空目录/未创建、链接目标缺 SKILL.md、说明书与引用、真实环境只读扫描 |

真实环境只读复用（在 `test_scanner.py::RealEnvironmentReadOnlyScanTest`、`test_planner.py::RealEnvironmentPlanGuardTest`、`test_gui.py::RealGuiReadOnlyTest`）：真实公共库不存在时自动跳过；只做只读断言（计数 > 0、计划 `executable=False`、真实执行抛 `RealWriteForbidden`、执行按钮禁用）。

### 手工验证步骤（复现交付证据）

```powershell
# 真实环境启动证据：会依次截取 01~04（不会写真实目录）
& "D:\Program Files\Python314\python.exe" scripts\capture_screenshots.py
# 上面脚本同时会重建 sandbox\demo 并在沙箱内执行一次 delete_public 演示（截取 05~09）
# 之后恢复干净演示态：
& "D:\Program Files\Python314\python.exe" run.py --seed-sandbox sandbox\demo --reset
```

## 4. 重点文件索引

| 文件 | 行数（约） | 职责 / 从哪里读起 |
| --- | --- | --- |
| `run.py` / `skilldock/cli.py` | 18 / 78 | 入口参数：`--scan-only/--json/--seed-sandbox/--sim-root/--archive/--theme light|dark`、启动 GUI |
| `config/default.json` | 186 | 公共库、6 个 Agent 规则（`discovery/link_support/protected_subdirs`）、4 个项目入口目录、说明书路径、`policy`、适配元数据种子 |
| `skilldock/config.py` | 317 | `load_config(config_path, sim_root)`、沙箱目录布局常量、用户项目覆盖层（`apply_overlay`） |
| `skilldock/paths.py` | 212 | Windows 路径工具：`norm_path/canon/is_within/link_kind/read_link_target/resolve_real/create_junction/remove_link/is_junction` |
| `skilldock/hashing.py` | 177 | `walk_package`（不跟随链接）、`fingerprint_package`（逐文件 SHA256 清单再哈希）、`copy_tree_plain`（拒绝嵌套链接）、`remove_tree`（不用 `shutil.rmtree`） |
| `skilldock/metadata.py` | 289 | `parse_skill_text`（YAML→正则回退）、`read_skill_preview`、`parse_codex_guide`、`detect_references` |
| `skilldock/adapters/`（6 文件） | 139 | `ScanTarget` 与公共库 / Agent / 项目适配器、`build_targets`、`agent_status` |
| `skilldock/scanner.py` | 460 | `_Scanner`：`_scan_target/_handle_entity/_handle_link/_scan_protected/_add_native_entries/_analyze/_build_infos/_build_references/_compute_stats` |
| `skilldock/planner.py` | 588 | `Planner`：`_plan_bind/_plan_unbind/_plan_delete_owned/_plan_delete_public/_plan_promote/_plan_share/_plan_migrate/_prepare_agent_to_agent/_finalize` |
| `skilldock/filesystem.py` | 289 | `WriteGuard`（`check/check_link_target`）、`Transaction`（undo 栈：`copy_tree/rename/create_junction/remove_link/move_to_trash/archive_link/archive_entity/repoint_link/write_manifest/commit/rollback`） |
| `skilldock/executor.py` | 251 | `_do_step` 动作分发、`execute_plan`、`restore_transaction`、`list_archive` |
| `skilldock/engine.py` | 509 | `Engine`：`scopes/rows/filter_rows/detail/plan/execute/restore/archive_records/add_project/remove_project/export_scan_json/summary_lines` |
| `skilldock/sandbox.py` | 147 | `seed_sandbox(sim_root, reset)`：公共库 5 技能、Codex 自有 + `.system`、WorkBuddy 3 Junction + 断链、Antigravity 2 Junction + 2 自有（含同名独立）、2 个项目、模拟说明书 |
| `skilldock/domain/models.py` | 402 | 全部 dataclass、`HEALTH_LABELS/HEALTH_SEVERITY/health_summary`、`AdaptationMetadata`、`OperationPlan/ExecutionResult/ArchiveRecord` |
| `skilldock/ui/app.py` | 1148 | `SkillDockApp`：树/表/详情/工具栏/右键/拖拽/项目增删/预演与归档入口；主题切换（`toggle_theme/apply_theme_mode/_rebuild_ui/_build_all`、顶栏 `theme_btn`）；`enable_dpi_awareness`、`launch(cfg, theme=None)` |
| `skilldock/ui/dialogs.py` | 424 | `PlanDialog`（预演 + 执行按钮状态）、`ArchiveDialog`（归档/恢复）、`AgentPickerDialog`、`DirectionDialog`（共享 vs 迁移） |
| `skilldock/ui/theme.py` | 431 | `LIGHT_PALETTE` / `DARK_PALETTE` 语义 token、`set_theme/get_theme/is_dark/severity_colors`、`apply_theme(root)`（ttk 样式 + Combobox 列表/原生菜单选项）、字体 |
| `skilldock/ui/preferences.py` | 92 | 主题偏好 `ui_preferences.json` 的读取/原子保存/默认回退/优先级/切换文案；只写 SkillDock `data_dir` |
| `skilldock/ui/widgets.py` | 145 | `ThemedMenu` 自绘主题化弹出菜单（Toplevel + Label，支持 `add_command/add_separator/index/tk_popup/Esc/点击外部关闭`） |
| `tests/test_theme.py` | 400 | 主题调色板/对比度/深色设计特征/偏好持久化/`apply_theme` 假样式验证/UI 静态一致性（纯 Python，不创建窗口） |
| `tests/helpers.py` | 163 | `SandboxFixture`（临时沙箱、造技能/Junction/断链、快照对比、`assert_no_dangling_links`） |
| `scripts/run_sandbox_drill.py` | 126 | 在 `sandbox/demo` 上跑 8 步演练（bind/unbind/promote/share/migrate/delete_owned/delete_public/冲突阻断），每步执行→校验→回滚，打印变更项/断链/回滚一致表，默认结束重置干净种子 |
| `scripts/capture_screenshots.py` | 181 | 实际启动真实/沙箱界面并抓屏（DPI aware，只抓窗口区域）；沙箱内演示 delete_public 后截图；`--dark` 追加深色 `dark_01~dark_09`（使用临时偏好文件，不读写真实 data 偏好）；**本轮截图命令被环境安全策略拦截，未生成深色截图** |
| `docs/screenshots/` | — | 5 张沙箱浅色截图（05~09）；真实环境截图含本机技能清单与路径，已不随仓库发布（本地保留并 gitignore） |
| `DEVELOPMENT_PLAN.md` | 62 | 原始任务书（保留，不改） |

## 5. 关键实现细节与坑（避免踩重复）

1. **Junction 创建**：使用 `_winapi.CreateJunction(target, link)`（无需管理员）；`os.symlink` 在本机报 `WinError 1314`（无权限），不要指望能建符号链接。链接目标在本机可带 `\\?\` 前缀，`paths.read_link_target` 已剥离；Junction 的 `os.path.islink()` 为 False，必须用 `os.path.isjunction()` 或 `FILE_ATTRIBUTE_REPARSE_POINT`。
2. **断链模拟/检测**：`_winapi.CreateJunction` 不能直接指向不存在目录（WinError 2）；测试夹具先建目标与 Junction 再删除目标；`os.path.lexists(link)` 为 True、`os.path.exists(link)` 为 False；`os.rmdir(link)` 可清理断链 Junction，`os.unlink` 不行。
3. **删除目录树**：不要用 `shutil.rmtree`。本机 WorkBuddy 终端注入的 safe-delete `sitecustomize` 会把删除改为移入回收站，且对含断链 Junction 的树会报 `SAFE_DELETE_BULK_GUARD_ERROR`。`hashing.remove_tree` 手写递归：先 `link_kind` 判定并 `os.rmdir` 移除链接，再删普通文件/目录。
4. **真实环境写保护**：`Engine._make_guard` 的拒绝列表含真实 `.agents`、各 Agent 技能目录、各项目根、说明书目录、本项目 `config/skilldock/data/tests/docs`。注意**不包含整个用户主目录**（系统临时目录在其下，测试沙箱需要）；不要为了"更严"把 `real.home` 加回拒绝列表，否则临时目录测试全挂（除非同时豁免 temp）。`WriteGuard.__init__` 会拒绝位于拒绝目录内的模拟根。
5. **包身份**：`Package.id = pkg:<origin>:<name>:<sha1(canonical_path)[:8]>`；`canonical_path` 是 `resolve_real` 后的路径。链接入口的 `target` 与包的 `canonical_path` 可能不同（中间链）。`overview` 行没有 `entry_id`，UI 用 `_entity_entry_id(row)` 回溯实体入口。
6. **`promote` 后 Codex 可能显示两行同名**：原位置回填的 Junction（`link`）+ 公共库被原生发现（`native`），两者指向同一包，不算 `duplicate_name`；这是如实呈现，测试已覆盖。
7. **归档目录**：`<sim>/.skilldock/archive/<txn_id>/`，含 `manifest.json`、`links/<safe_scope>/<name>`、`package/<name>`、`original/<name>`、`staging/<name>`（成功后被移走）、`trash/`。`manifest.created/archived/repointed` 是恢复依据；恢复按 `created` 逆序 → `archived` 逆序 → `repointed` 逆序。
8. **步骤路径检查**：`Planner._finalize` 在沙箱模式下检查所有步骤参数路径都在模拟根内；`Transaction` 每个原语再经 `WriteGuard.check`，双层。
9. **安全删除/回收**：`hashing.remove_tree` 只在测试清理与沙箱 `seed_sandbox(reset=True)`、`Transaction` 清理 trash 时使用；生产删除操作全部走归档（可恢复）。
10. **界面 DPI**：`enable_dpi_awareness()` 在 `launch()` 与截图脚本中调用；否则高 DPI 下 Tk 窗口被放大后超出屏幕，截图会被裁切（`winfo_rootx + width` 与物理像素不一致）。
11. **Tk `wrap="word"`**：长中文无空格会被当作一个"词"导致奇怪换行（如 "1." 单独一行），所以 info/preview/steps/affected 文本用 `wrap="char"`。
12. **真实扫描数量**：2026-12-30 快照为公共库 50（含 12 月新增的 `douyin-interact-bridge-skill`）、入口 271、链接 97、同名独立 12；`docs/skill-catalog.md` 的 49 包是旧文档。以实际扫描为准。
13. **项目 `.claude/skills`**：示例环境中实际存在（两个项目分别 1 / 4 个链接），已纳入 `config/default.json` 项目入口；扫描时属于项目入口链接，指向项目内 `.agents/skills`。别把它误当全局 Claude Code 目录。
14. **说明书解析**：只解析四列表格（技能/可见端/适合做什么/示例），`## 标题` 为分区；不是安装真值。`skill.name` 与说明书键 `plugin:name` 不同名时不匹配（如 `data-analytics:*` 无本地包）。

### 5.1 深色模式增量（2026-12-31，仅 UI 代码）

**改动文件**：`skilldock/ui/theme.py`、`app.py`、`dialogs.py`、`preferences.py`（新增）、`widgets.py`（新增）、`skilldock/cli.py`（仅加 `--theme`）、`scripts/capture_screenshots.py`（增加 `--dark` 与独立临时偏好路径）、`tests/test_theme.py`（新增）；文档 README / AGENTS / PROJECT_STATE / HANDOFF / ARCHITECTURE。**未改** scanner / planner / executor / filesystem / engine / config / domain 等任何逻辑，也未触碰真实技能目录、真实偏好或外部服务。

**设计要点**
- 调色板：`theme.py` 两套同 key token；深色 = 深灰层级（`#101318/#131820/#171C24/#1A2029`）+ 青绿强调（`#2DD4BF/#5EEAD4`，按钮填充 `#0F766E`）+ 琥珀状态（`#FBBF24` on `#3A2A0E`）+ 深青绿选中（`#134E4A`）；浅色保留原蓝/浅灰体系并微调 `muted/placeholder/warn/table_head_fg` 以提升对比度。
- 共享字典 `PALETTE` / `SEVERITY_COLORS` 原地更新，已有 `from .theme import PALETTE` 引用保持有效；所有 tkinter 控件颜色只取 token（静态测试禁止 app/dialogs/widgets/preferences 出现十六进制颜色）。
- `apply_theme(root)` 重新配置全部 ttk 样式与 `option_add`（Combobox 下拉 Listbox、原生 Menu 的兜底配色）。
- 切换：顶栏右侧按钮（`toggle_theme` 用 `after_idle` 调度）→ `apply_theme_mode` 更新调色板/保存偏好 → `_rebuild_ui` 保存当前范围、搜索词、状态筛选、排序、选中行，销毁并重建 `self.container`（树/表/详情/搜索/状态栏），恢复选中与详情。对话框（预演、归档、选择器）每次打开按当前 PALETTE 构建。
- 右键与树节点菜单改用 `ThemedMenu`（Windows 原生 `tk.Menu` 忽略配色）；`_on_table_context/_on_nav_context` 不再在弹出后立刻 `grab_release`，改由菜单自行管理 grab/Esc/点击外部关闭。
- 偏好：`ui_preferences.json`，真实环境 `data/ui_preferences.json`（gitignore），沙箱 `<sim>/.skilldock/ui_preferences.json`；`--theme` 写入偏好并覆盖当前主题；损坏/非法值回退浅色；保存失败只在状态栏提示、不崩溃。
- 已知未主题化：系统原生 `messagebox` 与 `askdirectory` 文件夹选择框由 Windows 绘制；应用不重启时若用程序方式在模态弹窗打开期间切主题，已打开弹窗不会重建（UI 上因 modal grab 不可达）。

**验证结果（2026-12-31）**
- `python -m compileall -q skilldock run.py tests scripts`：通过。
- 后台非 GUI 测试 97 项：`OK`（29.45s），包含主题 18 项、真实环境只读扫描、沙箱/Junction/回滚/越界等原有逻辑全部复验通过；`run.py --scan-only` 仍为公共库 50 / 包 74 / 入口 271 / 异常 0，与 2026-12-30 一致；`data/` 未被创建（没有写真实偏好）。
- 屏幕空闲后完整套件 105 项：`OK`（24.446s），其中 `tests/test_theme_gui.py` 4 项真实 Tk 验证浅/深控件颜色与 ttk Style、顶栏按钮真实切换、切换后范围/搜索/筛选/选中行保持、偏好重启、预演/归档/Agent 选择/共享迁移对话框与 ThemedMenu 配色，全部通过。
- 未调用/试运行任何真实技能（含办公/IM 类技能），未申请外部权限，未写真实技能目录。

**未验项**
1. 深色截图 `dark_01~dark_09` **未生成**：当前环境安全策略拦截屏幕抓取（`scripts/capture_screenshots.py` 的截图命令被取消），不是应用错误；需在允许截屏的桌面运行后人工查看。
2. 人工视觉观感（非程序断言）：顶栏/树/表格/详情/预览/搜索框/筛选下拉/按钮/状态栏/预演弹窗/归档弹窗在深色下的实际观感与舒适度；颜色值、ttk Style、切换、对话框与菜单配色已由 `tests/test_theme_gui.py` 4 项真实 Tk 测试验证。
3. 真实环境 `data/ui_preferences.json` 的实际落盘/重启恢复：仅用临时沙箱偏好路径测试覆盖（真实环境未写入任何偏好文件）。
4. 系统原生 `messagebox` / `askdirectory` 仍由 Windows 绘制，不随主题变色（已知限制）。
5. 验收命令（允许截屏的桌面）：`python -m unittest discover -s tests -t . -v`（应 118 项通过）→ `python run.py --theme dark` 人工看深色与切换 → `python scripts/capture_screenshots.py --dark` 生成深色截图 → `python run.py --seed-sandbox sandbox\demo --reset` 恢复干净沙箱。

### 5.2 模拟测试补强（2026-12-31，仅测试与演练脚本，无产品代码改动）

**背景**：屏幕空闲但环境安全策略仍拦截屏幕抓取，深色截图做不了；因此先补“不依赖截屏”的验证。

**新增**
- `tests/test_sandbox_regression.py`（9 项）：用 `seed_sandbox` 在系统临时目录生成带真实 Windows Junction 的完整种子环境，跑完整操作链并校验三类不变量——①结果正确（链接/原件/哈希）；②无副作用残留（除种子 `broken-demo` 外不产生新断链、不产生越界链接）；③恢复事务后目录快照（路径/类型/链接目标/SHA256）与操作前逐项一致。另有一项直接对比真实环境公共库 + 各 Agent 技能目录的列表与链接目标，证明演练期间真实目录零变化。
- `tests/test_theme_gui.py` 新增 3 项：主题矩阵（4 范围 × 4 状态筛选 × 2 搜索 × 3 排序，共 96 组合，浅/深结果与排序完全一致且深色结束态颜色/风格合法）、切换主题保留筛选+排序+选中行、真实环境深色只读冒烟（只读扫描、预演不可执行、不改写真实 `data/ui_preferences.json`，偏好写临时路径）。
- `scripts/run_sandbox_drill.py`：8 步可重复演练脚本（bind → unbind 断链 → promote → share → migrate → delete_owned → delete_public → 冲突阻断），每步执行后校验、再回滚校验，打印表格；默认结尾把沙箱重置为干净种子。

**验证结果**
- 完整套件：`Ran 118 tests in 32.000s — OK`（`test_cli` 3 / `test_engine` 9 / `test_executor` 17 / `test_gui` 4 / `test_paths_metadata` 14 / `test_planner` 24 / `test_sandbox_regression` 9 / `test_scanner` 13 / `test_theme` 18 / `test_theme_gui` 7）。
- 演练脚本：8 步全部 `OK`（变更项 1/1/4/1/4/2/8/—，断链数每步回到种子值 1，冲突阻断 `bind alpha2 -> dsh` 正确阻断）；演练后 `sandbox/demo` 已重置为干净种子。
- 真实环境只读扫描仍为：公共库 50 / 技能包 74 / 入口 271 / 异常 0 / 同名独立 12；`data/` 未被创建。
- 未改任何产品代码（`skilldock/` 无改动），只读保护未受影响。

**仍未验（与 5.1 相同，受环境安全策略限制）**：深色截图 `dark_01~dark_09` 未生成；人工视觉观感未确认。

### 5.3 公开仓库脱敏（2026-12-31）

**为什么**：仓库曾短暂设为 public，随后发现 `config/default.json` 与文档里带本机用户名、真实项目根目录和项目名，立即转回 private 并做脱敏，再重写历史后重新公开。

**做了什么**
- `config/default.json` 改为**脱敏示例**（项目根 `E://path//to//...`、说明书路径 `%USERPROFILE%\.codex-guide.md`、去掉与本机工具绑定的适配条目、Agent 备注改成通用表述）。
- 新增 `config/local.json` 机制：`skilldock/config.py:_load_raw` 若发现同目录 `local.json` 就 `_deep_merge` 覆盖（`local.json` 已 gitignore）。本机真实项目根/说明书路径/适配说明现在只存在 `config/local.json`；`tests/test_engine.py` 新增 `ConfigLocalOverrideTests` 覆盖该行为（118 项里的第 118 项）。
- 文档去除本机用户名、真实项目路径与项目名（改为"示例项目 A/B/C/D"）、内部工具名；`scripts/capture_screenshots.py` 选行改为通用条件（不再写死具体技能名）。
- 真实环境截图 `docs/screenshots/01~04_real_*.png` 移出仓库（本地保留，已 gitignore），仓库只保留沙箱截图 `05~09`。
- 沙箱项目根目录名改成中性占位名（`skilldock/sandbox.py` 与 `config.py` 的模拟项目布局根），不再沿用本机目录命名。
- 历史重写：用 `git filter-branch --tree-filter` 对全部提交做同样的字符串替换与真实截图删除、并用脱敏后的 `default.json` 覆盖，然后 `git push --force`。**旧提交哈希全部作废**，重写后的 6 个提交以 `git log` 为准（`ccace1c` 初始版 → `ae9cba9` 忽略工作记录 → `8f482bd` 深色模式 → `82d748b` 深色 GUI 测试 → `1138d4d` 模拟测试 → `62f637a` 脱敏）。
- 公开后仍保留的风险：GitHub 的 fork / 缓存 / 第三方快照可能残留公开期间抓取的旧对象，无法从本机撤回；如需彻底清除须联系 GitHub Support。

### 5.4 Windows 便携版打包与首个公开测试版（2026-12-31）

**目标**：别人解压 zip 双击 EXE 就能用，不必装 Python；默认真实环境只读不变。

**代码改动（仅冻结适配，不改扫描/规划/执行逻辑）**
- `skilldock/config.py`：识别 `sys.frozen`。冻结时资源根为 `sys._MEIPASS`（含打包进去的 `config/default.json`），数据目录改为 `%LOCALAPPDATA%\SkillDock`；`local.json` 查找顺序 = 配置文件同目录 → exe 旁 `config/` → 数据目录；新增 `data_root()`。
- `skilldock/sandbox.py`：`_is_safe_sandbox_root` 额外允许 exe 旁的 `sandbox/`（其余仍只允许项目 sandbox/ 与系统临时目录）。
- `skilldock/cli.py`：windowed EXE 从命令行启动时 `AttachConsole(-1)` + 打开 `CONOUT$` 恢复 stdout/stderr（双击启动静默）；新增 `--self-test [--self-test-out FILE]`；提示语按冻结状态显示 `SkillDock.exe` 或 `python run.py`。
- `skilldock/selftest.py`（新增）：后台自检——真实只读扫描 + 真实预演不可执行 + 沙箱 bind/delete_public/逆序回滚（断言统计回基线）+ 隐藏 Tk 窗口浅→深切换、偏好落盘、预演/归档对话框为深色；不打开可见窗口、不写真实目录。
- `config/default.json`：示例 `codex_guide` 改为 `%USERPROFILE%\Documents\codex-skills-guide.md`（原先 `%USERPROFILE%\.codex-guide.md` 的目录名是用户主目录，会变成 WriteGuard 的拒绝根，导致临时沙箱被误拒——便携版无 local.json 时暴露了这个坑）。
- `scripts/build_portable.py`（新增）：PyInstaller 6.22.3 onedir + windowed + 图标 `assets/skilldock.ico` + `--add-data config/default.json;config` + 排除 PIL/numpy/unittest/pytest → 打 zip + sha256。
- `scripts/verify_portable.py`（新增）：解压 zip 到临时目录，用剥离了 Python 变量、PATH 仅 `System32;Windows` 的环境跑：默认配置扫描 → 放入 local.json 扫描（与源码运行统计逐项比对）→ `--self-test` → 空用户目录扫描与自检 → 真实技能目录列表前后一致。

**构建产物**：`dist/SkillDock/SkillDock.exe`（2.5 MB）+ `_internal`；`dist/SkillDock-0.1.0-win64-portable.zip`（11.5 MB，SHA256 `687fef4ca8dfec49ae3d2b9a207be6d0ef93815114be7c77d423a9af5f553f21`）。

**干净环境验证结果**（`scripts/verify_portable.py`，全部通过）
- 默认配置（无 local.json）：公共库 50 / 技能包 67 / 入口 252 / 断链 0（无项目配置，符合预期）；
- 放入本机 `local.json` 后：公共库 50 / 技能包 74 / 入口 271 / 链接 97 / 断链 0，**与源码运行逐项一致**；
- `--self-test`（frozen=true）：真实只读预演不可执行；沙箱 bind→delete_public→逆序回滚，统计回基线；浅→深切换、偏好保存 dark、预演/归档对话框深色，全部 true；
- 空用户目录：扫描 0/0/0 不崩溃，自检仍 ok；
- 真实技能目录列表前后完全一致；`%LOCALAPPDATA%\SkillDock` 与项目 `data/` 均未产生文件。
- 额外实机：启动 `dist\SkillDock\SkillDock.exe`，窗口标题 `SkillDock · 跨 Agent 技能管理器`、尺寸 1516×919、`WM_CLOSE` 后退出码 0。

**发布**：GitHub Release `v0.1.0-beta.1`（prerelease），资产 `SkillDock-0.1.0-win64-portable.zip` + `.sha256`。

**未验 / 已知限制**：未做代码签名（SmartScreen 会提示未知发布者）；未在另一台真正干净的 Windows 机器上人工点界面（当前用剥离环境 + 临时目录 + 空用户目录模拟）；深色截图仍未生成（环境安全策略拦截抓屏）；无崩溃 journal、系统原生弹窗不随主题。

## 6. 建议 Codex 接手后的第一批动作

1. **独立复核**（只读）：`git log`、跑全部测试、跑 `run.py --scan-only`、跑 `scripts/capture_screenshots.py` 对比截图；重点审 `filesystem.py`/`executor.py` 的 undo 与 guard 是否有遗漏。
2. **补拖拽自动化测试**：在 `tests/test_gui.py` 用 `event_generate` 模拟 `<ButtonPress-1>/<B1-Motion>/<ButtonRelease-1>` 覆盖 `_handle_drop` 的 3 条路径（公共库→提升、公共包→绑定、Agent 实体→共享/迁移）。
3. **崩溃恢复 journal**（如需）：把 `Transaction` 的 undo 记录逐步写 `<txn>/journal.jsonl`，启动时扫描未完成事务，按 `restore` 或回滚策略处理；不改变真实环境只读模型。
4. **缓存/增量扫描**：如真实扫描超过可接受阈值，给 `Scanner` 加元数据缓存（按目录 mtime + SKILL.md size/mtime），保持对外 `ScanResult` 不变。
5. **同名独立/适配层深化**：基于 `AdaptationMetadata` 设计派生适配包目录与差异展示（不修改公共原件）；`same_name_other` 仍是信息级，不要改成阻塞删除。
6. **界面体验**：右侧详情过长时的分区折叠、归档列表事务号完整显示、项目隐藏项管理入口、搜索高亮等。

## 7. 已知未完成 / 未验证（直说）

- 真实目录写入验收：**未做**（按计划本阶段强制禁用；所有真实操作仅预演）。
- 符号链接**创建**：**未验证**（本机无权限，WinError 1314）；Junction 创建/移动/删除为真实操作测试；符号链接**读取**已由真实项目 `.claude/skills` 链接覆盖。
- 拖拽：实现基础交互，但**未做自动化鼠标事件测试**；右键与按钮为等价入口并已测试。2026-12-31 因屏幕占用未复跑 `test_gui.py`，拖拽与菜单在深色下的实机行为同属未验项。
- 深色模式：`tests/test_theme_gui.py` 7 项真实 Tk 测试已通过（浅/深控件颜色与 ttk Style、顶栏按钮真实切换、状态保持、偏好重启、预演/归档/Agent 选择/共享迁移对话框与 ThemedMenu 配色、主题矩阵、真实环境深色只读冒烟）；完整套件 118 项通过。**仍未验**：深色截图 `dark_01~dark_09` 因环境安全策略拦截屏幕抓取未生成；人工视觉观感未确认；真实环境 `data/ui_preferences.json` 落盘/重启恢复仅临时路径覆盖；系统原生 `messagebox`/`filedialog` 不随主题变色。空闲验收步骤见 §5.1。
- 进程被强杀时的崩溃恢复：**未实现**（进程内异常已事务回滚，测试逐步注入验证）。
- 真实环境归档/恢复：UI 只读展示（`archive_dir = data/archive` 在真实环境不会产生记录）；恢复只在沙箱可用。
- UI 细节：表头排序为简单切换；搜索为不区分大小写的子串匹配；长文本以 `char` 换行；系统原生 `messagebox`/`filedialog` 不随主题变色；仅中文。
- 依赖：应用运行不需要 Pillow；截图脚本用已装 Pillow 12.1.1。
- 本地 Git：仅本地提交，无 remote；若需远程仓库由用户明确指示。
