# SkillDock · 跨 Agent 技能管理器（第一版）

像资源管理器一样盘点和管理本机跨客户端技能：**真实环境只读盘点 + 操作预演**，所有写入只在隔离的**模拟沙箱**中演练，可回滚、可恢复。

- 运行环境：Windows 10/11 + Python 3.10 及以上（开发与测试用 3.14）+ tkinter/ttk；PyYAML 可选；无服务器、无数据库、无需 `pip install`、无需联网。前置条件与命令见下。
- 当前版本：`0.1.0`（第一阶段 / WorkBuddy 交付，2026-12-30）。
- 交接入口：[PROJECT_STATE.md](PROJECT_STATE.md) · [HANDOFF.md](HANDOFF.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [AGENTS.md](AGENTS.md)

## 下载即用（Windows 便携版，不需要装 Python）

前往 [GitHub Releases](https://github.com/gugupromax/SkillDock/releases) 下载 `SkillDock-0.1.0-win64-portable.zip`（约 12 MB）与同名 `.sha256` 校验文件：

1. 校验（可选）：`certutil -hashfile SkillDock-0.1.0-win64-portable.zip SHA256`，与 `.sha256` 里的值比对；
2. 解压到任意**可写**目录（如 `D:\Tools\SkillDock`），双击 `SkillDock\SkillDock.exe` 即可；
3. 解压后目录里自带 Python 运行时与 tkinter，**不需要**本机装 Python，也不需要联网；
4. 首次启动按真实环境只读模式打开：能盘点本机已有的技能目录；所有"执行"按钮只在模拟沙箱里可用。

便携版说明：

- 数据（主题偏好 `ui_preferences.json`、项目覆盖层、归档）写在 `%LOCALAPPDATA%\SkillDock\`，不写真实技能目录；
- 本机真实项目路径可放在 `SkillDock\config\local.json`（覆盖内置示例配置，格式见下文「配置」）；也可在界面里"添加项目扫描根"；
- 便携版是**未签名**的 PyInstaller 程序，Windows SmartScreen 可能提示"未知发布者"，选"更多信息 → 仍要运行"；
- 命令行同样可用（在 cmd/PowerShell 里调用 `SkillDock.exe --scan-only` / `--sim-root` / `--self-test` 等，会附着到当前控制台输出）；
- 本次发布为**首个公开测试版（v0.1.0-beta.1）**，真实目录写入仍被强制禁用。

## 前置条件

| 项 | 要求 |
| --- | --- |
| 系统 | Windows 10 / 11（依赖 NTFS Junction 与标准库 `_winapi`，Linux/macOS 不在范围） |
| Python | **需要**，3.10 及以上（开发与测试用 3.14。本项目是 Python 桌面程序，尚未打包成独立 exe） |
| tkinter | 需要；`python.org` 官方安装包默认自带（若提示缺 `tkinter`，重新运行安装包并勾选 tcl/tk） |
| 第三方包 | 无需 `pip install`：核心只用标准库；`PyYAML` 若缺失会自动退回内置的正则解析 |
| 网络 | 不需要（无更新检查、无遥测、无 AI 接口） |

安装后自检：

```powershell
python --version                  # 应 >= 3.10
python -c "import tkinter; print(tkinter.TkVersion)"
```

> 不想装 Python：直接下载 Releases 里的 Windows 便携版 zip（见上节「下载即用」），解压双击 `SkillDock.exe`。源码运行才需要下面的 Python 环境。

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

```powershell
cd E:\GitHub\SkillDock

# 1) 只读盘点（不启动界面、不写任何真实目录）
& python run.py --scan-only
& python run.py --scan-only --json data\latest_scan.json

# 2) 启动桌面界面（真实环境：只读盘点 + 操作干运行预演，执行被强制禁用）
& python run.py

# 3) 生成可丢弃的模拟沙箱（含真实 Windows Junction），然后在沙箱中演练执行/恢复
& python run.py --seed-sandbox sandbox\demo --reset
& python run.py --sim-root sandbox\demo

# 3b) 主题：界面顶栏右侧可一键切换 浅色 <-> 深色（自动记住偏好）；也可命令行指定
& python run.py --theme dark

# 4) 运行全部测试（全部使用系统临时目录，不触碰真实技能目录）
& python -m unittest discover -s tests -t . -v
```

> 运行 `run.py --sim-root sandbox\demo` 时，只有 `sandbox\demo` 内的模拟目录可写；真实技能目录、客户端配置、项目资料始终只读。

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

- **切换**：界面顶栏右侧“切换到深色 / 切换到浅色”按钮，或启动参数 `--theme light|dark`；启动时按“`--theme` > 已保存偏好 > 默认浅色”决定主题。
- **记忆偏好**：写入 SkillDock 自己的数据目录，不触碰真实技能目录：
  - 真实环境：`E:\GitHub\SkillDock\data\ui_preferences.json`（已 gitignore）
  - 模拟沙箱：`sandbox\demo\.skilldock\ui_preferences.json`
  - 内容形如 `{"theme": "dark", "updated_at": "..."}`；文件缺失/损坏/取值非法时自动回退浅色，不崩溃。
- **深色设计（不是反相）**：深灰层级背景（窗口 `#101318` < 状态栏 `#131820` < 面板 `#171C24` < 奇数行 `#1A2029`）、青绿主强调（`#2DD4BF / #5EEAD4`，填充按钮 `#0F766E`）、琥珀色状态提示（`#FBBF24` on `#3A2A0E`）、深青绿选中态（`#134E4A`）、更深一档的 SKILL.md 只读预览底色（`#0D1218`）。
- **统一范围**：左树、中央表格（表头/行/选中/奇数行/健康色）、右侧详情与预览、搜索框与筛选下拉（含下拉列表配色）、自绘右键菜单 `ThemedMenu`（Windows 原生 `tk.Menu` 会忽略颜色）、顶栏与按钮、预演对话框、归档与恢复对话框、Agent 选择与共享/迁移选择对话框、状态栏。所有控件颜色只取自 `skilldock/ui/theme.py` 的 `PALETTE` 语义 token（两套主题 key 完全一致，测试校验对比度）。
- **切换实现**：沿用 tkinter/ttk，不重写架构。切换时更新共享调色板并重建主窗口容器（保留当前范围、搜索词、状态筛选、排序、选中行），随后重新套用 ttk 样式；对话框在下次打开时使用当前主题。
- 系统原生的 `messagebox` / 文件夹选择框由 Windows 绘制，不随应用主题变色（已知限制）。
- 模拟测试：`tests/test_sandbox_regression.py`（9 项，种子沙箱 + 真实 Junction 全流程 + 回滚快照比对）与 `scripts/run_sandbox_drill.py`（8 步可视化演练，默认结束时重置干净沙箱）；完整套件 118 项。
- 深色主题已通过 7 项真实 Tk GUI 测试（浅/深控件颜色、ttk Style、顶栏按钮真实切换、切换后范围/搜索/筛选/选中行保持、偏好重启、预演/归档/选择对话框与 ThemedMenu 配色）；深色截图 `dark_01~dark_09` 因当前环境禁止屏幕抓取（截图脚本被安全策略拦截）尚未生成，可在允许截屏的桌面运行 `scripts\capture_screenshots.py --dark` 生成。

## 界面与功能

| 区域 | 内容 |
| --- | --- |
| 左栏树 | 总览（全部技能）、公共库、按 Agent（Codex / DSH / WorkBuddy / Antigravity / Claude Code / 豆包工作）、项目（可手动添加/移除扫描根）、保护项（只读） |
| 中央表格 | 名称、中文用途/原描述、类型（实体 / 链接 / 原生发现 / 保护项 / 未知）、来源、可见 Agent、健康状态；支持点击表头排序、搜索、状态筛选、F5 刷新 |
| 右侧详情 | 真实位置、入口类型与链接目标、来源、版本/许可、健康状态与说明、可见 Agent（逻辑可见性）、适配元数据（预留）、关联入口、同名独立副本、已知用途与引用（Codex 使用说明书）、SKILL.md 只读预览 |
| 操作 | 工具栏按钮、右键菜单、基础拖拽（表格行 → 左侧节点）三套等价入口，统一打开“操作预演”对话框 |
| 预演对话框 | 展示操作摘要、冲突/警告/提示、逐步执行计划、受影响入口与 Agent、归档清单路径；只有模拟沙箱且无阻塞冲突时“执行”按钮才可用 |
| 归档与恢复 | 列出每次事务的归档清单，可在模拟沙箱中按事务逆序恢复到原位置 |

健康状态明确标识：**正常、缺失、断链、重名、目标冲突、未知、保护项、越界、同名独立**（同名独立为信息级，不视为重复）。

## 支持的操作（先在预演对话框确认，再在沙箱中执行）

| 操作 | 语义 |
| --- | --- |
| 绑定 `bind` | 公共原件 → 支持逐技能链接的 Agent：创建 Junction，**不复制文件**；原生发现客户端（Codex/DSH）给出阻塞说明，不伪造逐技能开关 |
| 解除入口 `unbind` | 只把链接入口自身移入归档区，**不删除、不修改目标**；断链清理同样适用 |
| 删除独立原件 `delete_owned` | Agent 自有 / 项目内实体：先列出并归档所有指向它的已登记链接，再归档实体 |
| 删除公共原件 `delete_public` | 先列出所有链接入口与原生发现 Agent；先归档链接、再归档公共实体；原生发现仅提示逻辑不可见（无链接可删、不改 AGENTS.md/客户端规则）；同名独立副本不受影响 |
| 提升到公共库 `promote` | Agent 独有实体 → 复制完整原件到暂存区 → 逐文件 SHA256 校验 → 移入公共库 → 归档原实体 → 原位置回填 Junction 指向公共库 |
| 共享 `share` | Agent → Agent：不移动原件，仅在目标 Agent 目录创建 Junction 指向源原件 |
| 迁移 `migrate` | Agent → Agent：移动原件到目标 Agent，并在原位置回填 Junction 指向新位置；中断回滚不丢文件 |

**真实环境强制只读**（三重保证，不靠按钮颜色）：
1. `config/default.json` 的 `policy.allow_real_mutations=false`，`Planner._finalize` 对真实环境计划一律设 `executable=False`；
2. `Engine.execute/restore` 与 `executor.execute_plan` 对 `environment != "sandbox"` 或缺少 `WriteGuard` 的计划直接抛 `RealWriteForbidden`；
3. `WriteGuard` 只接受位于隔离模拟根内的路径，拒绝真实技能目录、项目根、项目源码/配置/数据目录、越界路径与越界 Junction 目标。

## 真实环境只读盘点结果（示例环境，2026-12-30 实扫；你的数字会不同）

| 指标 | 结果 |
| --- | --- |
| 公共库 `~\.agents\skills` | 50 个原件 |
| Agent | 6 个配置（4 个有目录）：Codex 原生发现 50 + 自有 4 + `.system` 保护项 7；DSH 原生发现 50（自有目录不存在）；WorkBuddy 43 个 Junction；Antigravity 42 个 Junction + 6 个自有实体；Claude Code 目录不存在；豆包工作空目录（待核实） |
| 项目 | 4 个（示例环境中分布为 3 / 2 / 12 / 2 个入口，共 19 个入口 / 7 个项目技能包） |
| 汇总 | 技能包 74、入口 271（链接 97、原生发现 100、保护项 7、未知 0）；异常 0；同名独立 12（公共库与 Antigravity 各 6：hyperframes 系列、media-use、reverse-any-video、style-sampling） |
| 已知用途 | 59 个技能包命中 Codex 使用说明书（仅作参考，不是安装状态真值） |
| 耗时 | 约 1.3 秒（只读 SKILL.md 头部与文本，不计算全量哈希） |

> 部分项目的 `.claude/skills` 入口目录实际存在，已纳入项目适配并在界面中如实展示。

## 安全边界

- 不修改真实技能目录、客户端配置/规则、系统权限、插件、连接器、账号或业务数据；不执行任何 SKILL.md 指令或技能脚本；不恢复已卸载工具；不推送远程仓库。
- 扫描不递归跟随 Junction / 符号链接；同名不推断同内容（包身份 = 规范化真实路径）；哈希只在提升/同名冲突判断时按文件计算。
- 插件缓存、内置 `.system`、历史备份不纳入可写管理；未知/缺失项明确只读。
- 模拟沙箱只允许创建在项目 `sandbox/` 或系统临时目录内，可随时丢弃。

## 截图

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
E:\GitHub\SkillDock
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
