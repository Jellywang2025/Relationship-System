---
name: implement
description: Codex 编码子会话在独立 worktree 内交付单个业务切片。直读权威原件与已否决方案，完成 TDD 实现、自测与基于 Codex 额度的 OCR 委托差异审查（零 DeepSeek），并按 Orca 编排规则向父会话诚实回报。
disable-model-invocation: true
---

# 实现一个业务切片（Codex 编码子会话）

由版本父编排会话（Codex `gpt-6.3-astra` 或 Antigravity）通过 `orca orchestration` 启动的 **Codex 编码子会话**执行（常规 `gpt-6.2-sol` `xhigh`，极简文档/脚手架可下探 `high`，架构判断或疑难诊断由父会话升格为 `ultra`）。开工前读取 [协作约定](../../../spec/governance/working-agreement.md)、[Orca 编排规范](../../../docs/agents/orchestration.md)、[工单约定](../../../docs/agents/issue-tracker.md)、[测试约定](../../../tests/README.md) 和 [OCR 审查约定](../../../docs/agents/open-code-review.md)。

1. **核对任务单与权威上下文**：确认本票的 Spec 路径/版本/SHA、AC 编号、`In/Out of Scope`、允许修改的文件边界以及**已被否决的备选方案及原因**。直接阅读原始 Spec、术语表、相关源码与既有测试，不依赖二手中转摘要。
2. **严守子会话边界与沟通隔离**：
   - 你是受监督的编码子会话，**严禁直接面向老板发问、严禁创建或更新 PR、严禁再派生子会话、严禁自我归档、严禁未经父会话授权推送远端或修改外部系统**；
   - 若遇到需求歧义、公共契约冲突、架构越界或需升格 `ultra` 的难题，禁止脑补，立即整理具体选项与权衡，调用 `orca orchestration ask` 上报父会话并等待答复。
3. **实现、TDD 自测与反空转纪律**：
   - 混合模式下若基线已固化契约红灯测试，确保在不篡改契约断言的前提下将其跑绿（若发现契约断言与 Spec 冲突，通过 `ask` 上报父会话交独立测试官处理）；
   - 按 [TDD](../tdd/SKILL.md) 补齐实现侧单测，循环运行最窄切片测试与本地统一检查，必要时按 [code-review](../code-review/SKILL.md) 自查；**重型测试/浏览器/容器须遵守父会话单通道互斥排号**；
   - **同因一次横扫**：修补权限撤回窗口、并发写锁、404 出口或表单脏状态时，抽共享守卫并顺手扫清同模块全部相邻接口，严禁头痛医头逐个打地鼠；
   - **原生命令交卷**：严禁在仓外编写复杂“校验脚本的校验脚本 / 定制散列核对器”，统一用仓库原生命令留存真实退出码与日志；一次性仓外脚本纯路径/文件锁/笔误小错就地修通、仅复验失败片段，不反复停机升级。
4. **OCR 委托 + Codex 只读差异审查（零 DeepSeek 消耗）**：自测通过后，在干净候选树按 [OCR 审查约定](../../../docs/agents/open-code-review.md) 检查红灯交接 SHA（或任务基线 SHA）到当前候选的 diff（默认 `ocr delegate` 导出规则 + 独立只读 `codex exec` `gpt-6.2-sol` `high` 审查，或在已登录时走 `ocr review --provider chatgpt`），处置全部 P0/P1 及数据/权限缺陷并复跑真实受影响测试（未改动模块不无脑全套重跑；非权限、非错数的极冷门边角 P2 可如实汇总给父会话纳入版本级 `pre-final-blockers.md` 统一清零），记录覆盖范围、工具与模型版本及处置摘要。
5. **向父会话诚实汇报（`worker_done`）**：
   - 保留当前 worktree 现场，不自我销毁；
   - 汇报内容须包含：变更文件清单、精确命令与退出码（如实区分 `pass` / `fail` / `skip` / `not-run`）、OCR 审查摘要、剩余风险与未覆盖测试面，供父会话核对集成后送交 `Codex ultra` 独立验收。
