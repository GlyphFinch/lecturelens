# LectureLens 本地部署指南

## 个人学习环境（实验性，可能计费）

使用独立实例名。先从安全环境注入媒体准备所需的 `LECTURELENS_LLM_API_KEY`。执行 `python3 scripts/dev/learn.py up --instance personal-learning --daily-questions 8` 后按本机提示注册，再配置个人决策和复核连接。`--daily-questions` 按账号统计每个 UTC 日的 Tutor 模型调用，单题和复核独立计数。一次查证最多调用三次。选用 `--ocr` 需要本机 Tesseract；`--speech` 会在内嵌字幕不可用时授权百炼识别音频。停止使用 `python3 scripts/dev/learn.py down --instance personal-learning`。启动前核对[数据范围、依赖和质量限制](ll2/personal-learning.md)。

`learn.py` 对两条翻译路径都关闭失败后的自动拆批，每批只尝试一次，以控制额外计费。一个批次校验失败可能使整课译文、学习包和导出不可用。已完成的原文仍可用于提问。其他启动方式使用各自的翻译配置。

[P5 实验](ll2/p5.md)沿用个人 Flash 连接，无新增模型配置、数据库迁移或 Java、前端变更。升级或回退前先停止新查证并排空在途任务，再切换 Python。全课自动找图取得画面后可能启用一次 low 推理，每轮仍最多调用三次。核对个人额度、补图与追问的等待时间，单轮成本可能增加。强视觉对照未接入运行服务。

[P4.4 实验](ll2/p44.md)只更新 Python Tutor，沿用既有查证授权、数据库、模型调用上限和 Java 时间轴。新建全课查证按请求时刻取图，旧检查点仍能恢复原有扫描。滚动切换或回退前排空在途查证，避免旧进程接收新检查点。需要屏幕词索引时，在导入课程前为本地学习栈启用 `--ocr` 并配置 Tesseract 的相应语言包。无 OCR 时仍可按原文定位。长课首轮可能发送更多字幕，先核对个人连接用量、缺证处理和跨轮交付。尚未验证生产可用性。

历史版本 [P4.2](ll2/p42.md) 沿用现有 Java 取帧接口与数据库。升级或回退前排空 Tutor 任务，避免不同版本交叉处理候选画面和待补图状态。更新 Python 和前端后，在隔离环境核对自动找图、跨轮重看和出处播放。查证可能额外触发两批本地解码，每轮模型上限仍为三次。

从 P4 升级到 [P4.1](ll2/p41.md) 时先排空 Tutor 任务，再更新 Python 和前端。无需新增数据库迁移。新版本会发送 DeepSeek 函数声明，使用新版画面、查证与文字引用协议。回退前也要排空任务，旧进程无法解析新版待发布的检查点。

启用 [P4 个人查证](ll2/p4.md) 前，先停止接收新提问，排空 Tutor 任务，备份 PostgreSQL，再协调更新 Python、Java 和前端。由单个新版 Python 实例先完成初始化。`tutor_personal_call` 的主键改为 `(turn_id, call_no)`，历史记录的调用序号为 1，另按轮次和请求摘要去重。确保初始化账号拥有修改表结构的权限。Java 增加查证网关，MySQL 不变。需要停用时先撤下查证入口并排空任务，保留兼容多笔记录的服务与数据。直接回滚主键会与已有的多笔调用冲突。

仅升级到[连续辅导新协议](ll2/teaching.md)前排空 Tutor 和单题在途任务，再更新 Python 和前端。无需新增表或变更 Java API。回退时同样先排空，旧版缺少新题的反馈协议，无法继续处理这些题目的新反馈。保留历史数据和配额记录。

维护已有开发实例时，先核对运行中 Java 包的摘要、前端工作目录、Agent 的虚拟环境及 ASGI 入口。[本地恢复与验收](ll2/practice-reliability.md#本机运行核对)记录了本轮个人连接模式的设置。这些用户级服务配置只在该开发机生效。新建隔离实例仍使用上面的启动器。

## 2.0 本地候选

从本仓库根目录运行 `python3 scripts/demo/round3/launch.py up`。默认沿用 `ll-p07-round3`。独立测试请先导出唯一的 `LECTURELENS_ROUND3_INSTANCE`，用同一环境运行 `python3 scripts/demo/round3/launch.py down`。新实例沿用默认端口 5196，启动前检查占用。通用演示的 `LECTURELENS_DEMO_INSTANCE` 是另一套实例名。两者依次运行。启动时重新构建前端，当 JAR 缺失，或 pom.xml、src/main 文件时间晚于 JAR 时重新打包。切换到旧时间戳源码、删除类或跨分支回滚后，先在 backend 下运行 `bash mvnw -DskipTests clean package`。普通栈的 `--real` 不会自动启用 Light Tutor。具体检查和已知限制见[本地复验](ll2/ai-round.md)。

Round 3 使用 MySQL outbox 认领和本地投递，无需启动 RocketMQ。只在回环地址、Mock ASR、关闭 broker、开启 Flyway 和处理管线的配置下启用。不要把该设置用于生产。常规演示仍走 RocketMQ。切换版本时先停止独立实例，保留卷，避免混用不同版本的 worker。

本文说明如何在本机部署 LectureLens，并使用部署者自己的基础设施密码和 AI Provider 凭据。产品能力与验证数据见[项目主页](../README.md)。只想在本机看一遍完整流程时，`scripts/demo/up.sh`（默认 Mock，`--real` 使用自己的 OpenAI-compatible key）会自动完成下面的大部分步骤，见[一键启动](../README.md#一键启动)。

## 部署说明

LectureLens 不提供作者托管的后端、共享账号或共享 API Key。MySQL、Redis、MinIO 和 RocketMQ 运行在使用者自己的环境中；ASR、LLM 与 VLM 请求使用部署者向第三方 Provider 申请的凭据，调用费用和数据合规责任也由部署者承担。

普通流水线优先使用合格的内嵌字幕。已有字幕的视频也可能向配置的 ASR 供应商发送音频，具体条件见下方 ASR 配置。OCR 与 VLM 均为可选能力，关闭后不影响字幕、翻译、章节、学习资料和导出主链路。

[系统模型管理](SYSTEM_MODEL_MANAGEMENT.md)已接入 Java 文本、视觉和 ASR，默认 `SYSTEM_MODEL_CONFIG_ENABLED=false`；未启用时仍走原模型路径。启用需要 `FLYWAY_ENABLED=true` 及进程环境中的 `SYSTEM_MODEL_MASTER_KEY`（Base64 编码的随机 32 字节），缺失主密钥在启动时明确失败。V25 的历史账号默认 USER，首个管理员通过离线 CLI 指定；ASR 绑定支持热切换，管理员页面为 `/admin/settings/models`，仅管理员可见且后端逐接口授权。手动连通性测试默认禁止，部署者可用 `SYSTEM_MODEL_PROBE_ALLOWED_ORIGINS` 指定精确 origin 白名单；仍禁止私有地址、代理和重定向，固定 10 秒 / 每实例两并发 / 64 KiB 响应上限。现有 LangChain4j 路径保持默认关闭；系统层启用时要求关闭它，绑定使用直接 Chat Completions 适配器。

V25 must be applied before this Java binary serves authenticated traffic, including when `SYSTEM_MODEL_CONFIG_ENABLED=false`, because account queries include the new role column. Verify the migration and retain the additive schema on rollback. Follow the [integration rollout and snapshot guard constraints](SYSTEM_MODEL_MANAGEMENT.md#integration-with-structured-learning-scope); earlier workers must be stopped before snapshot-bearing traffic resumes.

模型使用记录还需要先应用 `R__course_qa_model_usage.sql`，系统配置关闭时也需要。它增加三个可空 QA 关联字段，保留 V25 水位以兼容待整合 #35 的 V26–V31；不要用 outOfOrder 或修改既有迁移替代。回滚保留增量字段与历史记录，见[迁移与回滚约束](MODEL_USAGE.md#mysql-迁移与回滚)。

系统层启用后，启动会把当前部署默认及加密凭据写为不可变版本；新任务创建时冻结版本，运行中的任务继续原版本。多实例应提供相同主密钥和部署默认。切换回未启用系统层的旧 worker 前应先排空已冻结任务，不让旧 worker 忽略新快照；现有无快照任务首次接管标记 ADOPTED。普通配置保存不需要重启。历史及执行查询不会返回版本原文或密文；本次实现仅在隔离测试环境验收，没有修改线上配置。

## 环境要求

- Java 21
- Node.js 24 LTS、npm 和 Git
- Docker Desktop 或 Docker Engine，以及 Docker Compose v2
- 可在终端调用的 FFmpeg 与 FFprobe
- Tesseract OCR（可选；不启用 OCR 时无需安装）
- 部署者自己的 SiliconFlow 或百炼 ASR 与 OpenAI-compatible LLM/VLM 凭据

## 1. 克隆仓库

PowerShell、Linux 和 macOS 均可使用：

```bash
git clone https://github.com/a27497/lecturelens.git
cd lecturelens
```

## 2. 创建本地配置

配置模板是 [`.env.real-ai.example`](../.env.real-ai.example)。

Windows PowerShell：

```powershell
Copy-Item .env.real-ai.example .env
```

Linux/macOS：

```bash
cp .env.real-ai.example .env
```

`.env` 已被 Git 忽略。填写后的文件不得提交到仓库，也不要粘贴到 Issue、日志、聊天记录或截图中。后续命令均在仓库根目录执行，除非章节另有说明。

## 3. 基础设施配置

至少检查并替换以下变量：

```text
MYSQL_ROOT_PASSWORD
MYSQL_USERNAME
MYSQL_PASSWORD
REDIS_PASSWORD
MINIO_ROOT_USER
MINIO_ROOT_PASSWORD
STORAGE_MINIO_ACCESS_KEY
STORAGE_MINIO_SECRET_KEY
JWT_ACCESS_SECRET
```

所有 `change-me-*` 值都必须更换。`JWT_ACCESS_SECRET` 至少使用 32 个字符的随机字符串。`STORAGE_MINIO_ACCESS_KEY` 与 `STORAGE_MINIO_SECRET_KEY` 必须分别和 Compose 使用的 `MINIO_ROOT_USER` 与 `MINIO_ROOT_PASSWORD` 保持一致。

模板还包含数据库名、bucket、RocketMQ topic/group、Host Port 和后端连接地址。使用默认端口时无需调整；需要改端口时按第 8 节同步修改。

## 4. ASR 配置

系统配置层开启时，`ASR_TRANSCRIPTION` 绑定可切换百炼/SiliconFlow；任务创建时冻结供应商，新绑定仅影响新任务。无绑定沿用下方 provider/enabled/Mock 配置；绑定失败不回退 Mock。完整端点、分片限制与旧快照升级要求见[系统模型管理](SYSTEM_MODEL_MANAGEMENT.md#asr-运行时选择)。下面保留 SiliconFlow 配置。百炼同步转写、显式 provider 选择及推荐分片参数见[百炼 ASR](ASR_BAILIAN.md)。凭据由运行环境注入；启用百炼需要包含该实现的新构建产物，仅修改环境变量不能升级旧 JAR。

```dotenv
SILICONFLOW_ASR_ENABLED=true
SILICONFLOW_API_KEY=your-own-key
SILICONFLOW_ASR_BASE_URL=https://api.siliconflow.cn
SILICONFLOW_ASR_MODEL=FunAudioLLM/SenseVoiceSmall
COURSELINGO_ASR_TRANSCRIPT_STRATEGY=EMBEDDED_SUBTITLE_FIRST
```

默认策略 `EMBEDDED_SUBTITLE_FIRST` 在提取音频后检查内嵌字幕。找不到匹配语言的受支持轨道、探测或转换失败、字幕数量或覆盖率不达标时，流水线会尝试 ASR。已冻结静音切分策略的 [V2 任务](PIPELINE_TRANSLATION_V2.md)直接走分片转写路径。成功使用字幕时可能出现 `provider=embedded-subtitle` 的转写记录，不能将它计为外部 ASR 调用。

原视频播放和手动字幕探测依赖 `UPLOAD_CHUNK_STAGING_DIR` 下的合并文件，默认位于 JVM 临时目录的 `courselingo/chunks`。部署时应给它配置持久且仅服务可访问的目录。处理任务可从 MinIO 恢复部分本地缓存，播放接口本身不会执行恢复。

上传会话需固定路由到同一 Java 进程。分片发布使用同目录原子重命名，完成操作在进程内按会话互斥。MinIO 和 MySQL 均确认成功后，默认仅释放本次合并的分片，不扫描旧目录。需保留分片时设置 `UPLOAD_RETAIN_STORED_CHUNKS=true`。容量规划要包含并发上传时的分片和合并原片两份空间，以及失败或中断后残留的文件。

如果要使用其他兼容服务，请填写其实际 Base URL 和模型名，并先确认接口与项目调用方式兼容。

## 5. LLM 配置

```dotenv
OPENAI_COMPATIBLE_ENABLED=true
OPENAI_COMPATIBLE_API_KEY=your-own-key
OPENAI_COMPATIBLE_BASE_URL=https://your-provider.example/v1
OPENAI_COMPATIBLE_MODEL=your-model
```

文本 Provider 必须兼容 OpenAI Chat Completions 接口。翻译、学习资料、章节、课程问答和融合可以分别覆盖模型：

```text
COURSELINGO_AI_MODEL_TRANSLATION
COURSELINGO_AI_MODEL_LEARNING_PACKAGE
COURSELINGO_AI_MODEL_CHAPTER
COURSELINGO_AI_MODEL_QA
COURSELINGO_AI_MODEL_FUSION
```

不需要分别路由时，可以让这些变量保持模板中的同一模型。模型名称必须是 Provider 当前实际开放的名称。

## 6. VLM 配置

启用视觉分析：

```dotenv
COURSELINGO_VISION_ANALYSIS_ENABLED=true
OPENAI_COMPATIBLE_VISION_API_KEY=your-own-key
OPENAI_COMPATIBLE_VISION_BASE_URL=https://your-provider.example/v1
OPENAI_COMPATIBLE_VISION_MODEL=your-vision-model
```

视觉 Provider 必须支持 OpenAI-compatible 多模态请求。Vision Base URL 可以和文本 LLM 相同，也可以不同；Vision Model 必须支持图片输入，不能直接假定文本模型也具备视觉能力。

[`.env.real-ai.example`](../.env.real-ai.example) 中的 Qwen3-VL 配置来自保留的真实视频回归。Provider 下架或重命名模型后，应替换为当前可用的视觉模型。

关闭视觉分析：

```dotenv
COURSELINGO_VISION_ANALYSIS_ENABLED=false
```

关闭 VLM 不影响基础字幕、翻译、章节、学习资料和导出。

## 7. OCR 配置

启用本地 OCR：

```dotenv
COURSELINGO_VISION_OCR_ENABLED=true
COURSELINGO_VISION_OCR_COMMAND=tesseract
COURSELINGO_VISION_OCR_LANGUAGE=chi_sim+eng
```

确保 `tesseract` 可在启动后端的同一终端中执行，并已安装所配置的语言包。

不使用 OCR：

```dotenv
COURSELINGO_VISION_OCR_ENABLED=false
```

关键帧、OCR 和 VLM 使用独立开关；没有 OCR 结果时，应分别检查命令、语言包和 OCR 开关。

## 8. Host Port 与后端连接映射

| Docker Host Port | 后端连接配置 |
| --- | --- |
| `MYSQL_HOST_PORT` | `MYSQL_JDBC_URL` 中的 MySQL 端口 |
| `REDIS_HOST_PORT` | `REDIS_PORT` |
| `MINIO_API_HOST_PORT` | `STORAGE_MINIO_ENDPOINT` |
| `ROCKETMQ_NAMESRV_HOST_PORT` | `ROCKETMQ_NAME_SERVER` |
| `ROCKETMQ_PROXY_HOST_PORT` | `ROCKETMQ_ENDPOINT` |

修改容器 Host Port 时，必须同步修改右侧后端连接配置。只改 Host Port 会让容器正常启动，但后端仍连接旧端口。

MinIO Console 端口不用于后端连接。普通使用者通常也不需要修改 RocketMQ Broker 的 `10909`、`10911`、`10912` 端口。

## 9. 启动基础设施

```powershell
docker compose --env-file .env up -d
docker compose --env-file .env ps
```

Compose 配置见 [`compose.yaml`](../compose.yaml)。它会启动 MySQL、Redis、MinIO、RocketMQ NameServer 和 RocketMQ Broker/Proxy，并初始化 MinIO bucket。确认容器状态正常后再启动后端。

自管 MySQL 在启用 binlog、由非 SUPER 账号执行迁移时，需要设置 `log_bin_trust_function_creators=ON`，或由具备所需权限的账号执行 V25。
V25 创建配置版本和审计保护触发器；缺少该设置或权限会报 `HY000/1419`。Compose 已设置该实例参数，binlog 保持开启。
该参数放宽实例内触发器/函数创建的 binlog 权限检查，不授予应用账号 SUPER；迁移账号仍需相应的数据库级 DDL/触发器权限。

当前固定 MinIO vendor 镜像的匿名获取问题仍未修复，普通部署配置保留原始镜像 pin。CI 的无 Key Mock E2E 显式加载 [`compose.ci-minio.yml`](../compose.ci-minio.yml)，通过 [`Dockerfile.ci`](../infra/minio/Dockerfile.ci) 从与原镜像 release 对应的同一 commit 的官方源码构建；源码归档 SHA256、Go 工具链和基础镜像 digest 均固定，不声称与 vendor binary byte-identical。该 CI 路径已在 fresh GitHub hosted runner 上通过完整 Mock E2E；远端结果和验证边界见 [CI 后续记录](REPOSITORY_CLOSEOUT.md#2026-10-07-successor-ci-only-minio-source-build)。

## 10. Windows PowerShell 启动后端

在仓库根目录使用进程级环境变量加载器：

```powershell
foreach ($line in [IO.File]::ReadLines((Resolve-Path ".env"))) {
    $trimmed = $line.Trim()

    if (-not $trimmed -or $trimmed.StartsWith("#")) {
        continue
    }

    $parts = $trimmed -split "=", 2

    if ($parts.Count -ne 2) {
        throw "Invalid .env entry: $trimmed"
    }

    $name = $parts[0].Trim()
    $value = $parts[1].Trim()

    if ($name -notmatch "^[A-Za-z_][A-Za-z0-9_]*$") {
        throw "Invalid environment variable name: $name"
    }

    [Environment]::SetEnvironmentVariable($name, $value, "Process")
}

Set-Location backend
.\mvnw.cmd spring-boot:run
```

变量只加载到当前 PowerShell 进程，不会修改用户级或系统级环境变量。保持该终端运行。

后端健康检查：

```text
http://localhost:8080/actuator/health
```

预期状态为 `UP`。

## 11. Linux/macOS 启动后端

不要直接执行 `source .env`。`MYSQL_JDBC_URL` 等值可能包含 `&`，简单 source 会把它解释为 shell 运算符。

在仓库根目录逐行加载：

```bash
while IFS= read -r line || [ -n "$line" ]; do
  line="${line%$'\r'}"

  if [ -z "$line" ] || [[ "$line" == \#* ]]; then
    continue
  fi

  key="${line%%=*}"
  value="${line#*=}"

  if [[ ! "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
    echo "Invalid environment variable name: $key" >&2
    exit 1
  fi

  export "$key=$value"
done < .env

cd backend
./mvnw spring-boot:run
```

保持终端运行，并访问 `http://localhost:8080/actuator/health` 确认状态为 `UP`。

## 12. 启动前端

另开终端，在仓库根目录执行：

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

浏览器访问 `http://localhost:5173`。开发服务器默认把 API 与健康检查请求代理到本地 `8080` 端口。

## 13. 首次使用

1. 打开前端并注册本地账号。
2. 登录后进入“上传课程”。
3. 选择本地课程视频。
4. 等待分片上传和媒体校验完成。
5. 选择源语言与目标语言。
6. 创建分析任务。
7. 在任务详情页查看实时进度。
8. 完成后查看原文、翻译、章节、学习资料、问答和视觉证据。
9. 下载 SRT、VTT、Markdown 或 JSON。

视频有合格内嵌字幕时，系统可能直接使用字幕；否则调用 ASR。OCR 和 VLM 是否产生结果取决于本地配置。处理时间与第三方费用取决于视频长度、所选模型和网络环境。

## 14. 停止服务

在前端和后端终端按 `Ctrl+C`，然后在仓库根目录停止中间件：

```powershell
docker compose --env-file .env down
```

`down` 会停止并移除 Compose 容器与网络，但保留持久数据。不要使用 `down -v`，除非明确希望连同 MySQL、Redis、MinIO 和 RocketMQ 的持久卷一起删除；删除前应先备份需要保留的数据。

## 常见问题

| 问题 | 检查方式 |
| --- | --- |
| 后端无法连接 MySQL/Redis | 运行 `docker compose --env-file .env ps`，检查密码和端口 |
| MinIO 上传失败 | 检查 MinIO 用户、密码、endpoint 和 bucket 配置 |
| AI 返回 401 | 检查 API Key、Base URL 和模型名 |
| 没有 ASR 调用记录 | 视频可能已经使用内嵌字幕 |
| 没有视觉分析结果 | 检查 VLM 开关、Vision API Key、Vision Base URL 和视觉模型名 |
| 没有 OCR 结果 | 检查 Tesseract、语言包和 OCR 开关 |
| 前端无法调用后端 | 检查后端健康地址和 `8080` 端口 |
| 端口冲突 | 修改 Host Port，并同步更新第 8 节列出的后端连接地址 |

## 安全说明

- 只使用部署者自己的基础设施密码和 AI Key，不要共享账号或凭据。
- `.env`、课程视频、日志、任务工作目录和生成制品不得提交到 Git。
- 第三方 AI 可能接收字幕或视频帧；启用前应确认 Provider 条款、费用、数据区域与合规要求。
- 不要在 Issue、PR、截图或故障日志中粘贴 API Key、Authorization、对象存储 key、本地路径或原始模型响应。
- LectureLens 当前面向本地部署，不承诺商业多租户隔离、在线 SaaS 可用性或性能 SLA。

## Study Agent 候选部署与回滚

维护环境的 Agent 已固定到 `bc2e6cc79f1a3311b90cc4d407f75d2e20048275`，与现有 Java jar 配套；Java、本地模型和前端构建保持原版本。Agent 使用独立、root 所有且只读的 release 目录及该提交的 `uv.lock`，通过[冻结启动器](../scripts/deploy/run_frozen_agent.py)沿用原环境加载器，仅切换 Python 路径并显式设置 `STUDY_FEEDBACK_ENABLED=true`。部署记录见[本轮验证](../eval/live-contract-fix-20261019/RESULTS.txt)。这次兼容性修复没有调用真实模型，不代替冻结 AU 的质量验收，也不证明线上完整学习闭环通过。

[从字幕准备单题](API.md#从字幕准备单题)沿用 Study 的签名、模型、授权和存储配置，无新增环境变量或迁移。先更新 Java 网关，再更新页面。旧网关不声明 `directPractice`，也没有按时间确认原文的接口。回滚时先回退页面，网关回退后索引不可用的选段练习需等待索引恢复。此能力只解除对单门课索引状态的依赖，标准 Agent 服务启动仍需配置嵌入模型。

候选部署前：

1. 记录当前 Java/Python 启动源、环境文件、模型路由哈希和数据库备份。
2. 使用 agent-service/uv.lock 的锁定依赖，并确认独立 PostgreSQL/pgvector 可用；Agent 配置示例见 ../.env.agent.example 和 ../agent-service/README.md。
   未发布工作区每个执行中的 Run 保留一个事务工作连接，外部 I/O 时处于 idle；另有独立 Session advisory lock 和 checkpoint saver 连接。该连接复用不持有跨外部调用的事务，不改变预算或取消围栏；连接容量应包含这些同时存活的连接。
3. 明确启用的学习功能开关。`STUDY_FEEDBACK_ENABLED` 的代码默认值为 false；`.env.agent.example` 和维护环境的启动器显式设置为 true。显式开启不等于发布授权；真实浏览器学习与人工质量验收仍须分别完成。
4. 只切换到已经冻结并验收的源码身份，不以工作区临时状态替代冻结候选。
5. 发布后先验证课程权属、Evidence revision、模型路由、取消/恢复和删除路径，再扩大流量。

反馈仅对课程所有者开放，保存作答后主动请求；公开课程素材不授予跨账号访问权。失败、取消或预算耗尽保留作答和原终态，可继续回看引用或查看参考答案，不自动切换模型或用旧反馈替代本次结果。引用时间按字幕片段区间显示，点击回到片段起点，不承诺逐词定位或自动评分。

普通启动方式可显式设置 `STUDY_FEEDBACK_ENABLED=false` 回退新反馈入口；本轮冻结启动器会强制显式启用，回退时须使用经审查的启动器版本或按演练方案恢复原启动源，不能只改被覆盖的环境值。已有作答、历史反馈和核对记录仍可访问。开关不取消在途 Run，应先通过授权入口取消或排空；修改进程启动环境通常需要重载 Agent，不是热配置 API。Java/Python Study 总开关、课程权属、版本栅栏和模型路由不随反馈开关改变。

回滚时停止新学习 Run，恢复原 Python 启动源和模型路由；Java/MySQL 的课程权威事实不迁移到 Python。PostgreSQL 中的 Agent 派生状态按已发布版本的兼容策略保留或清理，不通过手工改表伪造成功状态。原始运行预算与权限边界不得因发布或回滚而放宽。

早期 AU 验收使用的隔离 8084/8094/8095/5184 与测试 Redis 16381 已关闭；开发数据库和私有回放记录保留用于审计。当时线上配置未变；当前维护部署身份以本节开头及最新部署记录为准。

## P7 离线闪卡候选（本轮不部署）

闪卡/FSRS 仅在当前 worktree 以 Mock 验证；没有修改任何线上配置。新增 PostgreSQL 表与队列 fence
由 Python 初始化，Java 不执行迁移。读/评分可消费已有有效卡片，生成在 real 模式被明确拒绝。
不要将 P7 新状态改成旧 worker 能消费的状态。后续发布与真实 Provider 适配需独立审查和授权；
隔离启动与检查命令见 [P7 报告](../eval/p7-flashcards/REPORT.md) 和 [设计](P7_EVIDENCE_FLASHCARDS.md)。

### P8 Tutor（可选实验，未部署）

原默认启动命令不自动启用 Tutor。离线 Mock 调试使用 `lecturelens_real_eval.tutor.app:create_app --factory` 作为 ASGI 入口，并设置 `TUTOR_ENABLED=true`、`AGENT_LLM_MODE=mock`；网关沿用 Java `STUDY_AGENT_ENABLED` 与既有签名/课程权限配置。正常用户的 [Light Tutor 试学](LIGHT_TUTOR_TRIAL.md) 只在独立实例通过专用收据开启。[与真实 Study 联用](LIGHT_TUTOR_TRIAL.md#同时使用真实练习模型)需要 v2 联用收据和显式开启 `TUTOR_WITH_REAL_STUDY`，仅适合单用户隔离环境。Study 单题和反馈受相同账号、课程版本、有效期和停用状态约束，单列调用次数。保留数据库外的预留标记。禁止混用普通真实 worker。新增 PG 表通过初始化幂等 DDL 创建，Java/MySQL 无迁移。完整配置、预算、停止与回滚见 [P8 Tutor](P8_TUTOR.md)。
