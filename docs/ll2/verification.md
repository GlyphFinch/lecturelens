# LectureLens 2.0 开发候选复验

本文为首轮快照。后续代码、实测和未通过项见[第二轮报告](ai-round.md)。

2026-12-12，上海时间。结论适用于本地隔离实例与合成视频。未发布，未连接用户的生产库，未调外部生成、转写或裁判模型。完整产品建议见[决策与阶段](README.md)。

## 快照与还原

| 对象 | 本次记录 |
| --- | --- |
| 原始工作区 | `main` 在 `e49c3a2a9733d020efc2bc57aa4ae3ab237eb2d4`，起始无修改，落后当时远端 21 个提交。另保留本地分支 `codex/ll-original-1212` |
| 比较基线 | 当时核对的 `origin/main` 为 `b02ca48981a4d60589ac92463c53d5d04fb9df96`，含较新的检索、盲测与 CI 改动。从此提交另建 Git 工作树 `codex/ll2-learning`，避免覆盖原始 checkout |
| 范围 | 313 个可达提交，跟踪 3,005 个文件，其中 eval 1,315 个、docs 91 个。清点全树，沿真实路径追源码、数据结构、历史改动、失败评测及测试替身。未逐行审阅全部文件或私有档案。无法据此识别每段代码由哪代 AI 编写 |
| 重点历史 | 用 `git show` 查看 `c3b666f` 的提前学习、`0e392ea` 的字幕、`05f7fce` 的视频工作区、`aecacb9` 的演示、`5a8ffe4` 的检索、`b59db34` 的保留集、`4ddc36b` 的 CI 和 `b02ca48` 的拒答判断。另见[历史模型结论](agent.md) |
| 回滚 | 原 checkout 可直接继续用。与基线对照用 `git diff b02ca48...codex/ll2-learning`，回退用同一基线的部署包或在新分支逆序 revert。未改表、重写 Git 历史或替换运行中用户服务。恢复旧客户端前保存新增本地自测，旧代码重新保存可能丢掉可选字段。切换真实试用前停发并结清未决调用 |

实施提交按顺序为 `01c8ec5`（媒体与课程列表）、`21e43e2`（Tutor 上下文与会话）、`9b21049`（学习体验）、`b937ff3`（演示与依赖）。从原始版本到本候选的差异还包含主线原有的 21 个提交。评审本轮请以 `b02ca48` 为起点。

## 逐步体验

真实 Chromium 运行 Vue 构建、Java、Python 与隔离基础设施。桌面 1440×900，平板 768×1024，手机 390×844。窄屏为触摸仿真，未用实体手机或屏幕阅读器。部分故障和极端列表用浏览器拦截构造，见[普通流程](../../frontend/tests/browser/mockLearningPath.spec.mjs)、[产品场景](../../frontend/tests/browser/productExperience.spec.mjs)、[交互回归](../../frontend/tests/browser/phase4Repair.spec.mjs)和[合成课](../../frontend/tests/browser/round3Lesson.spec.mjs)。

1. **入口 · 已修复**　[旧首页](screens/home-before.png)的单测要求存在三个 /demo 链接，但公开账号需要独立构建配置。[新首页](screens/home-390.png)在普通栈进入注册，在合成课进入访客课程库。配置共享演示后才指向 /demo。共享站未实机验证。三张旧 WebP 与 docs/images 的 Git 对象相同，仅移除 public 下重复份。
2. **找回进度 · 已修复**　之前合成课把固定 42% 当学习进度。现在按播放位置和时长计算，拖动后回课程库核对。成功任务显示“可以学习”，附加资料可能未完成。运行中任务的提前学习由服务端显式控制。
3. **核对出处 · 已验证**　[桌面](../../frontend/public/images/lesson-source.png)与[手机](screens/source-mobile.png)保留播放器，点引用先看课程原句，主动回看才移动播放。预设回答有演示标识。双语切换、章节定位和两个访客隔离均在用例内。
4. **独立回想 · 新增**　[创建自测](screens/compose-mobile.png)时播放器在 01:04，选择同一问题的 00:00 出处，问题可改，已有草稿受保护。保存后先隐藏答案，刷新后可[定位、展开与自评](screens/recall-mobile.png)。测试观察到没有浏览器发往 Study 命令或 Tutor 会话的新 POST。它不判分，也不调用调度算法。课程笔记按账号和课程存于本地，共享设备仍有隐私风险。
5. **练习与订正 · 部分完成**　提交选择、看证据与解析、回看错题可在模拟课操作。修复前练习选择“仅限选中范围”，切笔记返回变为“整节课程”，回归先失败，修复后 3 个尺寸通过。保留的是同课页面内下次练习的范围。整课 Tutor 仍缺约束到当前片段的接口。
6. **未解决**　切换标签时的状态依赖组件缓存。移动端长页面上方的固定播放器挤压阅读空间，滚动时仍可见表单边缘。下一步用真实手机软键盘、低视力放大、撤权和弱网一起验证。试用授权、真实模型跨段解释及延迟迁移题不在本轮通过范围。

## 可运行结果

| 检查 | 结果 | 解释 |
| --- | --- | --- |
| 前端基线 | 373 项通过，桌面和手机核心路径 2 项通过 | 原测通过仍遗漏范围丢失、入口与学习状态语义 |
| 前端候选 | 51 个测试文件，377 项通过，vue-tsc 与 Vite 构建通过 | 列表恢复、存储配额、草稿、缺省入口等。浏览器测试单列 |
| Java | 2,121 通过，无跳过，Maven package 约 128 秒 | JDK 21，独立 MySQL 8.4，部分测试使用 H2 或替身。先失败的列表与真实 FFmpeg 回归见[媒体证据](pipeline.md)。115 项定向测试包含在内 |
| Python | 1,558 通过，2 跳过，2 个弃用告警，287.47 秒。Ruff 检查与格式通过 | Python 3.12，独立 PostgreSQL 17、pgvector 0.8.6 与验收库。缺少 PHASE1D_FAILURE_ZIP 私有离线归档。警告来自 Starlette 测试客户端及证书解析。取消上下文的 3 项回归先失败后通过 |
| 脚本 | demo 25、CI 24、进程管理 14 项通过 | 包含演示实例标识、构建目录、所有权与停止行为。工作流 YAML 可解析。未在 GitHub 执行完整流水线 |
| 依赖 | 原锁文件 npm 审计门禁阻塞 6 条，更新后 0 条、0 豁免 | 仅开发依赖链 glob 14.0.9、minimatch 11.0.12、ws 8.23.2。未改变生产依赖声明。审计通过只覆盖当日对应公告 |
| 普通栈 | 42/42，约 2 分钟 | 三种视口。独立普通栈就绪 63 秒 |
| 合成课 | 新实例 8/8，约 1.6 分钟 | 桌面和手机。新实例就绪 64.4 秒。复用旧实例另有一次仅 2/8，见下文。两栈已有 JAR、依赖和公开向量模型缓存 |
| 项目费用 | 真实模型、ASR、裁判供应商发送 0，重试 0，未决 0，项目调用费 0 | 两个独立研究任务 LL2-A/B 均无项目模型请求。开发助手、检索服务自身的 token 和账单不可见，记 UNKNOWN |

浏览器使用 Playwright 1.65.1，本机未安装默认的 Chromium 1255 构建，第一次启动失败。通过仅在本地指定缓存中的 1248 构建（Chrome for Testing 156.0.8078.4）完成上表流程。浏览器批次早于最后三项开发依赖锁文件更新。未将本机路径写入项目配置。没有跑完整远端 CI、生产恢复、外部供应商或跨浏览器矩阵。

### 反例必须保留

同一实例连续创建访客，第一轮候选 8/8，稍后重测 2/8。页面等待“继续学习”或入口超时。按任务对齐 Java 事件，连续三次从 mq_message_send_completed 到 mq_message_consume_requested 分别约 61.0、65.9、64.8 秒，随后执行不到 1 秒。同期有独立 Python 套件运行，因果关系未知。未放宽超时或关闭断言。全新实例 8/8 仅证明启动路径可用。复现时对同一隔离实例串行执行两轮，分别保存输出并比较消息发送、接收和执行时间，首轮异常即停。禁止切到真实供应商重试。

## 性能基线

[原始汇总](browser.json)取自合成课点击“继续学习”到对应元素或视频帧可用。每格为首次 / 再次，单位毫秒。关闭浏览器缓存，复用运行中的服务与同一访客。手机默认隐藏助手。每条件各一次，不能估算 P95、因果加速或线上 SLA。

| 条件 | 当前字幕 | 视频可用 | 桌面助手 | 采样窗口同源 API 数 |
| --- | ---: | ---: | ---: | ---: |
| 基线桌面 | 300 / 149 | 405 / 263 | 914 / 357 | 11 / 11 |
| 候选桌面 | 122 / 127 | 191 / 200 | 241 / 241 | 10 / 10 |
| 基线手机 | 142 / 131 | 235 / 192 | — | 11 / 11 |
| 候选手机 | 137 / 109 | 221 / 153 | — | 10 / 10 |

两条会话的详情 GET 从 2 降到 1。旧逻辑按列表并发拉取，最多 20 条。现在 [LIST](../API.md) 携带首问，只读一个详情。低带宽下仍须衡量首问的字节成本。

参考 [Vue 的按需加载建议](https://vuejs.org/guide/best-practices/performance.html)，在同一机器从基线 Git 归档和候选分别构建 Round 3。对 index.html 的 src、href 中直接引用的 JS 与 CSS 求和，含 modulepreload。括号内为每个文件独立 gzip 等级 6 后求和。单位字节，不含图片、视频、动态路由后续请求及响应头。

| 资源 | 基线 | 候选 |
| --- | ---: | ---: |
| HTML 直接引用 JS | 1,419,365 (453,315) | 455,579 (164,337) |
| HTML 直接引用 CSS | 484,388 (67,767) | 116,710 (17,129) |
| 全部构建 JS | 1,440,620 (461,043) | 803,978 (283,983) |
| 全部构建 CSS | 487,439 (68,698) | 224,407 (38,949) |

直接引用的 JS 从 1 个文件变为 9 个，页面仍有动态组件和截图。这里只判断传输负担的变化。后续在真实网络测资源瀑布、首屏最大内容绘制和交互延迟，再决定预取策略。

## 复现

在开发候选的独立 checkout 中，按[部署说明](../DEPLOYMENT.md)准备 Java 21、FFmpeg、Node 24、Python 3.12、uv、Docker Compose 和 Playwright Chromium。使用[工作流](../../.github/workflows/ci.yml)中 agent-service-test 与 backend-test 的隔离数据库设置。MySQL 库名为 `lecturelens_system_model_test`，本机映射 23627，设置同一测试库的两套 JDBC 变量。PostgreSQL 映射 25741，创建 `lecturelens_agent_test`、测试库的 vector 扩展和独立空的 `lecturelens_agent_acceptance`。以下命令假设已经向本地环境导出测试连接变量。禁止使用用户课程库。长检查遵循[本地进程说明](../LOCAL_CHECK_EXECUTION.md)。

```bash
set -e
run_id=$(date +%s)
(cd agent-service && uv sync --frozen --offline)
timeout --kill-after=10s 660s python3 scripts/dev/run_check.py \
  --name "agent-$run_id" --cwd agent-service --timeout 600 -- bash -ec \
  '.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests && .venv/bin/python -m pytest -q -rs'
timeout --kill-after=10s 660s python3 scripts/dev/run_check.py \
  --name "java-$run_id" --cwd backend --timeout 600 -- bash -ec \
  'export MYSQL_JDBC_URL="$SYSTEM_MODEL_TEST_JDBC_URL" MYSQL_USERNAME="$SYSTEM_MODEL_TEST_MYSQL_USER" MYSQL_PASSWORD="$SYSTEM_MODEL_TEST_MYSQL_PASSWORD"
   bash mvnw -B package'
timeout --kill-after=10s 360s python3 scripts/dev/run_check.py \
  --name "web-$run_id" --cwd frontend --timeout 300 -- bash -ec \
  'npm ci --no-audit && npm run test:unit -- --maxWorkers=3 && npm run build'
for suite in demo ci dev; do
  python3 -m unittest discover -s "scripts/$suite/tests"
done
```

离线同步要求本机已有锁定依赖缓存。npm 安全检查单独按 CI 运行 `npm audit --json` 与 `scripts/ci/npm_audit_gate.py`。本次锁更新后重新执行 npm ci、单测与构建，另以 VITE_ROUND3_DEMO=true 重建，和浏览器检测过的合成课 dist 逐文件比较一致。

```bash
set -e
run_id=$(date +%s)
mkdir -p ".demo/recheck-$run_id"
export LECTURELENS_DEMO_INSTANCE="std-$run_id"
trap 'bash scripts/demo/down.sh' EXIT
bash scripts/demo/up.sh
timeout --kill-after=10s 560s python3 scripts/dev/run_check.py \
  --name "standard-$run_id" --cwd frontend --timeout 500 -- env \
  LECTURELENS_DEMO_INSTANCE="$LECTURELENS_DEMO_INSTANCE" \
  npm run test:learning-path -- mockLearningPath productExperience phase4Repair
bash scripts/demo/down.sh
trap - EXIT
export LECTURELENS_ROUND3_INSTANCE="lesson-$run_id"
trap 'python3 scripts/demo/round3/launch.py down' EXIT
python3 scripts/demo/round3/launch.py up
port=$(node -p 'require("./.demo/stack-" + process.env.LECTURELENS_ROUND3_INSTANCE + "/state.json").ports.WEB_PORT')
timeout --kill-after=10s 560s python3 scripts/dev/run_check.py \
  --name "lesson-$run_id" --cwd frontend --timeout 500 -- env \
  LECTURELENS_ROUND3_PORT="$port" LECTURELENS_SCREENSHOT_DIR="$PWD/.demo/recheck-$run_id" \
  npm run test:learning-path -- round3Lesson --project=desktop --project=390px
python3 scripts/demo/round3/launch.py down
trap - EXIT
```

证据位于本机忽略目录 `.data/dev-checks/<name>` 与 `.demo/recheck-<时间戳>`。本次关键记录名为 baseline、scope-before、scope-green、ll2-a-red、ll2-java-red、java-suite、pg-final、std-check、lesson-final（失败）、lesson-clean、deps-final（失败）、deps-fixed 和 web-locked。仅提交合成画面和聚合数字，保留失败记录，未提交运行密钥或原始日志。用 `git archive b02ca48 frontend` 可将旧前端解到空目录，用原锁文件和同一 Vite 开关重新计算资源体积。
