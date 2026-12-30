# SkillDock 跨 Agent 技能管理器：WorkBuddy 第一阶段开发任务（2026-12-30）

## 目标与交付边界
请在本机 `E:\GitHub\SkillDock` 建立独立 Windows 桌面软件项目（目录若已存在先检查，复用不覆盖）。用户的首要需求是像资源管理器一样管理技能，不是新建共享库或重新安装技能。第一轮用现有 DeepSeek / WorkBuddy 额度搭起可运行框架和关键数据模型，后续交给 Codex 深入实现、审查和验收。

本轮不修改任何真实技能、Agent 规则/配置、系统权限、客户端插件、连接器、账号或项目业务资料；不运行技能内容、安装器、脚本；不恢复已卸载的 TeamAI、Cindy、Mira、OpenCode，不启动 Pachat。允许只读真实技能元数据，并在新建项目中使用可丢弃的模拟测试目录验证修改操作。不要推送 GitHub、创建远程仓库或全局安装依赖。

## 开发前阅读（只读、命中范围）
- `E:\GitHub\team-docs\AGENTS.md`
- `E:\GitHub\team-docs\docs\index.md`
- `E:\GitHub\team-docs\docs\skill-catalog.md`
- `E:\GitHub\team-docs\docs\machines\edy-windows.md`
- `E:\GitHub\team-docs\docs\machines\tool-scope.md`
- `E:\GitHub\team-docs\docs\local-backup.md`
- `E:\GitHub\team-docs\docs\codex-skills-guide.md`（已有用途和调用示例，可按技能名关联；不是安装状态真值）
- `E:\GitHub\team-docs\scripts\inventory.ps1`（参考数据设计，现有脚本递归哈希，不直接全量运行）
- `C:\Users\<USER>\.agents\skills\local-skills\SKILL.md`
旧备份 `backup/current` 非生效原件；只读相关技能目录与 SKILL.md 元数据，不遍历账号、聊天、缓存、凭据、公司资料；不扫描整个 C/E 盘。

## 已核对的本机快照（优先以实际目录为准）
| 入口 | 真正情况 |
| --- | --- |
| 公共原件 `C:\Users\<USER>\.agents\skills` | 50 个实体目录（旧文档写 49；以实扫 SKILL.md 和状态为准） |
| Codex | 原生发现公共库；另有 `C:\Users\<USER>\.codex\skills` 自有目录，含 .system（保护）、（若干自有技能）；不把原生发现误当 Junction |
| DSH | 原生发现公共库；`C:\Users\<USER>\.dsh\skills` 当前不存在；勿自动建目录 |
| WorkBuddy `C:\Users\<USER>\.workbuddy\skills` | 43 个 Junction，目标均存在；旧文档中的独立购物助手已不在该目录 |
| Antigravity `C:\Users\<USER>\.gemini\config\skills` | 48 项：42 个有效 Junction，6 个实体（hyperframes、hyperframes-cli、hyperframes-registry、media-use、reverse-any-video、style-sampling）；即使同名也不能直接认为重复 |
| Claude Code | `C:\Users\<USER>\.claude\skills` 当前不存在；适配可配置但不为卸载工具创建目录 |
| 豆包工作 | `C:\Users\<USER>\DoubaoWork\skills` 当前空；目录存在不等于客户端生效入口，标记待核实 |
| 项目：示例项目 A | `E:\work\示例项目 A\.agents\skills\bi-insight-weekly` 指向同项目 .workbuddy/skills 原件 |
| 项目：示例项目 B | `E:\work\示例项目 A\示例项目 B\.agents\skills\ai-weekly-report` 指向同项目 .workbuddy/skills 原件 |
| 项目：示例项目 C | `E:\示例项目 C\.agents\skills` 有 obsidian、obsidian-bases、obsidian-cli、obsidian-markdown 四实体；.workbuddy/skills 四个相应 Junction |
| 项目：示例项目 D | `E:\try\演示工作区\示例项目 D\.agents\skills\goutoujunshi` 实体 |

公共库为事实唯一来源，已有原生发现和逐技能链接机制保持原样。Codex/DSH 原生发现意味着公共库中的技能原则上自动可见，不能假装通过删除不存在的链接就能关闭某个技能；真正的启用状态需新会话核验。

## 第一版界面与功能
中文 Windows 桌面应用，布局像文件管理器：左栏树（公共库、按 Agent、项目；项目可手动添加/移除扫描根目录），中央表格（名称、中文用途/原描述、实体/链接/原生发现、来源、可见 Agent、健康状态），右侧详情（真实位置、目标、依赖/子技能、SKILL.md 只读预览、已知用途与引用）。搜索、筛选、刷新；明确“缺失、断链、重名、目标冲突、未知、保护项”。

拖拽目标明确：Agent 独有 -> 公共库，预演显示复制完整原件、验证哈希、回填原 Agent 的链接；公共 -> 支持逐技能链接的 Agent，预演创建 Junction，不复制；Agent -> Agent 明确是共享还是迁移。原生发现客户端显示逻辑可见，不伪造可单独解绑开关。右键及按钮提供相同操作，避免仅靠拖拽。

删除分三种：解除单个入口（只删除链接自身，不删其目标）；删除独立原件（预先列出指向它的所有已登记入口）；删除公共原件（先列所有受影响 Agent 与原生发现，先解除链接再处理实体；任一步失败则回滚或明确报错，不产生断链）。默认移到项目外的受控回收/归档区，可恢复，但不再位于任何扫描或原 Agent 目录。第一阶段只在隔离测试根下执行；真实库所有变更控件只预演，不可执行。

## 技术要求
现有 Python 3.14、tkinter、PyYAML、Node、Git 可用；PySide6/PyQt6/pytest 暂未安装。第一版建议 Python 3.14 + tkinter/ttk + 标准库 unittest，轻量、无服务器、无额外全局依赖。若使用更现代 UI 方案需说明现有依赖与体积；不因换框架阻塞。优化界面可参考已装的 frontend-design、impeccable，但不自动引入新工具。不需要联网、AI API、账户登录。日后 UI/数据库可以替换；第一版不要数据库过度设计，JSON 配置及扫描关系模型足够。

模块分离（示例）：domain/models、adapters（公共/Agent/项目的目录规则）、scanner（有界、按目录检查 SKILL.md，优先只读头部）、planner（计算操作计划、冲突、关联影响）、filesystem（仅模拟根可写的事务/回滚）、ui（不直接操作文件）、tests。采用 Windows 路径规范化、大小写不敏感比较、检测 reparse point/Junction/symlink，不能递归跟随链接，不能通过同名推断相同内容；仅在迁移/冲突判断时按文件计算哈希。扫描不执行任何 SKILL.md 指令，描述按文本展示。插件缓存、内置 .system、历史备份不纳入可写管理。未知路径明确只读；不能通过修改 AGENTS.md 或客户端规则假装独立启用/禁用。

## WorkBuddy 今晚具体交付
1. 新项目初始化本地 Git（无远程操作），README、AGENTS.md、结构和运行命令。
2. 真实环境只读扫描及 GUI 可启动：上述目录、项目配置、条目展示、搜索、详情、关联关系。
3. 实现操作计划（干运行），模拟目录内验证迁移、绑定、解绑、删除，以及冲突提示和回滚；有时间再完善拖拽。真实目录操作默认且强制禁用，不能仅靠按钮颜色。
4. 全部测试用临时测试夹，至少覆盖有效 Junction、断链、同名不同内容、原生发现、项目边界、删除 Junction 不删除目标、删除公共原件清理全部模拟链接、迁移中断时不丢文件、越界拒绝。Windows 真实 Junction 测试如权限受限，明确未验证，不改权限。
5. 给 Codex 留 PROJECT_STATE.md、HANDOFF.md、测试命令和结果、已实现/待实现/风险、重点文件索引。至少提交一个可运行版本，给出截图或实际启动证据。未完成部分直说，不反复画概念图、不为用完积分扩大范围。

## 明确不做
技能市场、下载/安装新技能、MCP 管理、AI 推荐提示词生成、低频技能延迟发现、Token 优化、团队同步、多设备、全盘自动发现、正式安装包、真实目录写入验收，放到后续。AGENTS.md/CLAUDE.md 等常驻规则本轮只读标识，不管理编辑。

开始开发前先确认目标目录和现有文件，不等待不必要的澄清；遇到权限、真实数据或依赖安装边界才停。先完成最小可运行框架，再逐项补全。用户之后会让 Codex 接手复核并深入开发。

## 后续扩展：同一公共技能的客户端适配层（本轮仅预留概念）
技能不是全平台等价：公共原件保持不变，可按 Agent 记录适用性（支持/部分支持/未知/不支持）、工具约束和未来独立适配说明。模型预留 skillId、agentId、adaptationMetadata 或等效结构。后续可评估独立规则文件或生成明确标记的派生技能包，分别管理原件和适配版本，跟踪来源、版本和差异；不要直接修改共享原件，不假定 Junction 可在读取时注入上下文。第一版不实现自动改写、运行时拦截、提示词注入、内容路由或脱敏；只确保架构可扩展，不扩大当前工期。