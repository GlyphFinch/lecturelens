# LectureLens

[单用户试学边界](docs/ll2/paired-trial.md) · [本地候选与完整学习流程](docs/ll2/release.md) · [单题反馈、实测与局限](docs/ll2/feedback.md) · [2.0 设计与迁移计划](docs/ll2/README.md) · [单题练习、独立盲评与限制](docs/ll2/exercise.md) · [上轮 AI 实测](docs/ll2/ai-round.md) · [首轮工程基线](docs/ll2/verification.md) · Local development candidate. No deployment.

LectureLens is an experimental Study Agent that helps you study lecture videos through synchronized transcripts, timestamped Tutor answers, and practice grounded in the course.

The [personal learning workspace](docs/ll2/personal-learning.md) supports questions about selected frames, versioned attempts and a review plan. It uses paid model connections. Recent trials found incorrect image references and repeated exercises. Check the linked evidence before relying on an answer.

[Five new course trials](docs/ll2/practice-reliability.md) covered source replay, single exercises, hints and corrections across three local builds. Four exercises reached a second saved attempt. One exercise never arrived and one first hint failed. The latest build has one fresh course trial. Teaching quality and long-term learning gains remain unproven.

![LectureLens desktop workspace showing binary search video, transcript, and a Tutor source](frontend/public/images/lesson-source.png)

[Download the earlier walkthrough (MP4)](docs/media/lecturelens-round3-mock.mp4?raw=true) · Deterministic Mock with a fixed, synthetic binary search lesson and English step captions.

## Core capabilities

- **Start with the [course guide](docs/ll2/workbench.md).** Jump to a chapter, look up a term, draft a question or note, and try a recall card. Return to unfinished coaching and due reviews from the same workspace. Check AI hints against the problem. In a local trial, adaptive coaching introduced an impossible example and only partly corrected it.
- **Watch and read together.** Follow the translated transcript as the video plays, switch to bilingual text, or jump to a chapter or transcript segment. [Course navigation](docs/COURSE_POSITION.md)
- **Ask Tutor and replay the evidence.** Ask a course question, open a timestamped source to read the excerpt, then replay that point in the lecture. [Tutor](docs/P8_TUTOR.md)
- **Recall before replay.** Turn a verified source into your own question, hide your explanation, then check it and mark whether to revisit. These notes stay in this browser, scoped to the account and course.
- **Practice and revise.** Search the transcript in either language and choose **练这一段**. Review the original lines, deselect any unwanted neighbors, and edit the goal before starting. You can also practice from a Tutor answer’s citations. Keep watching or taking notes while it runs. Save an attempt, request a hint tied to your reasoning, then revise or compare the worked solution. Reopen earlier feedback and replay its source. [Optional coaching](docs/ll2/feedback.md) is experimental. In a small independent AI review, six of eight synthetic submissions received adequate guidance. One missed part of the reasoning and one run was interrupted. Multiple choice is a Mock demonstration. [Exercises](docs/P9_EVIDENCE_CHOICE.md) · [Review](docs/P10_CHOICE_REVIEW.md)
- **Prepare your own material.** Import a lecture video, use embedded subtitles when available or run speech recognition, and prepare translations and study materials. [Media ingestion](docs/ARCHITECTURE.md#媒体摄取与异步任务)

## Quick start

On Linux or WSL2, install Docker Engine 28+ with Compose 2.24.4+, Java 21, Node.js 24 with npm, Python 3.12 or 3.13, [uv](https://docs.astral.sh/uv/), and FFmpeg. The first launch builds the app and downloads dependencies, container images, and the public embedding model. [Deployment guide](docs/DEPLOYMENT.md)

```bash
git clone https://github.com/a27497/lecturelens.git
cd lecturelens
python3 scripts/demo/round3/launch.py up
```

Open the local course library URL printed by the launcher and select the binary search lesson. The Round 3 demo seeds its own course and visitor session. It needs no model API key.

```bash
python3 scripts/demo/round3/launch.py down
```

## Known limitations

- [Paired trials](docs/LIGHT_TUTOR_TRIAL.md#同时使用真实练习模型) require an isolated instance. One account can use single exercises and coaching within a separate call allowance for one course revision. Study has no shared monetary cap with Tutor.
- The walkthrough uses scripted Tutor responses, fixed exercise content, and deterministic grading. It demonstrates the browser workflow. [Round 3 fixtures](fixtures/demo/round3/) · [Browser checks](frontend/tests/browser/round3Lesson.spec.mjs)
- [P5 adaptive visual reasoning](docs/ll2/p5.md) uses Flash alone. In a blind AI review across four new courses, 9 of 16 turns met both criteria versus 7 for P4.4 and 10 with visual reasoning off. Only two of eight P5 conversations passed both turns. P5 scored lower on the earlier Scratch courses. Astra High was tested offline only.
- [P4.4 evidence reliability](docs/ll2/p44.md) preserves requested timestamps during automatic investigation. Four of eight new blind turns met both factual and teaching criteria, compared with one for P4.3. With the same prepared materials, Flash passed four and Astra High passed eight under different inference conditions. Only one P4.4 session passed both turns.
- [P4.3 follow-up on Scratch courses](docs/ll2/p43b.md) lets the Tutor inspect two screens before revising a third choice. On eight new blind turns, one answer met both factual and teaching criteria, versus two for P4.2 and four with prepared material. A local scan skipped a useful frame that the model had selected. Both browser turns were delivered, but the follow-up misread a screen.
- [P4.3 course-wide visual search](docs/ll2/p43.md) can locate distant demonstrations and use optional OCR to find screens. On eight SQL turns the Tutor delivered eight answers but only two met both factual and teaching criteria. One had complete evidence. All three browser follow-ups failed publication across three builds.
- [P4.2 visual investigations](docs/ll2/p42.md) can compare screen changes, revisit a cited frame and revise a third selection after looking at two frames. On eight blind turns without timestamps, 4 met both criteria versus 1 for P4.1 and 8 for Flash with prepared material. The new path took more calls than P4.1 and remains experimental.
- [P4.1 course investigations](docs/ll2/p41.md) let the student authorize up to three model calls for a question. The Tutor can inspect other passages, choose frames with permission, or check an arithmetic expression before teaching. Flash can choose native functions. Coverage, hint quality and latency still vary. [Architecture research](docs/ll2/p4-sources.md)
- [P3.4 multi-turn tutoring](docs/ll2/p34.md) adds opt-in reuse of selected frames, a local arithmetic check and follow-up reasoning. After a failed compact prompt trial, the final candidate passed all four turns of one of three new tasks. It met both criteria on 7/12 turns versus 5/12 for P3.3 at matched reasoning settings and 10/12 for direct Flash given the images. Waiting time and citation failures remain open.
- [P3.3 course tutoring](docs/ll2/p33.md) uses Flash reasoning selectively and compares local changes across two authorized frames. In a fresh blind trial, 13 of 18 turns met both the factual and teaching criteria, up from 8 for P3.2 and tied with direct Flash given the transcript. Complex turns cost more and take longer.
- [P3.2 screen questions](docs/ll2/p32.md) delivered all eight answers in a fresh blind comparison. Four met both the factual and teaching criteria, compared with five for P3.1 and three for Flash given the transcript and images. Review diagram claims against the original frames.
- [P3.1 Flash comparison](docs/ll2/harness.md) found faster complete model responses on 22 of 24 course questions after simplifying Tutor prompts. Citation gaps and hints that reveal the answer remain open issues.
- Real-model Tutor and Study Agent quality remains experimental. Evaluation results apply to their recorded courses, candidates, and configurations. [Tutor trial](docs/LIGHT_TUTOR_TRIAL.md) · [Study Agent evaluation](eval/phase-completion/FINAL_AU.md)
- Long-course generation has not been validated. Open-ended automatic grading remains planned. [Response-informed coaching](docs/ll2/teaching.md) is experimental. [Product scope and evaluation limits](docs/AGENT_PRODUCT_CONTRACT.md)

## Earlier Round 3 screenshots

**Desktop exercise result**

![A submitted binary search exercise with its result and a link to the course evidence on desktop](docs/media/round3-practice-desktop.webp)

**Mobile Tutor source**

<img src="docs/media/round3-source-mobile.webp" width="390" alt="Mobile lesson with the video pinned above an expanded Tutor source and its replay control">

## 中文说明

LectureLens 是一个实验性的课程学习助手。导入视频后，系统优先使用内嵌字幕，无字幕时可调用 ASR，再生成译文、章节和学习资料。学习工作区支持视频与字幕双向定位；课程工具提供问答、闪卡、资料和 SRT / VTT / Markdown / JSON 下载。同一浏览器再次进入课程时，可以恢复上次的视图与视频位置。

Round 3 本地演示使用自写合成课程《二分查找：每次划掉一半》。进入课程后，可在「助手」提问，点时间标记核对原文，用旁边的回看按钮定位视频。选择「用这段自测」写下自己的解释，之后先回想再展开答案。「练习」支持选择题、判分和错题制卡。返回课程库，可以直接核对未确认的作答、订正错题或复习到期闪卡。启动与停止命令见 [Quick start](#quick-start)。

播放笔记和本机自测保存在浏览器里，清除网站数据会丢失这些记录。共享设备上请勿记录敏感信息。详见[跟课与复习](docs/ll2/web-experience-plan.md)和[存储边界](docs/LEARNING_WORKSPACE.md#state-and-recovery)。

[个人学习环境](docs/ll2/personal-learning.md)使用个人模型连接。学生可以围绕一段原文提问、对照画面、[核对练习选段](docs/ll2/passage-recovery.md)、练习再订正，把某次作答加入服务端复习计划，之后选择一版作答或两份笔记接受辅导。[连续辅导](docs/ll2/teaching.md)会参考同一复习项里以往提示后的表现，学生卡住时可以要求换种讲法。不同课程的模拟迁移结果有升有降，暂未证实长期学习效果。该模式可能计费，尚未公开部署。真实模型试验中出现过画面读错、换序后图号不符、重复出题。查看[验证范围](docs/ll2/personal-learning.md#验证范围)。

### 一键启动

通用演示栈会启动 Java、Agent 和前端，并导入一门自写课程。依赖见上面的 [Quick start](#quick-start)。默认使用 Mock 提供器，无需 API key。

```bash
scripts/demo/up.sh --instance sample
```

终端会打印课程地址、演示账号、密码文件位置和对应的停止命令。运行 `scripts/demo/down.sh --instance sample` 停止该实例并保留数据卷。需要清理该实例的数据卷和本地密码时可加 `--purge`。

通用栈的 `--real` 使用基础 Agent 应用，不会自动开通 Tutor 试用。真实模型模式需要自己的 OpenAI-compatible API key。可通过 `LECTURELENS_LLM_BASE_URL` 和 `LECTURELENS_LLM_MODEL` 配置模型地址（HTTPS）与名称。用不同实例名启动，以隔离课程数据和模型配置。

```bash
export LECTURELENS_LLM_API_KEY=...
scripts/demo/up.sh --real --instance real
```

### 架构

```mermaid
flowchart LR
    U["Vue 3 学习工作区"] --> J["Java / Spring Boot<br/>认证 · 上传 · 媒体处理<br/>Evidence 权限与版本权威"]
    J --> MY[("MySQL<br/>课程与业务事实")]
    J --> MQ["RocketMQ · MinIO · Redis<br/>媒体任务 · 对象 · 进度"]
    J -->|"课程问答 RAG"| LLM["模型 Provider"]
    J -->|"签名请求"| A["Python / FastAPI / LangGraph"]
    A -->|"Light Tutor 生成"| LLM
    A -->|"单题出题与求解，或实验性多步任务"| LLM
    A -->|"CHECK / SEARCH / READ / WINDOW<br/>每次调用由 Java 校验"| J
    A --> PG[("PostgreSQL / pgvector<br/>Session · Run · checkpoint · 向量索引")]
```

- **Java 管课程事实与权限，Python 管执行。** Java 校验课程所有权及 Evidence 版本和删除状态。Python 管理 Agent 执行与派生索引。
- **课程问答、Tutor 与 Study Agent 各有独立路径。** 课程问答走检索增强生成。Light Tutor 默认单次生成，个人模式可选择[查证后回答](docs/ll2/p41.md)，按模型实际调用次数占用额度。普通跟课页支持搜索原文或对齐译文，点“练这一段”可确认原文范围并改写目标。整课索引未就绪时仍可[仅用选段出单题](docs/API.md#从字幕准备单题)，由两次独立调用分别出题和求解。实验性两题模式保留模型多步选工具的能力。
- **Study Run 的预算与恢复状态持久化。** 调用前记录预算，恢复后继续沿用；未通过复核的草稿不发布。取消、恢复与执行记录见[审批与恢复](docs/STUDY_APPROVAL_RECOVERY.md)。

参见[架构文档](docs/ARCHITECTURE.md)、[设计取舍](docs/DESIGN_TRADEOFFS.md)和[仓库导览](docs/PROJECT_MAP.md)。

### 能力状态与验证

- **已实现。** 视频摄取与资料导出、字幕定位、课程问答、Evidence 权限与版本校验，以及 Study Session / Run 持久化。课程问答需要有效的当前课程引用。引用通过系统校验后，读者仍应核对原文是否支持回答。 [课程问答评测](eval/l4-benchmark/README.md) · [跨用户隔离实验](eval/multi-user-phase-e/README.md)
- **实验性。** [随堂练习与分步订正](docs/ll2/exercise.md)、Study Agent 的解释与练习、Light Tutor、作答后的证据反馈。Round 3 多轮 Tutor、证据闪卡和错题回看使用 Mock 数据。 [Study Agent](docs/L2_STUDY_AGENT.md) · [学习交互](docs/L3_LEARNING_FLOW.md) · [证据闪卡](docs/P7_EVIDENCE_FLASHCARDS.md)
- **计划中。** 开放题自动评分、跨课程学习记忆、真人长期学习效果验证。[产品阶段](docs/PRODUCT_STAGES.md)

[L4 基准](eval/l4-benchmark/README.md)保留课程问答、Light Tutor 和 Study Agent 在固定数据及配置上的历史对照，包括产品失败和引用核查限制。[评测索引](eval/README.md)保留候选、冻结数据和失败试验。[CI 配置](.github/workflows/ci.yml)记录自动化检查与文档变更的触发规则。长时课程生成尚未验证。

如需给自己的课程配置模型，见[部署指南](docs/DEPLOYMENT.md)和[试学说明](docs/LIGHT_TUTOR_TRIAL.md)。Java 媒体链路可单独启动，见 [Quick Start](docs/QUICKSTART.md)。全部文档见[文档索引](docs/README.md)。

## License and credits

The code uses the [MIT License](LICENSE). The walkthrough and screenshots use the original synthetic [Round 3 course](fixtures/demo/round3/). Historical MIT OpenCourseWare captures retain their source license and attribution in the [product gallery](docs/PRODUCT_GALLERY.md).
