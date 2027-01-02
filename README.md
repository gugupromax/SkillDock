# SkillDock · Windows 跨客户端技能管理器

在一个窗口搜索技能、查看用途和可见客户端，管理公共库、项目技能和客户端链接。

**0.4.0 正式版**　[下载 Windows x64 便携包](https://github.com/gugupromax/SkillDock/releases/download/v0.4.0/SkillDock-0.4.0-win64-portable.zip) · [发布说明与校验文件](https://github.com/gugupromax/SkillDock/releases/tag/v0.4.0) · [安装与分配指南](docs/安装与分配.md)

- **查找技能**　按名称、用途、分类或客户端筛选，查看使用示例、入口位置和健康状态。
- **按需分配**　从本地目录、ZIP 或公开 GitHub 仓库安装技能。也可以把公共库原件批量迁入独立原件库，按客户端建立目录链接。
- **撤销迁移**　右键独立原件库可整批恢复公共库迁移。技能内容有变化或原位置被占用时，恢复会停止。

> 浏览和刷新不会修改技能。确认执行会改变本机文件或链接。首次迁移请先备份，选一个技能试用，并在客户端新会话中核对结果。彻底删除无法从归档恢复。

本版未签名，仅在本机 Windows 11 隔离环境验证，未跨机验收。独立原件库的日常自动备份尚未启用，迁移前请先做[离线备份](docs/独立原件库离线备份.md)。

## 下载即用（Windows 便携版，不需要装 Python）

拿到便携包和同名 `.sha256` 校验文件后，按以下步骤试用。

1. 校验（可选）：`certutil -hashfile SkillDock-0.4.0-win64-portable.zip SHA256`，与 `.sha256` 里的值比对；
2. 解压到任意**可写**目录（如 `D:\Tools\SkillDock`），双击 `SkillDock\SkillDock.exe` 即可；
3. 解压后目录里自带 Python 运行时与 tkinter，**不需要**本机装 Python。本地管理可离线使用，从 GitHub 安装需要联网；
4. 首次试用可先查看操作预览，关闭窗口即可取消。

便携版说明：

- 数据（主题偏好 `ui_preferences_rc.json`、项目覆盖层、归档）写在 `%LOCALAPPDATA%\SkillDock\`，独立原件库的备份保存在该库的 archive 子目录；
- 本机真实项目路径可放在 `SkillDock\config\local.json`（覆盖内置示例配置，格式见下文「配置」）；也可在界面里"添加项目扫描根"；
- 便携版是**未签名**的 PyInstaller 程序，Windows SmartScreen 可能提示"未知发布者"。请先核实文件来源与校验值；
- 命令行同样可用（在 cmd/PowerShell 里调用 `SkillDock.exe --scan-only` / `--sim-root` / `--self-test` 等，会附着到当前控制台输出）；
- 勾选状态筛选框旁的「隐藏内置」可从列表中过滤系统内置技能，取消勾选即可恢复。表格右上方可按技能分类筛选。自动分类按主要任务归入一个大类，有明确第二项任务时最多增加一个能力标签。工具与套件另行标注。列表分类列固定显示主分类。下拉筛选及计数默认只看主分类，勾选「含辅助」后也会匹配辅助标签。搜索始终包含所有标签。分类结果不写入技能文件。按 F5 在后台刷新。选中技能可查看原始描述、中文用途参考和使用示例。说明书优先，其次按名称匹配内置参考。遇到同名副本，请核对当前 SKILL.md。未收录的技能提供通用提问示例。

钉钉技能可搜索「钉钉 CLI」，或勾选「含辅助」后按标签筛选。「钉钉官方套件」依据已知分产品技能名与 dws 依赖识别，仅表示套件归类，不验证本地文件版本或签名。dingtalk-unified 仅标注「钉钉 CLI」。

## 手动标签

选中技能后点右侧「编辑标签」，也可以右键编辑。输入自定义名称，用逗号分隔，首个标签为主标签。Ctrl 或 Shift 多选后可批量追加、移除、恢复自动分类。表格内 Ctrl+A 全选当前结果，Ctrl+T 打开标签编辑器。手动标签优先，全部移除会显示「未分类」。恢复自动分类将清除该技能的手动覆盖。

便携版将标签存放在 %LOCALAPPDATA%\SkillDock\skill-tags.sqlite3，模拟模式独立保存。标签按原件路径识别，链接与原件共享标签，同名独立副本不共享。原件搬到新路径后需要重新标注。标签不会改写 SKILL.md。主界面仅标明沙箱和只读等特殊状态，真实变更仍需逐次确认。

## 开发者从源码运行

| 项 | 要求 |
| --- | --- |
| 系统 | Windows 10 / 11（依赖 NTFS Junction 与标准库 `_winapi`，Linux/macOS 不在范围） |
| Python | 3.12 及以上，使用 Windows 目录链接检测接口 |
| tkinter | 需要；`python.org` 官方安装包默认自带（若提示缺 `tkinter`，重新运行安装包并勾选 tcl/tk） |
| 第三方包 | 无需 `pip install`：核心只用标准库；`PyYAML` 若缺失会自动退回内置的正则解析 |
| 网络 | 不需要（无更新检查、无遥测、无 AI 接口） |

安装后自检：

```powershell
python --version                  # 应 >= 3.12
python -c "import tkinter; print(tkinter.TkVersion)"
```


## 配置：示例与本机覆盖

- `config/default.json` 是**脱敏示例**（项目根目录为 `E:\path\to\...` 占位，可直接运行看真实技能盘点，只是"项目"节点为空）。
- 本机真实项目路径、说明书路径写在 `config/local.json`（同目录，**已 gitignore**，会递归覆盖 `default.json` 的同名键）：

```json
{
  "projects": [
    {"id": "my-project", "name": "我的项目", "root": "D:\\work\\my-project",
     "entry_dirs": [{"agent_id": "codex", "rel_path": ".agents\\skills", "label": ".agents/skills"}]}
  ],
  "references": {"codex_guide": "D:\\docs\\codex-skills-guide.md"}
}
```

- 也可在界面里用"添加项目扫描根"直接登记项目（写入 `data/user_projects.json`，同样是本机数据，不入库）。

## 快速开始

重置只接受由新版创建并带有身份标记的沙箱。旧版目录请保留，另选空目录。恢复操作会核对目录内容、空文件夹及链接指向，发现改动或旧记录缺少必要指纹时停止。提升操作复制普通文件、依赖目录和空目录，遇到嵌套链接或超出文件数上限会拒绝。

```powershell
cd .\SkillDock

# 1) 只读盘点（不启动界面、不写任何真实目录）
& python run.py --scan-only
& python run.py --scan-only --json data\latest_scan.json

# 2) 启动桌面界面（真实环境，逐次确认）
& python run.py

# 3) 生成可丢弃的模拟沙箱（含真实 Windows Junction），然后在沙箱中演练执行/恢复
& python run.py --seed-sandbox sandbox\trial-020 --reset
& python run.py --sim-root sandbox\trial-020

# 3b) 主题：界面顶栏右侧可一键切换 浅色 <-> 深色（自动记住偏好）；也可命令行指定
& python run.py --theme dark

# 4) 运行全部测试（全部使用系统临时目录，不触碰真实技能目录）
& python -m unittest discover -s tests -t . -v
```

> 运行 `run.py --sim-root sandbox\trial-020` 时，只有 `sandbox\trial-020` 内的模拟目录可写；真实技能目录、客户端配置、项目资料始终只读。

### 自检与打包（维护者）

```bat
:: 后台自检（不打开可见窗口）：真实只读扫描 + 沙箱 bind/delete_public/回滚 + 深色主题切换
python run.py --self-test

:: 构建 Windows 便携版（需要 PyInstaller，仅打包时用）
python scripts\build_portable.py

:: 干净环境验证：解压 zip 到临时目录、剥离 Python 环境变量后跑 --scan-only / --self-test / 空用户目录
python scripts\verify_portable.py
```

产物：`dist\SkillDock\SkillDock.exe`（解压即用目录）、`dist\SkillDock-<版本>-win64-portable.zip`、同名 `.sha256`。

## 浅色 / 深色主题

- **切换**：界面顶栏右侧“切换到深色 / 切换到浅色”按钮，或启动参数 `--theme light|dark`；启动时按“`--theme` > 已保存偏好 > 默认深色”决定主题。
- **记忆偏好**：写入 SkillDock 自己的数据目录，不触碰真实技能目录：
  - 真实环境：`data\ui_preferences_rc.json`（已 gitignore）
  - 模拟沙箱：`sandbox\trial-020\.skilldock\ui_preferences_rc.json`
  - 内容形如 `{"theme": "dark", "updated_at": "..."}`；文件缺失/损坏/取值非法时自动回退深色，不崩溃。
- **深色设计（不是反相）**：深灰层级背景（窗口 `#101318` < 状态栏 `#131820` < 面板 `#171C24` < 奇数行 `#1A2029`）、青绿主强调（`#2DD4BF / #5EEAD4`，填充按钮 `#0F766E`）、琥珀色状态提示（`#FBBF24` on `#3A2A0E`）、深青绿选中态（`#134E4A`）、更深一档的 SKILL.md 只读预览底色（`#0D1218`）。
- **统一范围**：左树、中央表格（表头/行/选中/奇数行/健康色）、右侧详情与预览、搜索框与筛选下拉（含下拉列表配色）、自绘右键菜单 `ThemedMenu`（Windows 原生 `tk.Menu` 会忽略颜色）、顶栏与按钮、预演对话框、归档与恢复对话框、Agent 选择与共享/迁移选择对话框、状态栏。所有控件颜色只取自 `skilldock/ui/theme.py` 的 `PALETTE` 语义 token（两套主题 key 完全一致，测试校验对比度）。
- **切换实现**：沿用 tkinter/ttk，不重写架构。切换时更新共享调色板并重建主窗口容器（保留当前范围、搜索词、状态筛选、排序、选中行），随后重新套用 ttk 样式；对话框在下次打开时使用当前主题。
- 系统原生的 `messagebox` / 文件夹选择框由 Windows 绘制，不随应用主题变色（已知限制）。
- 模拟测试：`tests/test_sandbox_regression.py`（9 项，种子沙箱 + 真实 Junction 全流程 + 回滚快照比对）与 `scripts/run_sandbox_drill.py`（8 步可视化演练，默认结束时重置干净沙箱）。
- 深色主题已通过 7 项真实 Tk GUI 测试（浅/深控件颜色、ttk Style、顶栏按钮真实切换、切换后范围/搜索/筛选/选中行保持、偏好重启、预演/归档/选择对话框与 ThemedMenu 配色）；深色截图 `dark_01~dark_09` 因当前环境禁止屏幕抓取（截图脚本被安全策略拦截）尚未生成，可在允许截屏的桌面运行 `scripts\capture_screenshots.py --dark` 生成。

## 界面与功能

| 区域 | 内容 |
| --- | --- |
| 左栏树 | 总览（全部技能）、公共库、按 Agent（Codex / DSH / WorkBuddy / Antigravity / Claude Code / 豆包工作）、项目（可手动添加/移除扫描根）、Codex 系统内置（受保护，仅可查看，优先展示中文用途与示例） |
| 中央表格 | 名称、中文用途/原描述、类型（实体 / 链接 / 原生发现 / 保护项 / 未知）、来源、可见 Agent、健康状态；支持点击表头排序、搜索、状态筛选、F5 刷新 |
| 右侧详情 | 真实位置、入口类型与链接目标、来源、版本/许可、健康状态与说明、可见 Agent（逻辑可见性）、适配元数据（预留）、关联入口、同名独立副本、原始描述、用途参考、使用示例与来源、SKILL.md 只读预览 |
| 操作 | 详情区「操作」、右键菜单、基础拖拽（表格行 → 左侧节点）三套等价入口，统一打开“确认操作”对话框 |
| 预演对话框 | 展示操作摘要、冲突/警告/提示、逐步执行计划、受影响入口与 Agent、归档清单路径；无阻塞冲突的管理计划可确认执行 |
| 归档与恢复 | 列出每次事务的归档清单，按事务逆序恢复到原位置 |

健康状态明确标识：**正常、缺失、断链、重名、目标冲突、未知、保护项、越界、同名独立**（同名独立为信息级，不视为重复）。

## 支持的操作（本机与沙箱分开管理）

| 操作 | 语义 |
| --- | --- |
| 绑定 `bind` | 公共原件 → 支持逐技能链接的 Agent：创建 Junction，**不复制文件**；原生发现客户端（Codex/DSH）给出阻塞说明，不伪造逐技能开关 |
| 解除入口 `unbind` | 只把链接入口自身移入归档区，**不删除、不修改目标**；断链清理同样适用 |
| 删除独立原件 `delete_owned` | 客户端或已登记项目内的独立原件：先列出并归档所有指向它的已登记链接，再归档实体 |
| 删除公共原件 `delete_public` | 先列出所有链接入口与原生发现 Agent；先归档链接、再归档公共实体；原生发现仅提示逻辑不可见（无链接可删、不改 AGENTS.md/客户端规则）；同名独立副本不受影响 |
| 提升到公共库 `promote` | Agent 独有实体 → 复制完整原件到暂存区 → 逐文件 SHA256 校验 → 移入公共库 → 归档原实体 → 原位置回填 Junction 指向公共库 |
| 共享 `share` | Agent → Agent：不移动原件，仅在目标 Agent 目录创建 Junction 指向源原件 |
| 迁移 `migrate` | Agent → Agent：移动原件到目标 Agent，并在原位置回填 Junction 指向新位置；失败时尝试回滚 |
| 迁移到项目（to_project） | 公共库或其他项目 → 指定项目入口，按原件去重，整批校验、归档和恢复 |

### 项目专属

项目列表默认按原件合并，勾选「展开入口」可查看每条路径。一个实体可以有多个客户端链接，链接共用该实体。未识别的入口和断链仍单独列出。

按 Ctrl 或 Shift 多选，右键选择「批量迁移到项目」。每个原件只处理一次，即使只选中其一个链接，也会同时处理已登记的其他关联链接。目标仅建立选中的一个客户端入口，不会重建其他客户端链接。不同原件同名时阻止整批迁移。归档恢复以整批为单位，包含原项目内的链接关系。

在公共库或项目内选中单个技能，点「操作 → 迁移到项目」，或拖到左侧项目。可直接点「＋ 添加项目」选择项目根目录，系统会选中新增或已登记的项目。取消迁移不会撤销项目登记。选择客户端入口后查看迁移计划。检查路径、关联入口和受影响客户端，确认后执行。项目可在其他本地分区，目标目录存在同名项时停止。迁移操作不会修改客户端规则，也不会关闭当前会话。请在项目中新开会话核验实际加载，项目目录可能由多个工具共同读取。路径关联的手动标签不会自动迁移。

如需撤销，保留项目登记，在「归档与恢复」中选中这次迁移并恢复。程序检查副本内容、原路径占用和关联链接。已编辑的项目副本不会被覆盖。若项目归入版本控制，提交前注意检查新增的技能文件。

### 本机操作范围

常规操作限于当前用户公共库及已配置客户端标准技能目录的单个入口。迁移到项目和对应的恢复可额外操作指定项目的标准入口。系统内置、插件、整个目录重定向和未知路径受保护。共享链接指向同一原件，任一端编辑都会改变原件。原生发现没有独立链接可以解绑。

暂时归档移入 %LOCALAPPDATA%\SkillDock\archive，恢复时检查变更，新增依赖请先逆序撤销。不要手动清理归档。只核对已登记的扫描范围，未登记的外部引用可能受影响。操作期间请勿同时编辑技能。强制结束、断电后需检查目录与归档，未实现崩溃自动恢复。

命令行 --scan-only 不执行变更。需要保留只读桌面时，在本机 local.json 中设置 {"policy":{"allow_real_mutations":false}} 并重新启动。不会修改客户端配置、账号或权限。变更后新建会话核实客户端是否实际加载。

## 安全边界

- 只读扫描不修改技能。管理操作只处理计划内的技能与入口，不修改客户端配置/规则、系统权限、插件、连接器、账号或业务数据；不执行任何 SKILL.md 指令或技能脚本；不恢复已卸载工具；不推送远程仓库。
- 扫描不递归跟随 Junction / 符号链接；同名不推断同内容（包身份 = 规范化真实路径）；哈希只在提升/同名冲突判断时按文件计算。
- 插件缓存、内置 `.system`、历史备份不纳入可写管理；未知/缺失项明确只读。
- 模拟沙箱只允许创建在项目 `sandbox/` 或系统临时目录内，可随时丢弃。

## 早期版本截图（模拟数据）

> 仓库只放**模拟沙箱**截图（技能名均为虚构的 alpha/beta/gamma）。真实环境截图含本机技能清单与路径，仅本机保留，不入库（`docs/screenshots/*_real_*.png` 已 gitignore）。

| 文件 | 说明 |
| --- | --- |
| [05_sim_overview.png](docs/screenshots/05_sim_overview.png) | 模拟沙箱总览 |
| [06_sim_workbuddy_broken_link.png](docs/screenshots/06_sim_workbuddy_broken_link.png) | 沙箱断链识别 |
| [07_sim_delete_public_plan.png](docs/screenshots/07_sim_delete_public_plan.png) | 沙箱删除公共原件预演（列出受影响 Agent 与原生发现） |
| [08_sim_after_delete_public.png](docs/screenshots/08_sim_after_delete_public.png) | 沙箱执行 delete_public 后（链接与公共实体均已归档） |
| [09_sim_archive_dialog.png](docs/screenshots/09_sim_archive_dialog.png) | 归档与恢复对话框 |

## 目录结构

```
SkillDock
├── run.py                     # 启动入口
├── config/default.json        # 真实环境路径、Agent 规则、项目扫描根、适配元数据种子
├── skilldock/
│   ├── domain/models.py       # 数据模型（Package/SkillEntry/OperationPlan/AdaptationMetadata…）
│   ├── adapters/              # 公共库 / Agent / 项目目录规则
│   ├── scanner.py             # 只读扫描与健康分析
│   ├── metadata.py            # SKILL.md 头部解析、Codex 说明书解析、文本关联
│   ├── planner.py             # 干运行计划与冲突检查
│   ├── filesystem.py          # WriteGuard / Transaction / Junction 原语
│   ├── executor.py            # 沙箱执行、归档清单、恢复
│   ├── engine.py              # UI/CLI 门面
│   ├── sandbox.py             # 模拟沙箱种子
│   ├── cli.py / __main__.py
│   └── ui/                    # tkinter 界面（app / dialogs / theme / preferences / widgets；不直接操作文件系统）
├── tests/                     # unittest 测试（全部临时目录 + 真实 Junction）
├── scripts/capture_screenshots.py
├── docs/                      # 架构说明 + 截图
├── sandbox/                   # 运行时沙箱（gitignore，可丢弃）
└── data/                      # 运行时扫描导出/项目覆盖层（gitignore）
```

## 文档

- [PROJECT_STATE.md](PROJECT_STATE.md)：当前状态、已实现/待实现/风险、验证记录
- [HANDOFF.md](HANDOFF.md)：给 Codex 的接手说明、测试命令与结果、重点文件索引
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：模块职责、数据模型、操作矩阵、安全模型
- [AGENTS.md](AGENTS.md)：本仓库开发约束
