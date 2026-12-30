# 测试约定

Spec 写定验收条件和关键用例。Antigravity 父会话通过 [Orca 编排](../docs/agents/orchestration.md) 调度全新独立 worktree 的 `Codex`（`gpt-6.2-sol` `ultra`）子会话编写契约红灯、执行固定 SHA 独立验收及最终跨模块终审；`Codex` 编码子会话（常规 `gpt-6.2-sol` `xhigh`，架构难题升格 `ultra`）负责实现侧测试、自测、OCR 审查与返修。

- 契约用例关联 `AC-xx`，从 Spec 约定的公开入口验证输出、错误和状态变化。入口相同时，复用参数化数据、共享夹具和运行器。人工复检按 Spec 执行。
- **混合模式契约红灯**：有明确公开契约或界面行为的切片，从实现前基线由 `Codex ultra` 子会话编写契约测试并执行红灯检查，记录本片 AC、基线 SHA、用例命令、退出码和实际结果。目标行为缺失对应 `RED_READY`，行为已有对应 `ALREADY_PASSES`（附真实覆盖证据），环境、入口或规格妨碍验证对应 `BLOCKED`。
- **独立验收与跨模块终审**：编码集成后，父会话在全新干净 worktree 拉起新的 `Codex ultra` 子会话，独立复跑关键契约用例与统一检查入口，记录 `PASS`、`FAIL` 或 `BLOCKED` 与实测证据；全部子票就绪后由 `Codex ultra` 对照原始需求、Spec 与完整集成 Diff 做跨模块整体意图终审。验收期间保持产品代码和契约测试原样。
- **诚实回执与四分类**：所有子会话汇报必须如实区分 `pass` / `fail` / `skip` / `not-run`，失败按 [Orca 编排规范](../docs/agents/orchestration.md) 归类为本次改动引起、基础设施临时抖动、仓库既有问题或外部阻塞。
- CI 对待合入的 PR 提交先跑静态检查，再跑全量测试。首片确定技术栈后接入实际命令，Python 项目采用 `pyright` → `pytest` 的顺序。具体门禁和复验规则见[协作约定](../spec/governance/working-agreement.md)。

## 临时产物与复现

首个切片建立统一测试入口，并把它交给本机开发、独立验收和 CI 共用。每次运行用系统临时目录中的独立路径，受限环境用统一忽略目录 `.tmp/`。成功后清理本次创建的目录，失败时返回失败码，并保留可定位的日志。将测试数据和状态文件隔离在本次运行范围内。

## 采集黄金评测

`uv run --locked python -m scripts.evaluate_ingestion --mode offline` 用固定合成响应走正式抽取、通用规范化和原文闸门。金标固定为 20 份、31 条活动、62 个日期端点，其中 27 条任职计入归并与定级分母。未知端点和明确至今分别计分，拒收或漏抽保留在原分母。CI 在 pytest 中回放成功及拒收。真实模型质量与人工抽检单列。

报告按原文位置、活动和时间语境进行一对一核对。`org_title_split` 单独衡量单位与职务边界，`hallucinated` 记录原文无据的活动，分别兼容旧 `split` 和 `unsupported_rows` 字段。逐活动记录引用位置、预测与标注的行号、证据问题、错配、额外项、重复、漏项及独立计分结果。行号和原文字符偏移从 0 起算。首末轮均保留分母，并标明空输出、拒收、服务故障或未执行。合成控制和回放的 `external_requests` 为 0。

指定非 DeepSeek 模型获批后，按该次评测设置 `INGESTION_EVAL_BASE_URL`、`INGESTION_EVAL_MODEL` 和可选的 `INGESTION_EVAL_API_KEY`，运行 `uv run --locked python -m scripts.evaluate_ingestion --mode api --confirm-approved-model --output <评测路径>`。模型只接收合成原文和模板。报告列出首轮、最多一次纠错后的各项结果、脱敏预测及请求数。服务错误后停止后续真实请求，未执行样本保留在固定分母。任何适用门槛未达标，命令退出 1。

任期组与级别评分复用审核台的确定性派生。可用 `--rank-reference <核准定级表>` 提供与审核设置相同格式的参考表。JSON 格式按标准机构名和完整职务名索引 0–11 档整数，例如 `{"合成机构":{"合成职务":4}}`。默认参考缺少足够事实时标 0，仍按冻结金标计分。定级表由已核对的机构及职务资料编制。离线复算使用 `--mode replay --predictions <已有评测报告> --output <新报告>`。新报告另存脱敏的规范化字段，支持再次回放。旧报告中已遮盖且无法恢复的活动标为 `unverifiable`，保留分母和原接收状态。回放和复算均标记正式 AC-11 为 `not-run`。

评测自动叠加与黄金集同目录的 `ingestion_organizations.json`，缺少目录时沿用原参考配置。目录只存 `organizations` 下的 `name`、`aliases`、`admin_level`、`node_type` 和 `scope`。显式参考可在 `ranks` 提供定级矩阵，在 `organizations` 提供机构。机构名和别名冲突时显式参考优先。评测只按预测机构名查目录，审核继续使用人工选定的标准机构。评测目录只在本地参与派生。

浏览器测试的维护者可用 `APP_E2E_SCREENSHOT_DIR` 指定核对台截图目录。内部 Playwright 服务保留生产队列与落库路径，合成模型仅接管最后一层 HTTP 传输。

从仓库根目录运行 `npm --prefix frontend run e2e:visual` 可复跑八屏。先构建前端并设置 `APP_CHROME_EXECUTABLE`、`APP_E2E_VISUAL_DIR`，本机 Python 不在 PATH 时设置 `CHECK_PYTHON`。构建使用自定义 `APP_FRONTEND_DIR` 时，截图命令沿用同一目录。该命令创建隔离 SQLite 库，使用同一案例贯穿 1280×1024 桌面、390×844 手机视口和全库备份恢复，输出八屏的可见窗口，有滚动内容时另存全页图。

## 常驻态性能

`bash scripts/check.sh performance <新统计文件>` 在干净提交上启动独立 Linux Compose 实例，核验 2 vCPU、4 GiB 限额，填入固定种子的 1,000 人和 10,000 条任职。全局检索、时光机、增量写入、两跳与三跳路径每组分别记录 5 次预热及 100 次有效请求。增量按完整写入回执计时，随后读回边验证更新后的职务与重合区间。路径逐跳核对人物、关系类型及证据。
