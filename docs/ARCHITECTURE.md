# SkillDock 架构说明（第一版）

## 1. 目标与边界

SkillDock 第一版解决三件事：
1. **真实环境只读盘点**：把公共库、各 Agent 入口、项目技能按"文件管理器"视图如实呈现（实体 / Junction / 符号链接 / 原生发现 / 保护项 / 未知 / 缺失 / 断链 / 重名 / 目标冲突 / 越界 / 同名独立）。
2. **操作干运行（预演）**：任何操作先生成一份可读计划（步骤、冲突、受影响入口与 Agent、归档清单路径），不写盘。
3. **隔离沙箱演练**：只有 `--sim-root` 指向 `sandbox/` 或临时目录时，计划可执行；事务化执行、失败回滚、归档可恢复。

不在本版范围：技能市场、安装下载、MCP 管理、AI 推荐、延迟发现、Token 优化、团队同步、多设备、全盘发现、安装包、真实目录写入。

## 2. 模块分层

```
ui (tkinter) ──▶ engine (门面) ──▶ scanner ──▶ adapters ──▶ config / paths
                    │                └▶ metadata (SKILL.md / guide / references)
                    ├▶ planner (纯计划 + 冲突)
                    ├▶ executor ──▶ filesystem (WriteGuard / Transaction) ──▶ hashing / paths
                    └▶ archive (manifest / restore) + overlay (user projects JSON)
```

| 模块 | 职责 | 只读/写 |
| --- | --- | --- |
| `skilldock/paths.py` | Windows 路径规范化、大小写不敏感比较、重解析点/Junction/symlink 识别、创建/移除 Junction | 底层原语 |
| `skilldock/hashing.py` | 逐文件 SHA256 包指纹、不跟随链接的遍历与复制；拒绝包内嵌套链接 | 读 + 沙箱复制 |
| `skilldock/metadata.py` | SKILL.md frontmatter 解析（PyYAML，失败回退正则）、只读预览、Codex 使用说明书解析、文本关联检测 | 只读 |
| `skilldock/config.py` | 真实配置 / 模拟沙箱配置 / 用户项目覆盖层（`data/user_projects.json` 或 `<sim>/.skilldock/user_projects.json`） | 配置 JSON |
| `skilldock/adapters/` | 公共库、Agent、项目入口目录规则 → `ScanTarget` 列表 | 只读 |
| `skilldock/scanner.py` | 扫描全部 `ScanTarget`，登记包与入口，生成可见性、健康分析、统计 | 只读 |
| `skilldock/domain/models.py` | 全部数据模型与标签/严重度映射 | 纯数据 |
| `skilldock/planner.py` | `OperationRequest → OperationPlan`：冲突检查、步骤生成、受影响项、真实环境禁执行 | 只读 |
| `skilldock/filesystem.py` | `WriteGuard`（模拟根白名单 + 拒绝目录 + 链接越界检查）、`Transaction`（undo 栈、归档、trash） | 仅模拟根写 |
| `skilldock/executor.py` | 执行 `OperationPlan`、写 manifest、失败回滚、`restore_transaction`、`list_archive` | 仅模拟根写 |
| `skilldock/engine.py` | 扫描刷新、树范围、表格行、搜索/筛选、详情组装、计划/执行/恢复、项目覆盖层、JSON 导出 | 门面 |
| `skilldock/sandbox.py` | 在 `sandbox/` 或临时目录生成模拟环境（含真实 Junction 与断链演示） | 仅沙箱 |
| `skilldock/ui/` | tkinter/ttk 界面（主窗口、预演对话框、归档对话框、选择器、主题） | 不直接写盘 |
| `skilldock/cli.py` / `run.py` | `--scan-only / --json / --seed-sandbox / --sim-root / --archive` 与 GUI 启动 | — |

## 3. 数据模型（`domain/models.py`）

- **Package**：真实技能包。`id = pkg:<origin>:<name>:<sha1(canonical_path)[:8]>`，身份是**规范化真实路径**（`resolve_real` 后），因此同名不同路径是两个包。字段包括 `origin`（public/agent/project/system/external）、`owner_id/owner_label`、`declared_name`、`description`、`version`、`license`、`extra`（frontmatter 其余字段）、`health/health_detail`、`protected`、`visible_agents`（`[{agent_id, agent_name, mode, modes}]`）、`same_name_packages`。
- **SkillEntry**：某个扫描目录下的入口：`kind` ∈ `entity | link | native | protected | unknown`；`link_type` ∈ `junction | symlink | reparse`；`target`；`package_id`；`health`。
- **AgentInfo / ProjectInfo / LibraryInfo**：扫描后的目录状态（`active / absent / empty / needs_verification`）与入口目录存在性。
- **AdaptationMetadata**（预留）：`skill_id + agent_id → support(supported/partial/unknown/unsupported) + tool_constraints + notes + future_adaptation`。配置在 `config/default.json` 的 `adaptation`，UI 详情按可见 Agent 展示；不实现自动改写/注入/路由。
- **Row**：界面表格行（entry 行或 overview 的 package 行）。
- **OperationRequest / OperationPlan / PlanStep / Conflict / ExecutionResult / ArchiveRecord**。
- 健康代码：`ok`、`missing`（缺失）、`broken_link`（断链）、`duplicate_name`（重名）、`target_conflict`（目标冲突）、`out_of_boundary`（越界）、`unknown`（未知）、`protected`（保护项）、`same_name_other`（同名独立，信息级）。

### 健康判定口径

| 代码 | 判定 |
| --- | --- |
| `broken_link` | 链接目标路径不存在（或无法读取链接目标） |
| `missing` | 链接目标存在但无 SKILL.md；或公共库目录无 SKILL.md |
| `duplicate_name` | **同一 Agent 可见集合**（原生发现 + 自有入口）或同一项目/公共库范围内，出现 ≥2 个同名但不同包 |
| `target_conflict` | 链接名与目标目录名不一致；或 Agent 链接指向的包与公共库同名原件不是同一个包 |
| `out_of_boundary` | 项目入口里的链接解析后越出该项目根目录（含中间链接链） |
| `same_name_other` | 非公共包与公共库存在同名但独立的不同包（信息级，不合并、不视作重复）；反向也标注公共包 |
| `unknown` | 目录不含 SKILL.md 且非公共库；或 Agent 链接指向已知根目录之外 |
| `protected` | Codex `.system` 子目录内技能；只读，不纳入可写管理 |

## 4. 扫描算法要点

1. 先扫公共库（按目录名排序），再扫 Agent 自有目录、项目入口目录；所有目录只列直接子项，不递归跟随链接。
2. 对每个入口：
   - 重解析点（`os.path.isjunction` / `os.path.islink` / `FILE_ATTRIBUTE_REPARSE_POINT`）→ 读取一层链接目标 `os.readlink` 并去掉 `\\?\` 前缀；目标存在且有 SKILL.md → 解析真实路径并归类到公共库 / 所属项目 / 所属 Agent / 外部；否则 `broken_link` 或 `missing`。
   - 普通目录有 SKILL.md → 实体包；公共库目录无 SKILL.md → `unknown + missing`；其他目录无 SKILL.md → `unknown`。
   - 受保护子目录（`.system`）内技能 → `protected`，包 `origin=system`。
3. 原生发现：`discovery=native_public` 的 Agent（Codex/DSH）为每个公共库实体生成 `kind=native` 的逻辑行（`agent:<id>:native:<name>`），不创建任何链接。
4. 分析阶段：可见 Agent、重名、目标冲突、同名独立、保护项；入口健康汇总到包。
5. 引用：解析 `docs/codex-skills-guide.md` 的四列表格（section / 可见端 / 适合做什么 / 示例）作为"已知用途"（明确标注不是安装状态真值）；读取各包 SKILL.md 前 32KB 做其他技能名的词边界提及检测，并读取 frontmatter 的 `dependencies / requires / related_skills / subskills / depends_on` 声明字段，作为"文本关联（非运行依赖真值）"。
6. 全量扫描不计算包哈希；`hashing.fingerprint_package` 仅在 `promote` 同名冲突判断与执行阶段按需计算。

## 5. 写入安全模型

### 5.1 模拟根与真实根

- 真实环境：`mode=real`，`Engine.guard=None`，`Planner` 所有计划 `executable=False`，`Engine.execute/restore` 与 `executor.execute_plan` 抛 `RealWriteForbidden`。
- 沙箱：`--sim-root DIR`，`config.load_config(sim_root=...)` 派生沙箱配置，所有路径重定向到 `DIR/home/...`；`Engine._make_guard()` 用**真实配置**生成拒绝列表（真实 `.agents`、各 Agent 技能目录、各项目根、说明书目录、本项目 `config/skilldock/data/tests/docs`），构造 `WriteGuard`。
- `WriteGuard.check(path)`：必须在模拟根内；拒绝目录内；父目录 `resolve_real` 后仍须在模拟根内（防通过 Junction 逃逸）；普通路径最终 `resolve_real` 也须在模拟根内；`check_link_target` 要求链接目标解析后在模拟根内且是已存在目录；`follow_final=False` 用于"只操作链接入口自身"。
- 模拟根不能位于拒绝目录内、不能是磁盘根；`sandbox.seed_sandbox` 只允许在项目 `sandbox/` 或系统临时目录内创建。

### 5.2 事务、归档与回滚

- `Transaction` 持有 undo 栈；每个写原语先 `guard.check` 再执行并登记 undo：
  - `copy_tree` / `rename` / `create_junction` / `remove_link` / `move_to_trash` / `archive_link` / `archive_entity` / `repoint_link` / `write_manifest`。
- 归档布局：`<archive_dir>/<txn_id>/{manifest.json, links/<scope>/<name>, package/<name>, original/<name>, staging/<name>, trash/…}`，其中 `archive_dir = <sim_root>/.skilldock/archive`，位于扫描根之外。
- 执行成功：`commit()` 删除事务 `trash/`，保留归档与 `manifest.json`（`status=committed`）。
- 任一步失败：`rollback()` 逆序执行 undo，返回 `status=rolled_back`（回滚本身有错则为 `failed` 并保留错误）；测试对 `promote` / `migrate` / `delete_public` 的**每一步**注入故障，断言 `home` 目录树快照（路径、类型、链接目标、文件 SHA256）与执行前完全一致。
- 恢复 `restore_transaction`：读取 manifest，按"逆序移除 created（Junction/新建目录/迁移目录移回）→ 逆序还原 archived → 逆序恢复 repointed"执行，成功后 manifest 标记 `restored`；恢复过程同样事务化，故障可回滚回已提交状态。
- manifest 结构：`created: [{path, kind: junction|dir, target?, move_back_to?}]`、`archived: [{archive_path, original_path, kind: link|entity, link_type?, target?}]`、`repointed: [{path, old_target, new_target}]`。

## 6. 操作矩阵

| 操作 | 源要求 | 目标要求 | 步骤（动作） | 归档 / 恢复 |
| --- | --- | --- | --- | --- |
| `bind` | 公共库实体（非保护） | Agent `link_support`、非原生发现、目录存在、目标位置空闲或已指向同一原件 | `create_junction → verify_link → write_manifest` | created=[junction]；恢复移除 Junction |
| `unbind` | 入口 `kind=link`（含断链） | — | `assert_link → archive_link → write_manifest` | archived=[link]；恢复移回 |
| `delete_owned` | Agent 自有 / 项目实体（非公共、非保护、非系统） | — | 每个指向它的链接 `archive_link` → `archive_entity` → `write_manifest` | archived=[links…, entity]；逆序恢复（实体先、链接后） |
| `delete_public` | 公共库实体 | 无越界链接 | 每个链接 `archive_link` → `archive_entity` → `write_manifest`；原生发现 Agent 仅列警告 | archived=[links…, entity]；同名独立副本不动 |
| `promote` | Agent 自有实体 | 公共库无同名冲突 | `assert_absent → stage_copy → verify_hash → rename(staging→public) → verify_hash → archive_entity(原实体) → create_junction(回填) → verify_link → repoint_link(其他指向链接) → write_manifest` | created=[public dir, agent junction] + archived=[original] + repointed；恢复移除回填链接与公共副本、还原原实体 |
| `share` | Agent 自有实体 | 目标 Agent 支持链接、非原生发现、目录存在、无同名冲突 | `assert_absent → create_junction → verify_link → write_manifest` | created=[junction]；原件不动 |
| `migrate` | Agent 自有实体 | 同上 | `assert_absent → rename(A→B, move_back) → assert_skill → create_junction(回填 A) → verify_link → write_manifest` | created=[B dir(move_back_to=A), A junction]；恢复移除 A 链接、B 移回 A |

冲突码（节选）：`native_discovery`、`agent_dir_absent`、`name_conflict`、`target_conflict`、`already_bound`、`not_a_link`、`not_entity`、`not_public`、`use_delete_public`、`protected`、`out_of_boundary`、`project_scope`、`name_conflict`、`already_in_public`、`same_agent`、`public_source`、`real_read_only`、`out_of_sandbox`；严重度 `block / warn / info`。

## 7. 界面模型

- 左树范围：`overview`（包）、`public`（公共库入口）、`agent:<id>`（自有入口 + 原生发现逻辑行 + 保护项）、`project:<id>`（项目入口）、`protected`（全部保护项）。
- 中表行来自 `Engine.rows(scope)` + `Engine.filter_rows(query, status)`；点击表头排序；右键菜单按行能力生成；工具栏按钮按当前选中行解析（总览的包行通过 `_entity_entry_id` 回溯实体入口）。
- 右栏 `Engine.detail(row)` 返回结构化字段、健康、可见 Agent、适配、关联入口、同名独立副本、已知用途、文本关联、预览文本。
- 拖拽：表格 `<ButtonPress-1>/<B1-Motion>/<ButtonRelease-1>` → 松开位置映射左树节点 → `_handle_drop` 生成对应预演计划（公共库 → 提升；Agent 节点 → 绑定/共享或迁移选择；其他给状态提示）。右键与按钮为等价入口。

## 8. 界面主题（浅色 / 深色）

- `skilldock/ui/theme.py`：`LIGHT_PALETTE` / `DARK_PALETTE` 两套 key 完全一致的语义 token；`PALETTE` 与 `SEVERITY_COLORS` 是原地更新的共享字典，其他模块按引用导入后在切换主题时仍然有效。`set_theme(name)` 更新调色板；`apply_theme(root)` 重新配置全部 ttk 样式（Treeview/表头/按钮/Accent/Danger/Entry/Combobox/滚动条/Panedwindow/Sash）并用 `option_add` 设置下拉列表与原生菜单的配色。
- 深色不是反相：深灰层级背景、青绿主强调、琥珀状态提示；`tests/test_theme.py` 校验两套主题 key 一致、深色设计特征（背景亮度、青绿/琥珀色相、与浅色 token 均不同）及关键前景/背景对比度（>4.5 / 7.0）。
- `skilldock/ui/preferences.py`：主题偏好文件 `ui_preferences.json`，真实环境位于 `<项目>/data/`（已 gitignore），沙箱位于 `<sim>/.skilldock/`；原子写入（`.tmp` + `os.replace`）；读取失败/非法值回退默认浅色；`resolve_initial_theme` 优先级：显式 `--theme` > 已保存偏好 > 默认浅色。
- `skilldock/ui/widgets.py`：`ThemedMenu` 用无边框 Toplevel + Label 自绘弹出菜单（Windows 原生 `tk.Menu` 忽略背景/前景色）；API 兼容 `add_command / add_separator / index("end") / tk_popup / grab_release / destroy`，支持 Esc、点击外部关闭。
- 切换流程：`SkillDockApp.toggle_theme()`（`after_idle` 调度，避免在按钮回调内销毁自身）→ `apply_theme_mode()` 更新调色板、保存偏好 → `_rebuild_ui()` 保存当前范围/搜索词/状态筛选/选中行，销毁并重建主容器 `self.container`（树、表格、详情、搜索、菜单、状态栏全部按新 token 重建），重新套用样式并恢复状态。对话框（预演、归档、选择器）以当前主题新建，颜色同样只取自 `PALETTE`。系统原生 `messagebox`/`filedialog` 由 Windows 绘制，不随应用主题变化。
- 主题偏好只写入 SkillDock 数据目录，不触碰真实技能目录；未改变任何只读保护逻辑（Scanner/Planner/Executor/WriteGuard 均未改）。

## 9. 可扩展点（后续）

- **同技能跨客户端适配层**：`AdaptationMetadata` 已预留 `skillId + agentId`；后续可评估独立规则文件或生成明确标记的派生技能包（不修改公共原件），并跟踪来源、版本、差异。
- **扫描缓存 / 增量刷新**：目前真实扫描 ~1.3s；可在包级缓存 SKILL.md 元数据与引用。
- **崩溃恢复 journal**：当前回滚在进程内完成；后续可把 undo 日志落盘实现进程被杀后的恢复与启动清理。
- **更多客户端 / 项目入口目录**：改 `config/default.json` 与适配器即可。
