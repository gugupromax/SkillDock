# SkillDock 交接说明（HANDOFF · 给 Codex）

接手日期基准：2026-12-30 · 版本 `0.1.0` · 状态见 [PROJECT_STATE.md](PROJECT_STATE.md) · 架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## 1. 接手前 5 分钟

```powershell
cd E:\GitHub\SkillDock
git status
git log --oneline -5

# 1) 只读盘点（安全，不写任何真实目录）
& "D:\Program Files\Python314\python.exe" run.py --scan-only

# 2) 全部测试（系统临时目录 + 真实 Junction，约 40 秒）
& "D:\Program Files\Python314\python.exe" -m unittest discover -s tests -t . -v

# 3) 启动真实环境界面（只读预演）
& "D:\Program Files\Python314\python.exe" run.py

# 4) 重置并启动模拟沙箱（唯一允许执行写入的地方）
& "D:\Program Files\Python314\python.exe" run.py --seed-sandbox sandbox\demo --reset
& "D:\Program Files\Python314\python.exe" run.py --sim-root sandbox\demo
```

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

最近一次完整结果（2026-12-30，本机 Windows / Python 3.14.3）：

```
Ran 83 tests in 41.052s
OK
```

分模块（`unittest discover` 默认按文件名排序）：

| 模块 | 用例数 | 关键断言 |
| --- | --- | --- |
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
| `run.py` / `skilldock/cli.py` | 18 / 77 | 入口参数：`--scan-only/--json/--seed-sandbox/--sim-root/--archive`、启动 GUI |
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
| `skilldock/ui/app.py` | 989 | `SkillDockApp`：树/表/详情/工具栏/右键/拖拽/项目增删/预演与归档入口；`enable_dpi_awareness`、`launch` |
| `skilldock/ui/dialogs.py` | 424 | `PlanDialog`（预演 + 执行按钮状态）、`ArchiveDialog`（归档/恢复）、`AgentPickerDialog`、`DirectionDialog`（共享 vs 迁移） |
| `skilldock/ui/theme.py` | 173 | 颜色/字体/ttk 样式 |
| `tests/helpers.py` | 163 | `SandboxFixture`（临时沙箱、造技能/Junction/断链、快照对比、`assert_no_dangling_links`） |
| `scripts/capture_screenshots.py` | 169 | 实际启动真实/沙箱界面并抓屏（DPI aware）；沙箱内演示 delete_public 后截图 |
| `docs/screenshots/` | — | 9 张运行截图（真实 4 + 沙箱 5） |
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
13. **项目 `.claude/skills`**：实际存在（示例项目 A 1 链接、示例项目 C 4 链接），已纳入 `config/default.json` 项目入口；扫描时属于项目入口链接，指向项目内 `.agents/skills`。别把它误当全局 Claude Code 目录。
14. **说明书解析**：只解析四列表格（技能/可见端/适合做什么/示例），`## 标题` 为分区；不是安装真值。`skill.name` 与说明书键 `plugin:name` 不同名时不匹配（如 `data-analytics:*` 无本地包）。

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
- 拖拽：实现基础交互，但**未做自动化鼠标事件测试**；右键与按钮为等价入口并已测试。
- 进程被强杀时的崩溃恢复：**未实现**（进程内异常已事务回滚，测试逐步注入验证）。
- 真实环境归档/恢复：UI 只读展示（`archive_dir = data/archive` 在真实环境不会产生记录）；恢复只在沙箱可用。
- UI 细节：表头排序为简单切换；搜索为不区分大小写的子串匹配；长文本以 `char` 换行；无主题切换/多语言。
- 依赖：应用运行不需要 Pillow；截图脚本用已装 Pillow 12.1.1。
- 本地 Git：仅本地提交，无 remote；若需远程仓库由用户明确指示。
