# LectureLens Study Agent 服务

Python/FastAPI + LangGraph + PostgreSQL/pgvector，负责课程学习任务的模型决策、上下文、工具编排和持久执行。学习闭环已完成有限范围验收，仍属实验能力，尚未发布；线上配置保持不变。质量结论与历史失败见[评测索引](../eval/README.md)。

使用[个人学习栈](../docs/ll2/personal-learning.md)时，`course` 引擎可以接收整课问题、画面和选区。PostgreSQL 保存学生主动加入的主题、自评、笔记和复习日程。辅导请求只装入当前授权版本，复习状态不代表客观成绩。使用个人连接前请核对[部署说明](../docs/DEPLOYMENT.md)。

## 职责与边界

- Python 保存 Session/Run、checkpoint、解释与练习、不可变作答版本、反馈和用户核对记录；PostgreSQL 同时保存派生 Evidence 索引。
- Java/MySQL 负责账号、课程与媒体事实、Evidence 权属/revision/删除检查和浏览器网关。Python 不读写 MySQL，不接收浏览器自报身份或用户 JWT。
- Java 后台推送 Evidence 清单与差量，Python 使用固定版本的本地 ONNX Embedding 建索引；学习请求只消费已就绪索引，不触发全文索引。
- 普通课程 QA 与媒体准备保持独立路径。开放题自动评分尚未交付。[连续辅导](../docs/ll2/teaching.md)按学生选择引用相邻笔记，从已发布的回应重建同一计划项的学习变化。[P9](../docs/P9_EVIDENCE_CHOICE.md) 新增未发布的 Mock 选择题程序判分，按私有答案键保存逐题结果；[P10](../docs/P10_CHOICE_REVIEW.md) 只读汇总同 owner/course/revision 的最新已提交错误选择题，不新增模型调用或长期记忆；证据闪卡与 FSRS 自评调度实验性已实现（仅离线 Mock，真实生成质量 NOT_RUN），见 [P7 设计](../docs/P7_EVIDENCE_FLASHCARDS.md)。

详细约束见[项目契约](../docs/AGENT_PRODUCT_CONTRACT.md)和[Evidence 同步](../docs/L1_EVIDENCE_SYNC.md)。

[单题练习](../docs/ll2/passage-recovery.md)按播放顺序提交授权证据，采用固定的出题、独立求解两步。证据不足时给出补充选段的建议。反馈只使用所选作答，不读取连续辅导记忆。

## 运行模型

浏览器请求经 Java 鉴权和课程就绪检查后进入签名命令入口。Session 固定 owner/course/revision，同一 Session 最多一个活跃 Run；每个进程的一个后台 worker 从 PostgreSQL 队列依次领取任务。

普通跟课页通过 START 的 `practice_format=single` 使用[单题工作流](../docs/ll2/exercise.md)。整课使用混合检索及相邻原文，选段只取选中证据。决策模型生成题面或报告证据不足，复核模型独立求解或拒绝，最多两次生成。单题的 LangGraph 节点复用调用日志和审批，不主动修复或改题。必须同步部署 Java 检索及 Python MCP 契约。未指定题型的旧调用仍使用开放题组。

实验性两题模式的执行循环是 **model → tool → observation → 下一次决策或停止**。模型通过标准 `tool_calls` 选择检索、相邻证据补读、有界计算、练习草稿或证据不足报告；草稿经过目标条件、字段引用、答案一致性与课程方法范围复核，最多提交两份候选。程序保存解释、练习与私有答案，或保存证据不足产物。受限 Python AST 工具没有导入、I/O、循环或任意方法执行能力；计算正确不等于课程支持。

作答保存为不可变版本。反馈是引用精确 `source_attempt_id` 的独立 Run，复用队列、预算、模型快照和恢复协议。`STUDY_FEEDBACK_ENABLED` 未设置时默认关闭；示例模板显式设置为 true。单题反馈使用 review 路由，基于当前作答和题目引文给出提示。详见[真实浏览器和独立 AI 盲评](../docs/ll2/feedback.md)。尚无真实用户审阅。课程所有者保存作答后主动请求反馈，不自动调用模型、不对其他用户开放课程，也不作为成绩。见[工具与执行协议](../docs/L2_STUDY_AGENT.md)、[复核机制](../docs/L2_QUALITY_REVIEW.md)及[学习交互](../docs/L3_LEARNING_FLOW.md)。

显式设置 `STUDY_FEEDBACK_ENABLED=false` 可关闭新反馈，已有作答、反馈及核对记录仍可读取，作答修改和核对意见仍可保存；失败或取消不影响已保存答案，不把旧反馈视作新版反馈。该开关只限制新请求，不会取消在途 Run；修改启动环境通常需要重新加载 Agent，不能承诺热切换。任何服务操作须另行授权；Java/Python 的 Study 总开关、权限与模型路由保持独立。

## 授权、停止与恢复

- 内部 HMAC 绑定 audience、方法、实际路径、时间戳和原始请求体。每次工具或生成上下文前后重新检查 Java 当前权限与版本；Java 不可用时拒绝使用缓存证据。
- 默认 Run 上限为 12 次模型调用、8 次工具预算扣减（逻辑工具及额外只读重试共享）、600,000 保守 token 预留、90 秒 deadline。模型调用和预留上限已放宽，使长字幕片段的课程能够完成，成本调优留待后续；调用次数和 deadline 是防止失控循环的有效边界。调用前持久扣减，deadline 从首次领取开始计时并包含停机时间；provider 实际 usage 单独记录。
- Session 使用专用 autocommit 连接上的 PostgreSQL advisory lock 保护 checkpoint 写入，不持有跨模型请求的业务事务。仍持锁的慢 worker 不被其他 worker 接管。
- 出题决策的证据正文合计限制为 6,000 UTF-8 字节，优先保留方法来源和显式补读锚点，其余标记为预览；权威来源与独立候选复核保持原有完整边界。重叠搜索可在来源指纹和主题一致时复用可回答的方法观察，预算拒绝记录具体资源原因。[预算修复机制证据](../eval/study-budget-p0-20261020/README.md)（未部署，真实模型质量待验收）。
- 未发布工作区在 Run 内复用一个事务工作连接，每个 Store 操作仍单独提交/回滚；模型和工具 I/O 期间无事务、行锁或状态缓存。Session advisory lock 与 checkpoint saver 保留独立连接。[串行延迟与故障复核](../eval/tool-resilience-latency-20261014/README.md)
- 创建请求通过 `request_key` 幂等，同一 key 更换内容会冲突。工具结果按 `run_id + call_id` 唯一，每 Run 最多一个学习产物；副作用已提交而 checkpoint 未保存时，恢复回读工具结果，不重复保存。
- 模型响应尚未 checkpoint 时崩溃可能导致外部请求重发，不承诺 provider 恰好调用一次。恢复保留原预算、deadline 和模型配置。
- 取消立即将 Run 标为 `cancelled`。外部调用可能继续至返回或超时，但 worker token、运行状态和版本检查阻止晚到结果发布。预算耗尽、无效工具/引用、权限或版本变化、provider 失败和修订耗尽均停止执行。
- Java 删除立即关闭访问；Python 持久墓碑阻止晚到同步恢复课程，清理器取得 Session 锁后删除派生状态及 checkpoint，失败继续重试。源 revision 变化使旧 Session 失效。
- 公开事件只展示安全状态与计量，不含隐藏推理、源正文或参考答案；答案通过单独授权命令读取。

执行实现见 [runtime.py](src/lecturelens_agent/study/runtime.py)，持久约束见 [store.py](src/lecturelens_agent/study/store.py)。Agent 崩溃后恢复原 Run；Java 媒体任务租约过期后标为失败，由用户创建新任务重试。

## 本地运行

需要 Python 3.12、uv、PostgreSQL/pgvector 和已启动的 Java Evidence 服务。从仓库根目录准备配置，已有文件不要覆盖：

```bash
test -e .env.agent.local || cp .env.agent.example .env.agent.local
docker compose -f compose.agent.yml up -d
```

启动前完成以下配置：

1. 设置数据库连接和独立 `AGENT_SERVICE_SECRET`，Java/Python 使用同一服务密钥。
2. 两端显式设置 `STUDY_AGENT_ENABLED=true`；Java 加载 `DENSE_RETRIEVAL_ENABLED`、`AGENT_SERVICE_URL` 等配置，Python 设置 `AGENT_JAVA_BASE_URL`。
3. 使用支持标准工具调用的模型。可配置全局 `AGENT_LLM_*` 默认连接，或启动后在 `/settings/models` 配置个人决策/复核用途。新 Run 冻结连接版本和加密凭据，后续编辑不改变已有 Run；加密密钥与允许地址见[模型管理](../docs/MODEL_MANAGEMENT.md)。

```bash
cd agent-service
uv sync --locked
uv run --env-file ../.env.agent.local uvicorn lecturelens_agent.app:create_app --factory --host 127.0.0.1 --port 8090
```

`/healthz` 在 Embedding 模型与数据库初始化后可用。真实模式没有可用模型连接时拒绝新 Run 入队。`AGENT_LLM_MODE=mock` 仅用于显式的确定性流程演示，不是模型故障回退；真实/mock 模式不能交叉恢复已有 Run。完整双服务配置见[部署指南](../docs/DEPLOYMENT.md)和[检索服务说明](../docs/L1_DENSE_RETRIEVAL.md)。

## 验证与诊断

先创建独立 PostgreSQL/pgvector 测试数据库，不能与运行中的服务共用数据库或队列。在 `agent-service/` 执行，连接地址按本地配置替换：

```bash
uv run ruff check src tests
uv run ruff format --check src tests
AGENT_TEST_DATABASE_URL='postgresql://USER:PASSWORD@127.0.0.1:PORT/lecturelens_agent_test' uv run pytest -q
```

测试使用确定性模型/向量夹具和真实 PostgreSQL，覆盖权限、取消、幂等、进程恢复、预算及删除。未设置测试数据库时相关用例会 skip，不能报告为完整通过。CI 提供独立数据库；真实模型质量按[质量评测说明](../docs/L2_QUALITY_EVALUATION.md)单独验证，Java `DenseRetrievalLiveIT` 只验证检索契约。

验证 Study 的导入边界时，在 `agent-service/` 用 Import Linter 执行 `PYTHONPATH=src uvx --from import-linter lint-imports --no-cache`。

- **Trace / Replay：** `python -m lecturelens_agent.study.trace_cli` 导出私有 Trace、启动授权的新 Run Replay 和比较结果；需要运维数据库访问及 Java 用户登录，读取前后重新授权。[用法与真实失败](../eval/agent-trace-phase-b/README.md)
- **持久记录指标：** `python -m lecturelens_agent.study.metrics_report --records FILE.jsonl --output-dir NEW_DIR` 或 `--database` 只读汇总 Run 终态、工具结局、模型用量与延迟；每项附样本量/UTC 范围，未记录金额和节点耗时标不可得。[统一口径与命令](../docs/STUDY_METRICS.md)
- **并发通道：** 检索与建索引分开准入，不同 Session 的 Run 并行、同一 Session 串行，可选服务端事件流默认关闭。[配置与取舍](../docs/AGENT_CONCURRENCY.md)
- **只读容错：** CHECK/SEARCH/READ/WINDOW 的超时和依赖不可用最多重试两次，退避 50/100ms；每次重试持久扣减上述工具预算。参数、响应、权属/版本错误直接拒绝，持续依赖故障明确失败，不生成无证据产物。公开 Trace 记录失败类别、重试、退避与终止；写入不自动重试。[故障注入与基线](../eval/tool-resilience-20261014/README.md)
- **Course MCP：** 应用启动时读取 `AGENT_COURSE_TOOL_TRANSPORT`。默认 `internal` 直连 Java，`mcp` 使用官方 SDK 的 stdio Client/Server。Study 在进入任一传输前使用同一份 Evidence 契约。Server 转发原 Java 签名请求，不持有签名密钥，错误不回退直连。[协议与验证](../eval/course-mcp-phase-c/README.md)
- **离线检索评测：** `lecturelens_agent.benchmark` 比较 Dense、BM25、RRF 和 Cross-Encoder，依赖独立 eval 环境；生产 app 不导入该模块，默认 Dense 不变。[复现说明](../eval/retrieval-phase-a/REPRODUCE.md)
- **检索评测 v2：** `lecturelens_agent.benchmark_v2.run report` 从冻结的 120 题排名重算配对 CI 和失败分桶，开发/保留按课程隔离，保留检索仅运行一次。模型辅助标注不代表人类金标准，观测指标不认证回答质量。[结果与复现](../eval/retrieval-v2/README.md)
- **验收与历史：** [学习闭环完成报告](../eval/phase-completion/FINAL_AU.md)、[并发与隔离](../eval/multi-user-phase-e/README.md)和[评测索引](../eval/README.md)保留候选身份、失败记录与测量口径。

可选发布审批默认关闭：浏览器勾选或 START/START_FEEDBACK 使用 `approval_required=true`。审批与调用日志恢复语义见 [审批与崩溃恢复](../docs/STUDY_APPROVAL_RECOVERY.md)，逐点强制终止实测见 [报告](../eval/approval-recovery-20261014/README.md)。

### Experimental P8 Tutor

`lecturelens_real_eval.tutor.app:create_app --factory` is an optional ASGI entry point retaining the original service routes. Set `TUTOR_ENABLED=true` with `AGENT_LLM_MODE=mock` to initialize `tutor_session/tutor_turn` and its bounded worker. The only opt-in combination with real Study is the [isolated Light Tutor trial](../docs/LIGHT_TUTOR_TRIAL.md#同时使用真实练习模型). A Tutor-only grant cannot activate real Study. A paired v2 grant binds both to one account and course revision, with a separate call allowance for single exercises and coaching. Java's Study gateway must also be enabled. See [P8 integration and rollback](../docs/P8_TUTOR.md) and [isolated offline tests/eval](../eval/p8-tutor/README.md). Historical frozen manifests remain unchanged. The Phase 0 provider compatibility fix has a separate, now historical identity; see [Phase 0 integration](../eval/phase0-integration-20261108/REPORT.md). The Step 6 parallel-lanes runtime also has a separate, now historical identity. Verify the current Study identity with `verify_development_agent()` against `study_coaching_agent_manifest.json`.

The [experimental course Tutor](../docs/ll2/p41.md) defaults to one generation. Personal users can authorize up to three calls for an investigation. The model can choose an unread passage search, a frame lookup with separate consent, or a bounded integer calculation. Each call consumes daily and session allowance. The Agent fetches selected frames from the course authority on each new request. Only committed observations can inform the next step. The optional `calculation` field still refers to a learner-supplied expression. Model-selected calculations allow exact integer division and appear in the investigation history. Function selection uses non-thinking Flash and each observation consumes a step. A final answer can still fail citation or hint checks. Previous text checkpoints retain their parsers. Drain Tutor before upgrading the personal call ledger and gateway. See [local deployment](../docs/DEPLOYMENT.md).
