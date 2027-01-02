# SkillDock 交接维护约定

本仓库按任务导航。源码、测试及打包脚本沿用 Python 工程路径，避免破坏导入、命令和已有链接。交接只维护一份当前状态，历史由 Git 保存，构建产物与个人记录留在本地。开发约束继续保留在 [AGENTS.md](AGENTS.md)，便于接手者直接看到权限边界。

## Inputs

- 本轮依据为 `git status -sb`、`git log -1 --oneline`、实际测试输出和发布回执。缺失的证据标为未验证。
- 固定参考为 [AGENTS.md](AGENTS.md)、[架构说明](docs/ARCHITECTURE.md)和[安装与分配](docs/安装与分配.md)。

## Process

1. 先核对版本和未提交差异，区分已发布、仅本机和仅提议的内容。
2. 状态页只保留当前基线、证据和下一步。任务入口或恢复路径改变时同步交接指南。用户操作细节留在对应说明中。
3. 核对所有本地链接和代码路径。逐项检查敏感信息和测试范围，未经授权不对外发布。

## Outputs

[PROJECT_STATE.md](PROJECT_STATE.md)记录进度和验证结果。[HANDOFF.md](HANDOFF.md)说明如何接手、排查与验收。

## Check

由接手人从 [AGENTS.md](AGENTS.md) 出发，在两次跳转内找到发布基线、下一项试验、对应测试与恢复入口，并能说明哪些操作尚未执行。任一项无法回答时先补齐文档。
