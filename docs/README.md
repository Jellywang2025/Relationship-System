# 项目文档

- [GitHub 工单约定](agents/issue-tracker.md)说明工单、依赖和提交证据的入口。
- [分诊标签](agents/triage-labels.md)统一 Issue 的处理状态。
- [领域文档约定](agents/domain.md)说明术语与架构决策的维护位置。
- [Orca 编排规范](agents/orchestration.md)说明 Antigravity 父会话编排 6 类独立 worktree 子会话的规则、模型路由与审批红线。
- [v0.0.1 产品需求文档（PRD）](prd/v0.0.1-official-career-kb-prd.md)定义公务员履历时空关联知识库 MVP 的业务范围、功能规格与验收指标。
- [v0.0.1 归档规格](../spec/archived/v0.0.1-official-career-kb.md)记录验收编号、POC 证据、切片边界及交付结论。
- [ADR 0001 · v0.0.1 技术栈与架构边界](adr/0001-v0.0.1-tech-stack.md)记录已冻结的技术选型与决策依据。

接口说明和需要长期查阅的验收报告随首个对应切片在本目录新增，并链接至相关 Spec 或 PR。日常 PR 留简明的验收结论与 CI 结果。形成关键架构取舍时，在 `docs/adr/` 记录决定和理由。

代码差异通过 [Open Code Review](agents/open-code-review.md) 审查。
