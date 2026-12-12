# 从课程导入到可学习

本文为首轮快照。后续代码、实测和未通过项见[第二轮报告](ai-round.md)。

**优先目标是让学习者尽早读到可靠的原文，清楚哪些能力还在准备。** 本轮在 `b02ca48` 上复现并修复两个阻断点。保留了数据所有权、现有模型策略、任务状态机和全部数据库迁移。下文的源码链接以本分支为准，实测只用合成素材。

## 直接验证

| 学习者会遇到什么 | 原因与修复 | 证据与边界 |
| --- | --- | --- |
| 详情已可学习，返回课程库仍只见进度 | 基线 `TaskSummaryResponse` 没有 `learningReady`，而 [TaskListView](../../frontend/src/views/TaskListView.vue) 的进入、继续、恢复位置判断都需要它。[查询服务](../../backend/src/main/java/com/example/courselingo/task/service/TaskQueryServiceImpl.java) 现在复用详情的公开字段和脱敏转换。列表只多一个布尔值，沿用原分页、批量名称查询和属主过滤。 | [H2 + MyBatis 集成回归](../../backend/src/test/java/com/example/courselingo/reliability/SubtitlesReadyLearningIntegrationTest.java) 从真实字幕记录开放一个运行中任务，验证 JSON 列表项和详情一致，排除其他用户及软删除行。服务测试另验证取消、失败、未发布和成功。开关仍默认关闭。 |
| 多语视频带有可用字幕，自动提取却返回空，可能触发 ASR | 两个入口过去都抓取所有流的完整元数据。[进程执行器](../../backend/src/main/java/com/example/courselingo/media/ProcessBuilderFfmpegProcessExecutor.java) 只保留 8 KiB，JSON 截断后自动提取回退，手动探测报错。改为[共用探测命令](../../backend/src/main/java/com/example/courselingo/media/FfmpegProperties.java)，只读字幕轨号、编码、类型、语言、标题和默认标识。两处选轨规则各自保留。 | [真实 FFmpeg 回归](../../backend/src/test/java/com/example/courselingo/media/AdaptiveVideoMediaIntegrationTest.java) 生成 2 秒 MP4，含视频、音频、德西法英字幕。FFprobe 6.1.1 本机输出从 9,111 字节降到 708 字节，取到原始全局轨号 5，两句均可读。这仅测元数据量和提取结果。没有测整体速度或实际 ASR 节省金额。极多字幕轨或超长标题仍可能超限。 |

版本沿革可从 `git show c3b666f`（提前学习）、`git show e49c3a2`（课程名与恢复）和 `git show 0e392ea`（内嵌字幕）查到。能确认的是重复字段映射和测试断点，无法仅凭代码判断具体由哪个模型生成。

### 验证和回滚

先只增加上述两项回归，在未改生产源码时运行。记录 `ll2-java-red` 有两项未通过，分别为列表字段缺失和提取结果为空。改动后 `ll2-java-focused` 在 OpenJDK 21.0.13.1、FFmpeg 6.1.1 下运行 115 项，失败、错误及跳过均为 0，Maven 耗时 26.562 秒。包含真实本地进程、内存 H2、MockMvc 与模拟供应商。此批没有连接外部模型、实际 MySQL 或 RocketMQ。以下从仓库根目录执行，首次需准备 Maven 缓存。每次用新名称，查看 `.data/dev-checks/<name>/run.json` 和 `output.log`。

```bash
timeout --kill-after=10s 240s python3 scripts/dev/run_check.py \
  --name "ll2-java-$(date +%s)" --cwd backend --timeout 180 -- \
  env MAVEN_OPTS='-Xmx512m -XX:ActiveProcessorCount=2' ./mvnw -o -B \
  '-DargLine=-Xmx384m -XX:ActiveProcessorCount=2' \
  '-Dtest=AdaptiveVideoMediaIntegrationTest,EmbeddedSubtitle*Test,*Ffmpeg*Test,TaskQuery*Test,TaskEventStream*Test,SubtitlesReadyLearningIntegrationTest,PipelineEarlyLearningTest,TranscribeAudioStep*Test' test
```

升级时从干净构建目录打包，避免删除的 Java DTO 残留。仓库内没有别的运行时消费者直接依赖旧 Java 类型。外部若有人直接导入该类或严格拒绝未知 JSON 字段，需要同步更新。详情原有字段不变。以后若详情需要额外私有字段，应另建详情包装层。恢复原 Java 包可回退本轮改动，旧列表会缺少该标志，不回滚数据库。新导入课程可能采用内嵌文字而非 ASR，回滚不会改变已生成的证据。无需重跑历史课程。

## 审计与下一步

### P0 · 让就绪状态可信

- [流水线](../../backend/src/main/java/com/example/courselingo/task/runner/PipelineAnalysisTaskWorkExecutor.java) 会在视觉、语音或后台任务局部失败时产生降级结果。[PipelineEarlyLearningTest](../../backend/src/test/java/com/example/courselingo/task/runner/PipelineEarlyLearningTest.java) 验证的是执行器返回值。继续追踪到 [Runner](../../backend/src/main/java/com/example/courselingo/task/runner/AnalysisTaskRunnerImpl.java) 的 `executeWork`，成功发布传入两个空值，[状态服务](../../backend/src/main/java/com/example/courselingo/task/service/AnalysisTaskStateServiceImpl.java) 将其写回任务。因此列表无法从 `errorCode` 还原降级原因。此为静态追踪，本轮未改存量状态语义。
- 产品上分别表达可进入课程、可检索证据、可读译文及可下载文件。先让详情使用 [results](../../backend/src/main/java/com/example/courselingo/result/service/TaskResultServiceImpl.java) 的分项状态和实际文件，课程库使用保守措辞。需要列表提示时批量读 `task_stage_outcome`，缺记录应显示未知。避免逐行请求完整结果。验收需在隔离 MySQL 注入翻译失败、资料失败和纯视觉成功，验证刷新后列表、详情、SSE、资料下载提示一致。不能把成功视为每种产物均可用。
- [转写入口](../../backend/src/main/java/com/example/courselingo/task/runner/TranscribeAudioStep.java) 仍先要求提取音频，已冻结静音切分的任务优先分片转写。无音轨视频、有语言不匹配或探测失败的视频要单独处理。下一候选应在调用前展示来源和外发策略，允许只用内嵌字幕。该模式应在探测失败时明确停止并显示原因，测试确认 ASR 适配器收到零次调用。旧快照按原策略完成。默认策略及外发边界见[部署说明](../DEPLOYMENT.md)。

### P1 · 保持事实可信，缩减运行负担

| 模块 | 决策依据、代价和验证 |
| --- | --- |
| 上传、对象与回看 | [合并上传](../../backend/src/main/java/com/example/courselingo/upload/service/CompleteUploadServiceImpl.java) 同时产生本地文件与对象。[任务准备](../../backend/src/main/java/com/example/courselingo/task/runner/ResolveUploadedSourceStep.java) 可恢复缓存，[播放](../../backend/src/main/java/com/example/courselingo/media/MediaPlaybackServiceImpl.java) 与手动字幕读取依赖本地文件。先明确持久目录，后续将回看改为鉴权后的对象 Range 读取。验收覆盖节点重启、本地缺失、过期令牌、跨账号、断流和 206/416；比较成本和首帧时间，再决定缓存策略。 |
| 任务与消息 | 保留 [MySQL outbox](../../backend/src/main/java/com/example/courselingo/task/service/DurableTaskOutbox.java)、[执行租约](../../backend/src/main/java/com/example/courselingo/task/service/TaskExecutionLease.java)、版本和截止时间。创建时已强制依赖 Flyway、流水线与 MQ。单机演示若要移除 RocketMQ，先做同一事务发件箱的单消费者实验，验证重投、崩溃恢复、取消、迟到写入和清理。禁止双消费者同时执行同一生产任务。 |
| 调度与 SSE | [调度器](../../backend/src/main/java/com/example/courselingo/task/service/DurableTaskScheduling.java) 的 3 个线程承载 outbox、索引同步与删除、心跳等工作。慢 I/O 可能影响续租，目前没有拥塞实测。另有 [SSE](../../backend/src/main/java/com/example/courselingo/task/events/TaskEventStreamServiceImpl.java) 每连接默认每秒回查一次 MySQL，Redis 只补充进度。先模拟慢同步并记录心跳延迟、失租、查询数和事件延迟。确有竞争再隔离续租执行器或合并同一用户同任务的轮询，保留每轮的权限和删除检查。 |
| 证据与长课 | 保留 [Java 权限与版本复查](../../backend/src/main/java/com/example/courselingo/study/StudyEvidenceAuthority.java)、[同修订增量发布](../../backend/src/main/java/com/example/courselingo/evidence/LearnableEvidencePublisher.java)和 [PLAN/APPLY](../../backend/src/main/java/com/example/courselingo/evidence/retrieval/DenseEvidenceClient.java)。Java 请求体有 4 MiB 边界，[Python 协议](../../agent-service/src/lecturelens_agent/contracts.py) 的清单与授权集上限为 2,000 项。先用合成课程覆盖边界两侧，记录状态可解释性和同步重试。超限应显式说明原因，后续用同一版本下的分批暂存与原子发布，避免只索引前半堂课。 |
| 存储与删除 | MySQL 负责课程与证据，PostgreSQL 保存执行和派生索引。[终态删除](../../backend/src/main/java/com/example/courselingo/task/service/TaskBatchDeleteServiceImpl.java) 隐藏任务并登记清理。任务可以复用同一上传，任务删除不等于原文件、笔记和模型历史全部擦除。先为每类数据列出归属、留存期、删除凭证和备份恢复约束。涉及真实数据清理须另行确认。 |

### P2 · 把程序复杂度放回有用的地方

[TranslationPolicy](../../backend/src/main/java/com/example/courselingo/subtitle/pipeline/TranslationPolicy.java) 同时携带翻译、静音、并发、恢复、价格、ASR 和资料准备参数，多代兼容构造器复制参数顺序。拆分新任务的策略组装与旧快照解码，先用既有版本的序列化样本验证哈希、截止时间和模型选择，再停止写旧格式。不要直接改旧记录。[模型用量](../MODEL_USAGE.md) 应区分阶段记录、实际供应商发送和结果未知的请求，不能从转写成功条数推算费用。

[任务创建单测](../../backend/src/test/java/com/example/courselingo/task/TaskCreationServiceTest.java) 的直接发送失败来自注入的替身。生产 `@Primary` 实现先登记事件，网络故障可在 HTTP 成功后发生。已纠正 [API 文档](../API.md) 的投递、SSE 和就绪语义。保留 [DurableBoundariesIntegrationTest](../../backend/src/test/java/com/example/courselingo/reliability/DurableBoundariesIntegrationTest.java) 的事务与重投场景，并补足真实 MySQL 与 MQ 的端到端故障注入后，再清理过时的直发测试和处理代码。
