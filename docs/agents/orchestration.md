# Orca 多会话编排规范

本规范定义本项目在 Orca 下的双层父会话与多子会话编排方式、角色边界、模型路由、授权模式、权威上下文传递与人工审批红线。项目自身的 [AGENTS.md](../../AGENTS.md)、[协作约定](../../spec/governance/working-agreement.md) 与人工审批要求始终高于具体执行技巧。

## 1. 角色边界、0 号环境门禁、双选择题派发与 7 类会话路由

0. **开工前 0 号环境门禁（只读清场体检 · 零副作用）**：主会话在拉起 `<版本号> 父会话统筹` 开始编码前，必须先执行只读 [环境清场体检脚本](../../scripts/preflight-env.ps1)（`pwsh -NoProfile -File scripts/preflight-env.ps1`），核查 Docker 引擎与容器/网络/卷/构建缓存规模（严禁自动重启 Docker，白名单保护非本项目常驻容器与基础镜像）、宿主可用物理内存与重负载并发进程、磁盘与临时缓存目录、主工作树状态与 `gh` 凭据。**凡返回 `NEEDS_OWNER_CLEANUP` 或 `BLOCKED` 且需老板手动操作或批准清理时，必须先停在编码前呈报实测指标与安全清理选项，待老板处理完并复检 `PASS` 后再开工。**
1. **双层父会话与物理隔离**：
   - **🏠 主工作树（`main` · 项目会话统筹 · Antigravity）**：老板日常高频主沟通总控台，承担全局业务与技术讨论、调研、方案定案、Spec 冻结、拆票、进度巡检与复盘等一切跨版本协作；核心纪律是保持主工作树干净在 `main`，不直接切功能分支混跑编码集成。
   - **版本独立工作树（`feat/spec-<版本号>` · `<版本号> 父会话统筹`）**：该版本执行期的主沟通窗口，由主会话通过 `orca worktree create --no-parent --surface chat` 独立建树并固定显示名，专注该版本子会话编排、验收与合入，收工合入 `main` 后整棵树清理。
2. **派生版本父会话前的强制双选择题**：主会话每次拉起 `<版本号> 父会话统筹` 前，必须先向老板弹出 **2 道选择题**：
   - **① 执行引擎与推理档位**：推荐 **`codex` (`gpt-6.3-astra` `ultra`)**（省 Antigravity 额度） / `codex` (`gpt-6.3-astra` `xhigh`)（提速档） / 沿用 `antigravity`（Gemini Neon，强视觉看图场景）。
   - **② 本版本项目多阶段审批与阶段汇报模式**（仅针对项目多阶段交付与 Git/PR 审批节点，与客户端沙箱/编辑工具权限无关）：**默认严格门禁**（触发 `commit`/`merge`/`push`/PR/重跑 CI/合入/清理前逐项汇报请示） / **半自动授权**（编码、推分支、建 PR、修绿 CI 自动推进，仅最终合入 `main` 与清理前请示） / **全流程临时授权**（端到端自动完成并在终审 `PASS` 且 CI 全绿后合入 `main`、关票与清理，仅遇超范围/安全红线/无法自主解决的阻塞时停下请示）。
   - 选定的授权模式必须明文写入版本父会话启动提示词（Codex 不会读取 Antigravity 用户级全局规则，须由本项目文档与启动提示词自洽约束）。
3. **子会话严禁递归派生**：所有子会话只在版本父会话划定的 worktree 与任务边界内运行，**严禁私自创建 PR、严禁再派生下级子会话、严禁自我归档、严禁直接向老板发问**。
4. **跨会话语言**：父子会话之间使用**简体中文业务规范与验收口径**，同时原样保留精确的文件路径、代码符号、CLI 命令与命令输出，避免来回翻译导致中文界面文案或验收口径失真。

| 阶段 / 会话角色 | Orca Agent | 模型与推理档位 | Worktree 策略 | 职责与权限边界 |
| --- | --- | --- | --- | --- |
| **项目总统筹会话（日常沟通与拆票）** | `antigravity`（主会话） | Gemini Neon | 🏠 主工作树（`main`） | 全局讨论、调研、视觉/架构定案、Spec 冻结、拆票与弹窗启动版本父会话 |
| **版本父编排会话（`<版本号> 父会话统筹`）** | 默认推荐 `codex`（启动前弹窗可选 `antigravity`） | **`gpt-6.3-astra` `ultra`**（备选 `xhigh`；或 Gemini Neon） | 独立顶层 worktree（`feat/spec-<版本号>`，`--no-parent`） | 按选定授权模式统筹 DAG、**并行前冻结线性迁移号与共享契约**、集成后跑静态+快检+交界回归、维护单一集成 PR 与整树收尾清理 |
| **阶段 1 · 设计期有界 POC**（可选） | `codex` | `gpt-6.2-sol` `xhigh`（高风险 `ultra`） | `--worktree new-child` | 证实/证伪单一外部技术假设；隔离在独立 worktree，**严禁直接合入生产分支** |
| **阶段 2/3 · 契约红灯测试官**（分级门禁 · 仅高危核心红线） | `codex` | `gpt-6.2-sol` **`ultra`** | `--worktree new-child` | 仅对权限越权、核心账务/防重、防误写红线票写契约红灯，记录 `RED_READY` / `ALREADY_PASSES` / `BLOCKED` |
| **阶段 3 · 编码实现子会话（×1~4）** | `codex` | 常规 `gpt-6.2-sol` `xhigh`（极简文档/脚手架可 `high`；架构难题升 `ultra`） | `--worktree new-child` | 独立 worktree 内完成实现、切片 TDD/定向集成自测与 [OCR 委托 + Codex 审查](open-code-review.md)（零 DeepSeek） |
| **阶段 4 · 版本级跨模块终审**（合齐统一跑 1 次） | `codex` | `gpt-6.2-sol` **`ultra`** | 全新干净 `--worktree new-child` | 全部子票集齐后基于固定 SHA 承担 100% 全量慢检/容器/E2E 验收，对照原始需求 + Spec + 完整 Diff 执行一次跨模块终审；不改产品代码 |
| **阶段 6 · CI 只读监控**（可选） | `codex` | `gpt-6.3-astra` **`medium`**（复杂报错升 `high`） | `--worktree current` | 严格只读跟进 CI、按四分类归因、提派单建议；禁改代码、禁重跑流水线 |
| **阶段 6 · CI 门禁修复** | 唤醒原 `codex` 编码子会话 | 沿用原会话（必要时升格 `ultra`） | 原 worktree（`orchestration send`） | 保留原实现上下文定向修复本次改动引发的失败 |

- **执行中升格规则**：编码子会话（`xhigh`）若暴露出未解决的架构级判断或跨模块根因问题，立刻停止猜测并上报父会话，由父会话确认决策或升格交由 `gpt-6.2-sol` `ultra` 处理。

## 2. Orca CLI 编排原语（仅父会话执行）

父会话先解析当前会话的 Orca 可执行文件（优先 `$env:ORCA_CLI_COMMAND`，否则 `orca`），并先读取版本匹配的技能指南 `<ORCA> skills get orchestration`。常用命令：

```powershell
# 0. 由 🏠 主工作树（main）按双选择题结果启动版本独立工作树父会话
#    若选择 Codex（推荐）：--agent codex --model gpt-6.3-astra --effort ultra
#    若选择 Antigravity：--agent antigravity（不传 --model/--effort）
<ORCA> worktree create --environment local --repo "id:<repoId>" `
  --name "spec-<版本号>" --branch "feat/spec-<版本号>" --base-branch main --no-parent `
  --agent codex --model gpt-6.3-astra --effort ultra --surface chat --prompt $kickoffPrompt --json
<ORCA> worktree set --environment local --worktree "identity:<newIdentityKey>" `
  --display-name "<版本号> 父会话统筹" --json

# 1. 创建或绑定编排 Run（统一带 --environment local 锁定本机 Orca）
<ORCA> orchestration run-create --environment local --objective "<Spec 名称与版本>"

# 2. 按依赖建任务 DAG（支持 --deps '["task_id"]'）
<ORCA> orchestration task-create --environment local --spec-file <任务文件> --task-title "<短标题>"

# 3. 启动独立 worktree 子会话（常规编码用 xhigh；红灯/验收/终审/高难架构用 ultra）
<ORCA> orchestration worker-start --environment local `
  --task <task_id> --worktree new-child --name <短名> `
  --agent codex --model gpt-6.2-sol --effort xhigh --keep-open

# 4. 沟通与定向唤醒（多行正文统一用 --body-file，严禁 heredoc）
<ORCA> orchestration reply --id <message_id> --body-file <答复文件>
<ORCA> orchestration send --to dispatch:<dispatch_id> --subject "<主题>" --body-file <消息文件>

# 5. 按授权模式或经老板明确批准后的收尾清理
<ORCA> orchestration worker-release --dispatch <dispatch_id>
<ORCA> worktree rm --worktree name:<短名>
```

- **事件驱动，严禁忙等**：派发后直接结束当前轮次，等待 Orca 在子会话 `ask`、`worker_done` 或 `escalation` 时自动唤醒；严禁写 `sleep` 轮询脚本，严禁手动绕过 `worker-start` 自建 worktree。
- **并发与单通道重型验证互斥**：每批独立并发编码子会话建议不超过 4 个；仅当任务间无未决契约依赖、文件所有权不冲突、且各自可独立集成与验证时才并行。**多路可并行写代码，但本机重型执行（全量单测、真实浏览器、PG/Docker 容器、生产构建）必须走单通道互斥排队**，杜绝抢内存制造假超时。
- **防空转 v2 硬约束（零质量妥协、只砍内耗）**：
  - **分层收敛**：单票死守 0 P0 / 0 P1、安全权限、数据正确性与核心性能红线；非权限、非错数且其余门禁全绿的极冷门边角 P2 登记进版本级 `pre-final-blockers.md` 先合集成分支，合齐后在统一清零轮一次性先红后绿修清；**合入主干前死守 0 P0 / 0 P1 / 0 P2 + 唯一 `ultra` 终审 PASS + 线上全量 CI 全绿**。
  - **硬熔断阀**：任一切片或集成轮返修超 **3 轮**未收敛，或出现 **≥ 2 次** Docker/环境崩溃，必须立即停止并带原始证据上报老板拍板（严禁自动重启 Docker）。
  - **影响面精准重跑与反脚本臃肿**：仅改测试、仓外脚本或局限于单一模块的微调时，只重跑真实受影响门禁并沿用未改动产品模块的既有全绿回执，严禁换 SHA 无脑重跑无关大套件；严禁手写复杂仓外“校验脚本的校验脚本 / 定制散列核对器”，统一用仓库原生命令留存真实退出码与日志，一次性仓外脚本纯路径/文件锁/断言笔误就地修通、仅复验失败片段。
  - **同因公共守卫全模块横扫与终审增量核销**：审查指出权限撤回窗口、并发写锁、404 出口或表单脏状态等问题时，须抽共享守卫并一次横扫同模块全部相邻接口再复审；收口小补丁（≤ ~50 行）可跳过冗余中间复审直进版本级 `ultra` 终审；若终审仅余 1–2 文件极小项，修完仅对该变动文件做 `ultra` 增量核销拿 PASS。
  - **PR/CI 事件驱动省额度**：单一集成 PR 发布后，**立即释放空闲 `Codex ultra` 会话，改由原生 `watch-pr` 事件监听**（零轮询、零 Codex 额度）；编码期兜底巡检拉长至 45–60 分钟且进入 PR/CI 阶段即停用。

## 3. 强制权威长上下文与来源优先级

**任务修改范围 ≠ 上下文阅读范围。** 管控子会话边界靠清晰的 `In/Out of Scope` 与文件所有权声明，而不是隐瞒上下文；严禁把原始材料反复做“摘要的摘要”造成链式失真。

每次派发子会话时，必须把以下 **4 类权威原件路径** 直接交给子会话阅读：

1. 原始需求、已批准的 Spec 文档与业务术语表（`GLOSSARY.md`）/ `docs/adr/`（形成后）；
2. 架构不变量、当前接口与数据契约、仓库目录结构与依赖边界；
3. 目标模块及相邻模块的当前源码、既有测试与排障记录；
4. **已被否决的备选方案及其否决原因**（防止子会话重走已被排除的老路）。

不同材料出现冲突时，按以下 **权威来源优先级** 裁决（同级冲突必须上报老板裁决，且本顺序不覆盖安全红线与人工审批）：

```text
已明确批准的最新决策 > 当前权威 Spec > 当前接口与契约定义 > 当前生产代码实现 > 既有测试代码 > 历史设计文档 / 旧工单 > Agent 摘要
```

## 4. 人工审批硬红线与分级授权模式

**详细设计与编码计划获批，不代表批准对 Git 或远端系统做任何变更。** 在默认严格门禁下，以下动作执行前必须取得老板的明确授权：

- 将子会话改动提交（`commit`）或合并（`merge` / `cherry-pick`）进父 / Spec 分支；
- 推送代码到远端分支（`push`）；
- 创建、更新或合入合并请求（PR）；
- 重新触发、取消或修改自动化门禁（CI）流水线；
- 执行部署、凭据操作、读写线上环境或任何破坏性命令；
- 释放或删除任何子会话及其 worktree（含阶段 1 POC 会话）。

> **分级授权例外**：仅当老板在启动版本父会话的授权选择题中明确授予 **「半自动授权」** 或 **「全流程临时授权」** 时，版本父会话方可在明文授权范围内自动执行对应阶段动作；无论哪种授权模式，遇到**超出当前版本范围的破坏性改动、凭据/安全红线、生产环境操作或无法自主解决的业务/环境阻塞**时，一律立刻停下向老板请示。

## 5. 子会话标准启动任务模板（Task Spec）

父会话将以下结构写入 `--spec-file` 启动子会话（按阶段裁剪）：

```markdown
# 子会话任务单（禁止直接面向用户 / 禁止提 PR / 禁止派生子会话 / 禁止自我归档）

- 角色：<有界 POC / 契约红灯测试官 / 编码实现 / 独立验收与跨模块终审 / CI 只读监控>
- 工单与 AC：<工单路径与 AC-xx>
- 预期基线 SHA：<SHA>

## 沟通与上报规则
- 禁止直接向老板提问；遇到需求歧义、契约冲突、架构越界或阻塞时，整理具体选项与权衡，调用 `orca orchestration ask` 上报父会话。
- 未经父会话明确授权，禁止推送远端或操作外部系统。

## 范围与所有权边界
- In Scope：<明确交付物与验收标准>
- Out of Scope：<明确排除项，禁止改动未获批的公共契约与无关模块>
- 允许修改的文件范围：<精确路径或模块>

## 权威上下文（直接阅读原件）
- Spec 与工单：<精确路径与提交 SHA>
- 术语与决策：<GLOSSARY.md / docs/adr/ 路径>
- 相关源码与测试：<精确路径>
- 已被否决的备选方案及原因：<关键负面约束与出处>

## 验证要求与诚实汇报
- 必跑命令：<项目统一测试入口或最窄切片检查命令>
- 完成后通过 `worker_done` 回报：
  1. 实际基线/变更文件清单（及明确获批时的提交 SHA）；
  2. 每条命令的精确退出码，如实区分 `pass` / `fail` / `skip` / `not-run`（严禁把环境受限未运行伪装成通过或代码缺陷）；
  3. 契约红灯须首行标明 `RED_READY` / `ALREADY_PASSES` / `BLOCKED`；独立验收须首行标明 `PASS` / `FAIL` / `BLOCKED`；
  4. OCR 委托 + Codex 审查覆盖与处置摘要（编码子会话必填）、剩余风险与未覆盖测试面。
```

## 6. 门禁失败四分类与收尾清理

1. **CI / 测试失败四分类与偶发重跑上限**：每次失败必须归类为以下之一，并记入工单或 PR 回执：
   - **本次改动引起**（`change-caused`）：优先通过 `orca orchestration send` 唤醒原负责该模块的 Codex 编码子会话原地修复；
   - **基础设施临时抖动**（`transient-infra`）：记录 runner/网络/未改动老用例偶发锁竞争的原始证据，按授权模式或经老板批准后**最多自动 `--failed` 重跑 1 次**（保留首败证据）；若第 2 次同点复现，立即升级为可复现缺陷派单精准修复，严禁循环盲目重跑；
   - **仓库既有问题**（`repo-wide`）：记录与本改动无关的证据并登记后续处理；
   - **外部权限或证据阻塞**（`blocked`）：明确阻塞原因并暂停推进，严禁掩盖。
2. **阶段 8 验收、收尾清理与彻底止步**：
   - 严禁在子会话刚集成完毕就立即销毁其 worktree；全部子会话与 worktree 保留至阶段 4 终审通过、单一集成 PR 的 CI 全绿且验收清单齐备；
   - 收尾时列出可清理的子会话、worktree 清单（显式标注阶段 1 POC 会话）及大体积过程临时目录，在严格门禁/半自动模式下待老板同意后再清理，在全流程临时授权模式下于合入主干并关票后执行 `worker-release`、`worktree rm` 并定向清理本版本大体积临时缓存（保留精简终审归档，绝不误删非本项目 Docker 资产），随后**立即彻底止步向老板交卷，绝不自动拉起下一版本**。
