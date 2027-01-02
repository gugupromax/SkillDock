# SkillDock 交接指南

接手时先看[当前状态与验收记录](PROJECT_STATE.md)，再按任务选下面一条路径。当前交付为 [v0.4.0 Windows x64 正式版](https://github.com/gugupromax/SkillDock/releases/tag/v0.4.0)。独立 Windows 验证仍待安排。没有待执行的全库迁移。

## 五分钟接手

1. 在仓库根目录运行 `git status -sb` 和 `git log -1 --oneline`，对照状态页的发布提交。未跟踪的设计稿、对比图和本机启动脚本不属于发布包，保留原样。
2. 普通用户从 [README](README.md) 下载并完整解压便携包，双击 `SkillDock.exe`。本机快捷脚本依赖特定试用目录，不能随包分发。
3. 开发者用 Windows、Python 3.14、Tk 和 PyYAML。先执行 `python run.py --scan-only`。它会读取本机目录，输出仅供本地核对。`python run.py` 打开可操作界面，开发验证请使用隔离沙箱。
4. 判断问题发生在哪一层。先看原件是否存在，再看链接是否指到它，最后在客户端新会话核对加载来源。三层结果分别记录。

## 正式版交付与复核

1. 以 `dist/SkillDock-0.4.0-20270102/` 的 ZIP 和同名 `.sha256` 为一组。用 `Get-FileHash -Algorithm SHA256` 与状态页核对。根目录启动脚本仍指向旧版，本机请直接打开本版目录的 `SkillDock/SkillDock.exe`。
2. 独立 Windows 验收应使用标准用户和完整解压的新目录，不混用旧文件。核对资源管理器文件属性、主窗口版本、默认深色、最小化后还原、切换浅色后关闭再启动。记录 Windows 版本和有无额外运行时，若缺 DLL，保留名称和报错，不从其他应用目录补拷。
3. 重新打包用干净源码副本和独立构建目录，PATH 仅保留 Python、其 DLLs 和系统目录。运行 `python -B scripts/build_portable.py --out <全新输出目录>`。版本从 `skilldock/__init__.py` 读取，核对 `docs/先读我.txt` 模板和 `docs/安装与分配.md`。重新构建后必须重新验证摘要。原项目中的旧候选及启动脚本保留。
4. [独立原件库离线备份](docs/独立原件库离线备份.md)仅为手工演练和灾后恢复提供步骤。实库先停写、核对路径与备份目的地，恢复到全新目录。库登记文件内可能保留绝对路径，不能把试恢复目录直接作为正式库使用。日常备份接入尚未实施。

## 本地 auditfix · 如何复核定向验收

本机候选目录为 `dist/SkillDock-0.4.0-rc2-auditfix-20261231/`。核对 `CANDIDATE_NOTES.md`、`verify_portable.json` 和状态页摘要。根目录 `启动SkillDock.cmd` 指向旧版 `trial-040-rc2`，不能用来验收 auditfix。

1. 在全新沙箱设置独立的启动器用户目录和客户端用户目录。两者不能指向同一路径，否则写保护会拒绝操作。将新建模拟技能放在沙箱 `home/.workbuddy/skills/`，正文包含随机校验值，另加嵌套文件。记录两个文件的散列。
2. 便携版每一步都指定 `--sim-root`。用 `install` 加 `--adopt workbuddy --agents=workbuddy` 纳管，再用 `assign` 依次指定 `--agents=workbuddy,dsh`、`--agents=workbuddy,codex`、`--agents=`。核对 registry、备份、链接目标，留空表示解除全部分配。
3. 使用独立 HOME、USERPROFILE、DSH_HOME、DSH_AGENTS_HOME 和 CODEX_HOME。DSH 每次新建 headless 会话，核对技能目录、工具调用和返回值。Codex 每次启动新的 app-server 临时线程，强制刷新 skills/list。不得复用真实客户端凭据。
4. 由[独立原件库](skilldock/library.py)的 `restore_independent` 恢复，核对原位置为普通目录、文件散列相同、模拟客户端无残留链接。该路径与下方公共库整批恢复分开验收。


## 待另行授权 · 公共库单项迁移与整批恢复

下面供用户主动试用。开发回归只在模拟目录复现。先核实原件、所有已知入口和备份可恢复，关闭正在使用该技能的任务。

| 阶段 | 操作 | 通过条件 |
|---|---|---|
| 记录基线 | 用 `verification-loop` 举例，先核对实际分布 | 公共库为原件，WorkBuddy 和 Antigravity 为链接。若现场不同，按实际入口重新设计预期 |
| 预览 | 在公共库**列表**选这一行，右键迁移到独立原件库。只勾 Codex、Antigravity | 预览只有一项。Codex 新建，Antigravity 改指向，WorkBuddy 解除，DSH 不建链接 |
| 核验 | 用户确认迁移后，检查原件目录、入口目标和批次备份，再分别新开会话 | 前两端从新入口发现技能。后两端不再从原公共路径发现。仍可见时查项目、插件和同名副本 |
| 恢复 | 暂不编辑原件，右键独立原件库，选择“恢复公共库整批迁移” | 原件回公共库，原有链接恢复，临时新增链接消失。刷新并用新会话复核 |

**左侧公共库菜单会迁移整个库，搜索和筛选不会缩小范围。** 预览条数不符、内容已变、原路径被占或备份校验失败时停止，保留批次目录。不要手工删除或强制覆盖。完整操作见[安装与分配](docs/安装与分配.md)。

## 排查与改动入口

| 任务 | 先看 | 回归模块 |
|---|---|---|
| 数量不一致、同名、项目重复行 | [扫描与健康检查](skilldock/scanner.py)、[列表与详情](skilldock/engine.py) | `tests.test_scanner`、`tests.test_engine` |
| 用途、分类、手动标签 | [用途示例](skilldock/usage_examples.py)、[分类](skilldock/categories.py)、[标签](skilldock/tags.py) | `tests.test_categories`、`tests.test_tags` |
| 绑定、删除、项目迁移和归档 | [计划](skilldock/planner.py)、[权限和路径](skilldock/management.py)、[执行与恢复](skilldock/executor.py) | `tests.test_management`、`tests.test_to_project`、`tests.test_executor` |
| 安装与独立原件 | [来源](skilldock/sources.py)、[原件库](skilldock/library.py)、[安装窗口](skilldock/ui/install.py) | `tests.test_library` |
| 批量迁移、重新分配、整批恢复 | [分配窗口](skilldock/ui/batch.py)、[批次处理](skilldock/batch_library.py) | `tests.test_batch_library` |
| 搜索、详情、弹窗遮挡 | [主界面](skilldock/ui/app.py)、[对话框](skilldock/ui/dialogs.py)、[主题](skilldock/ui/theme.py) | `tests.test_gui`、`tests.test_theme_gui` |

运行示例为 `python -m unittest tests.test_batch_library -v`。写入改动还应覆盖中途失败回滚、计划过期、越界链接与恢复冲突。详见[架构说明](docs/ARCHITECTURE.md)。

## 交付前

- 全量测试用 `python -m unittest discover -s tests -t . -v`。桌面被占用时避开窗口测试，记录跳过原因。跨盘项目测试需要另一分区的项目沙箱。
- 打包前读 [构建脚本](scripts/build_portable.py)。它会重建 `dist/SkillDock` 和 `build/work`，先保留旧版。运行 `python scripts/build_portable.py` 后检查最终 ZIP 的说明文件，重新计算 SHA-256，并用 `python scripts/verify_portable.py <最终ZIP路径>` 验证。路径占位符需换成实际文件名。
- [截图脚本](scripts/capture_screenshots.py)会同时采集本机和模拟界面。对外只使用检查过的模拟截图。个人清单、配置、测试导出和批次备份都不随包发布。
- 按[交接维护约定](CONTEXT.md)更新状态。发布和真实迁移分别取得用户授权。

[查看 RC2 发布时的旧交接记录](https://github.com/gugupromax/SkillDock/blob/da27ea2c1d1ed837b25057258946b8224e7eb6c8/HANDOFF.md)
