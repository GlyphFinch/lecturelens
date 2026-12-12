# AI 学习路径、证据与可靠性

本文为首轮快照。后续代码、实测和未通过项见[第三轮单题报告](exercise.md)和[第二轮报告](ai-round.md)。

基线为 `b02ca48`。建议把「看不懂这一段，解释并让我核对原文」作为首要 AI 任务。只有学习者明确要求出题、核算或对作答给反馈，才进入多步执行。课程依据不足时直接说明缺口。一次问答后推荐一道可订正的迁移题，观察学习者能否将方法用于新输入。下文将现有能力和目标设计分开。

## 当前能运行什么

| 路径 | 实际决策与证据 | 取舍 |
| --- | --- | --- |
| [课程 QA](../../backend/src/main/java/com/example/courselingo/qa/service/CourseQaEvidenceRetriever.java) | Java 处理时间、概览、相关证据候选。Spring 注入 canonicalEvidence 时走规范证据路径，手工构造实例还能走旧 Mapper 分支。 | 保留快速定位与对照基线。先将直接构造的测试改成与生产一致的注入方式，证明覆盖等价后删除旧分支。不能把仅测旧分支当成线上检索验收。 |
| [Light Tutor](../../agent-service/src/lecturelens_real_eval/tutor/light.py) | [规则分解问题](../../agent-service/src/lecturelens_real_eval/tutor/light_retrieval.py)、检索、按名次融合、Java 回读，再生成至多一次。生成器看多轮对话，但不自主选工具。 | 建议成为解释与追问的候选路径。现有 [试用](../LIGHT_TUTOR_TRIAL.md) 为单用户单课程版本授权，有独立收据、预算与结算，暂不直接切换默认值。 |
| [Study](../../agent-service/src/lecturelens_agent/study/runtime.py) | 首次强制搜索。模型可根据缺口补读、提出练习或拒答；工具返回计算结果、复核拒绝等新观察。验收后的产物或拒答持久化，失败不发布草稿。 | 保留 LangGraph 用于需要检查点、跨步骤修订的任务。将具体题型模板从通用系统提示移到相应工具说明，按目标只展示必要的工具。要用新候选验证，此次未改。 |
| [作答](../../agent-service/src/lecturelens_agent/study/attempts.py)、[错题](../../agent-service/src/lecturelens_agent/study/choice_review.py)、[闪卡](../../agent-service/src/lecturelens_agent/study/scheduling.py) | 作答事实按版本保存，错题判断取最新版本，FSRS 使用学习者自评。选择题和闪卡的生成图只接受 Mock。 | 保留作答及订正事实。错题移出代表同题已纠正，不证明迁移掌握。真实题目上线前单列答案唯一性、引用支持、泄题和干扰项验收。 |

[普通演示](../../scripts/demo/stack.py) 的 Mock 默认启用 P8，`--real` 使用基础应用入口。[Round 3](../../scripts/demo/round3/candidate.py) 注入固定课程和 FixtureTutor。[普通 Tutor 工厂](../../agent-service/src/lecturelens_real_eval/tutor/app.py) 只允许基础模型模式为 Mock 时配置 Tutor，单独的 Flash 用户试用另有开关。不能将演示中的自然对话、[L4](../../eval/l4-benchmark/README.md) 的直接运行时测试和可公开服务的真实 Tutor 混为一项能力。

## 一项已修复的真实边界错误

学习者把问题发错后点取消，随后另问。旧版 Light Tutor 按序号读取全部早先回合，将首尾问题作为检索提示，并把所有问题打包为模型对话。即使首轮在排队时取消，第二轮也会携带该内容。原测试只检查当轮不发布、迟到响应记账和普通历史恢复。新增用例在基线全部失败，隔离 PostgreSQL 的模拟试用记录了含已撤回问题的下一轮检索请求。没有向外部服务发送测试文本。

- **本次行为**　普通 Light 与用户试用从后续上下文排除取消回合。旧版未发送的 `prepared` 快照如含取消回合，在预留前重新检索并装配。已预留而结果未知的调用继续停止，已收到的响应遵循原有发布检查。未取消的失败问题保留未发布标志。P8 和历史 Flash 实验协议不变。
- **边界**　原始回合留在登录者可见历史中，占用已提交轮次。已发送的请求、既有结算和其他回合已经引用的文字无法追撤。本次没有引入删除语义、数据库迁移或额外模型调用。仅跨版本恢复受影响的未发请求会增加一次上下文准备成本。
- **升级与回退**　先停旧工作进程并确认未决调用，再启动新版本。对收据绑定的试用，构建摘要变化会拒绝旧收据。先结算原账本，新试用使用独立授权和目标库，禁止重置已花预算。回滚代码时停用普通 Light 或隔离受影响会话，避免旧版将已撤回问题重新加入后续对话。

[普通回归](../../agent-service/tests/test_tutor_light.py) 覆盖发送后取消、后续搜索与对话、旧快照恢复及历史一致性。[试用回归](../../agent-service/tests/test_tutor_trial.py) 在 HTTP Mock 的最终请求字节验证排队取消内容未发送，同时确认只发生一次模拟请求。该结果只说明上下文和执行机制符合约定。

## 需要优先解决的结构性问题

1. **证据要从学习现场出发。** [Study 的片段范围](../../agent-service/src/lecturelens_agent/study/learning_scope.py) 支持严格选段及显式扩大范围。[Java 的 TUTOR_SEARCH](../../backend/src/main/java/com/example/courselingo/study/StudyEvidenceAuthority.java) 目前拒绝作用域和时间窗口。用户在某秒发问不保证 Tutor 看见该秒。建议先新增可版本化的选段契约，让检查、检索、回读和恢复均回显同一范围。只有明确获得用户同意才能扩大到整课。旧服务不认识新契约时拒绝执行。先做错课、过期、删除、范围外片段和追问切换测试。
2. **区分召回和教学。** [Java 混合排序](../../backend/src/main/java/com/example/courselingo/study/TutorEvidenceRanking.java) 逐查询分词计算 BM25 并融合向量排名，随后 Python 再跨查询融合。两次融合的输入维度不同。一次最多三个子查询，混合策略每个最多两页向量检索，再分批回读。先记录子查询、页数、授权后去重数量、命中区间、延迟和召回缺口，避免记录私人正文。再比较按解释单元聚合邻段和现有排序。未实测前不能把扫描认定为线上瓶颈。[向量检索](../../agent-service/src/lecturelens_agent/store.py) 的归属、版本、快照和删除复查必须保留。
3. **统一执行约束，收缩提示。** [决策提示](../../agent-service/src/lecturelens_agent/study/runtime.py) 混入题型教学规则，900 token 又出现在运行时预留、提示与 [Provider](../../agent-service/src/lecturelens_agent/study/provider.py) 参数。建议由一个任务契约生成工具可用集合、预算提示和实际参数。模型只做需要判断的教学工作。把权限、重复调用和答案键校验放在程序中。不要让模型把缺少依据的答案改写得更像正确答案。
4. **回放不变量要共用。** [模型调用日志](../../agent-service/src/lecturelens_agent/study/call_journal.py) 在预留前核对请求指纹。工具回放在 Study 和 [选择题](../../agent-service/src/lecturelens_agent/study/choice_graph.py) 路径会校验名称和参数，[闪卡](../../agent-service/src/lecturelens_agent/study/flashcard_graph.py) 和 [反馈](../../agent-service/src/lecturelens_agent/study/feedback.py) 的提前返回分支直接取已存结果。保存时另有冲突检查。建议先构造恢复中同 ID 异参的测试，再把校验移入共享的读取边界。这是静态差异，尚未证明正常使用会触发错误回放。
5. **拆开产品与实验的发布边界。** 当前 Tutor 运行在 `lecturelens_real_eval` 包下。[构建摘要](../../agent-service/src/lecturelens_real_eval/tutor/flash_ledger.py) 覆盖包内全部 Python 文件，实验代码改动也会改变试用身份。建议把活跃运行时迁到产品包，保留历史源码及导入兼容层，将授权明确绑定实际传输、Prompt、检索、模型、结算和发布代码。先在独立库对比新旧非取消请求、预算、检查点和错误码，再移除兼容层。

## 如何判断 AI 有没有变好

- [AU](../../eval/phase-completion/FINAL_AU.md) 的新目标 8/8 限于已见课程与当时模型。[后续 T3](../../eval/study-development-20261115.md) 实际执行 16/20，暂定 13 通过，协议失败早停。不同候选和任务不能合并成趋势。
- [L4](../../eval/l4-benchmark/README.md) 在 3 门课 6 讲、72 个可答问题各重复 3 次的条件下，RAG、Light、Study 严格正确率依次为 41.7%、71.8%、42.6%。含拒答题时各 288 次，产品失败为 0、1、83，Study 中 63 次为复核契约错误。历史 P95 为 1.62、7.76、23.6 秒。引用全支持判定一致性 κ 仅 0.44，且裁判校验有已知缺陷。此结果支持优先验证 Light，不能承诺其当前速度或真实教学效果。
- [LL-P16](../../eval/ll-p16-holdout/RESULTS.md) 的选择性邻段策略将全要点证据覆盖从 6/48 提高到 12/48，严格正确从 30/48 到 33/48，差值 95% 区间含零。跨段题两组完整覆盖均为 0/9。下一轮在新课程上预注册比较，旧 60 题仅作诊断。
- 新候选冻结前用新开发课程按中文问英文课、跨段推导、选段追问、取消后追问、证据缺失分层。先测无需生成的证据覆盖，再固定相同证据比较 Prompt。正式复评须另取未见课程，预登记样本量、最大调用及重试、停止条件、时限和幂等键。以课程为分组报告配对差值与不确定性。保留失败、拒答和裁判无效项，抽样盲核相邻断言与引文是否相符。只有引用安全和拒答不退化、学习者在新例题上的表现有可信改善，才扩大默认覆盖。否则保留实验入口。

## 本次接口与候选身份

[LIST](../../agent-service/src/lecturelens_real_eval/tutor/store.py) 在原有 owner、course、engine、experiment 过滤下关联第一个回合，仅活动且版本一致时带出首问，空会话或旧版会话为 null。首问是私有内容，取消不会抹除本人历史。Java 保留授权与版本复查。新客户端仅取一个详情，遇旧服务缺字段时显示编号并允许逐项打开。未给课程外的搜索或遥测增加访问权。验证见 [Tutor 测试](../../agent-service/tests/test_tutor.py) 和[浏览器记录](verification.md)。

本次 Study 清单核对通过，开发身份为 `study-content-fce4d4e7cf91a757`。Tutor 的 `build_digest()` 为 `b136007d5822d79cc59007caf8a20ae614a43591b1c29d6abab8c6b554b690d9`。新摘要不得沿用旧试用收据。切换前核对旧账本、未决调用与新授权。未修改历史试验或开展真实模型复评。
