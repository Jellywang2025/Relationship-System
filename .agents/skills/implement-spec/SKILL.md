---
name: implement-spec
description: 版本父编排会话（推荐 Codex gpt-6.3-astra ultra/xhigh，或 Antigravity）在独立工作树中按 8 阶段编排交付整份已确认 Spec：遵循本次选定的授权模式，调度 POC、Codex ultra 契约红灯、并行 Codex xhigh 编码与零 DeepSeek OCR 审查、Codex ultra 独立验收与跨模块终审、单一集成 PR、Codex CI 监控与收尾清理。
disable-model-invocation: true
---

# 交付一份 Spec（版本父编排入口）

由独立工作树中的 **版本父编排会话（推荐 Codex `gpt-6.3-astra` `ultra`/`xhigh`，或按需选用 Antigravity）** 执行。开工前读取 [协作约定](../../../spec/governance/working-agreement.md)、[Orca 编排规范](../../../docs/agents/orchestration.md) 与当前版本的 Spec 及工单图，先确认 **0 号环境清场体检**已为 `PASS` 以及启动提示词中老板选定的**授权与阶段汇报模式**（严格门禁 / 半自动 / 全流程临时授权；授权仅限当期，收官即止步），并执行 `<ORCA> skills get orchestration`。

0. **阶段 0 确认环境清爽**：若开工前尚未通过 `pwsh -NoProfile -File scripts/preflight-env.ps1`，先只读运行核验；遇 `NEEDS_OWNER_CLEANUP` / `BLOCKED`（如 Docker 不可达/垃圾堆积、内存不足、凭据过期）立即停报老板处理并复检转绿后再动工（严禁自动重启 Docker）。
1. **阶段 1 确认与有界 POC**：核对老板已明确批准的 Spec、性能统计口径（运行态 + 样本量 + P95/硬上限）与拆票计划。若存在未证实的外部假设（CLI/OAuth/系统行为），先派单层有界 `Codex` POC 子会话（`--worktree new-child`）验证并回传证据；POC 代码绝不直接合入。未获老板批准设计前不得开工。
2. **阶段 2 建立 Run、冻结契约与任务 DAG**：在专属 Spec 集成分支（`feat/spec-<版本号>`）上先**冻结切片依赖拓扑与合并顺序、唯一线性数据库迁移序列号（禁双头撞号）、跨切片共享接口签名与公共安全/并发守卫**，再用 `orca orchestration run-create --environment local` / `task-create --deps` 建立依赖图，写好含权威原件路径、已否决方案与所有权边界的 `--spec-file`。仅当无未决契约依赖且文件所有权不冲突时并行派发（每批不超过 4 路），原子级变更不强拆。
3. **分级门禁 · 契约红灯（`Codex ultra`，仅高危核心红线票）**：仅对 Spec 中标明的高危权限越权、核心账务/防重、防误写红线票，拉起独立 worktree 的 `Codex`（`gpt-6.2-sol` `ultra`）编写契约红灯并固化交接 SHA；常规功能/前端/导出/列表票跳过独立红灯，由阶段 3 编码子会话自带 TDD 自测推进。
4. **阶段 3 派发编码子会话、单通道重型互斥与分层收敛**：按 [implement](../implement/SKILL.md) 规范派发独立 worktree 编码子会话（单期控制在 3–5 高内聚切片），完成实现、切片 TDD 自测与 [OCR 委托 + Codex 审查](../../../docs/agents/open-code-review.md)（零 DeepSeek）。**本机重型测试/浏览器/PG/构建须单通道互斥排队**；**同因缺陷须抽公共守卫全模块横扫**；严禁手写复杂仓外元校验脚本（一次性脚本小错就地修通、局部复验）。单票死守 0 P0 / 0 P1、权限/数据/核心性能红线，非权限极冷门边角 P2 登记至 `pre-final-blockers.md` 先合本地集成分支释放下游并行；单点返修超 **3 轮**或环境崩溃 **≥ 2 次**硬熔断停报老板。
5. **阶段 4 统一清零、影响面精准重跑与唯一版本级跨模块终审（`Codex ultra`）**：取消逐票重复拉起 `ultra` 独立验收；五票合齐后先一次清零 `pre-final-blockers.md`（先红后绿）。仅改测试、仓外脚本或单一模块微调时只重跑真实受影响门禁并沿用未改动模块全绿回执，严禁换 SHA 无脑重跑无关大套件。随后在固定候选 SHA 上拉起全新干净 worktree 的 `Codex`（`gpt-6.2-sol` `ultra`）执行**唯一一次跨模块整体意图终审**（合主干前死守 **0 P0 / 0 P1 / 0 P2 PASS**）；收口小补丁（≤ ~50 行）可直进终审，终审后若仅余 1–2 文件极小项，修完仅对变动文件做 `ultra` 增量核销。
6. **阶段 5~6 单一集成 PR、事件驱动盯 CI 与偶发重跑上限**：严禁为提速弱化生产安全/密码参数；纯文档/治理 PR 跳过重型 CI 仅跑 `governance`。必需检查通过后按当前授权模式推送并创建单一集成 PR，**立刻释放空闲 `ultra` 会话改由原生 `watch-pr` 事件监听**（零轮询省额度）。线上 CI 失败按四分类归因：确认为 `transient-infra` 或未改动老用例偶发锁竞争最多自动 `--failed` 重跑 **1 次**（留首败证据），第 2 次仍败立即唤醒原编码子会话精准修复。
7. **阶段 8 验收汇报、收尾清理与彻底止步**：向老板提交完整验收清单、剩余风险与可清理清单（显式标注 POC 会话）；严格门禁/半自动模式下待老板同意后再合入与清理，全流程临时授权模式下于 CI 全绿合入 `main` 后执行归档、关票、`worker-release` / `worktree rm` 并定向清理大体积临时缓存（保留精简终审归档，绝不误删非本项目 Docker 资产），随后**立即彻底止步汇报，绝不自动拉起下一版本**。
