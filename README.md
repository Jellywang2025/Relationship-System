# 脉络 · 公务员履历时空关联知识库

使用 [私有部署指南](docs/deployment.md) 启动应用、设置管理员账号并使用备份恢复。

## Antigravity × Codex（Orca 多会话编排）项目协作

本项目使用 Orca 管理独立工作树和父子会话。父会话负责需求澄清、规格、拆票及交付监督，Codex 子会话承担契约测试、实现、独立验收和终审。代码审查使用 Open Code Review 导出规则，由独立 Codex 进程只读审查。

- [协作入口](AGENTS.md)是父会话与所有子会话开始工作的总入口。
- [Orca 编排规范](docs/agents/orchestration.md)定义 6 类子会话路由、权威长上下文、审批红线与失败四分类。
- [规格索引](spec/README.md)包含协作规则、规格模板和生命周期。
- [测试约定](tests/README.md)包含红灯契约、测试职责、诚实回执和 CI。
- [文档索引](docs/README.md)指向工单约定、Orca 编排规则、OCR 审查和验收报告。

使用 Git Bash 从仓库根目录运行 `bash scripts/check-governance.sh`，检查文档入口、本地链接、规格归档状态、根目录临时项和 Git 差异空白。GitHub Actions 在 PR 中运行同一检查。产品检查使用 `bash scripts/check.sh` 的三个入口。
