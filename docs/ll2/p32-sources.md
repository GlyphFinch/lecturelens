# 从课程检索到学生试答，六个项目的源码对照

2026-12-22 阅读下列固定提交。链接指向实现。未运行这些项目，也没有给产品排性能名次。[LectureLens P3.2 实测](p32.md)单独记录采纳后的表现。

## CoursePilot

**追问时先找什么。** 单课的 [retrieve 与 retrieval_text_with_history](https://github.com/wansui976/CoursePilot/blob/73512c64deea3db4da78f38cf302ff934d769d67/course-ai/src-tauri/src/pipeline/rag.rs#L373-L425) 在讲稿和课件都落空时才拼入最近的用户发言。前一轮助手的错误断言不充当检索词。扩展词再按文档频率筛掉过于常见的词。课程范围的 [混合检索](https://github.com/wansui976/CoursePilot/blob/73512c64deea3db4da78f38cf302ff934d769d67/course-ai/src-tauri/src/pipeline/rag.rs#L1027) 还涉及结果融合与重排。这两个入口的代价不同。遇到“他为什么改了这里”可以利用上文定位，遇到学生主动换例时，盲目扩展会挤走新例的前提。

LectureLens 在 [choose](../../agent-service/src/lecturelens_real_eval/tutor/course_context.py) 里保留历史召回，但给当前问题、指定时间和各子问首个命中优先读相邻原文的机会。长课有两种常见错误。一种是检索到规则却丢了例外，另一种是沿用上个例子的值。只按首条命中扩窗解决不了第二种，所以仍给跨段证据留预算。新预算分配有合成测试，盲测中的短课无法证明它提高了长课召回。

**信息放在哪里。** [单课请求](https://github.com/wansui976/CoursePilot/blob/73512c64deea3db4da78f38cf302ff934d769d67/course-ai/src-tauri/src/pipeline/rag.rs#L678-L760) 让可复用的讲稿前缀和靠近问题的局部材料各有位置。[工具搜索](https://github.com/wansui976/CoursePilot/blob/73512c64deea3db4da78f38cf302ff934d769d67/course-ai/src-tauri/src/pipeline/assistant/mod.rs#L1508) 为无结果保留扩展机会。[代理循环](https://github.com/wansui976/CoursePilot/blob/73512c64deea3db4da78f38cf302ff934d769d67/course-ai/src-tauri/src/llm/agent.rs#L518) 对轮数、取消和收尾有专门处理。这些路径给了一个可验的取舍。稳定前缀可能降低多轮成本，但若旧段号复用，新轮可能把旧答案绑到错误片段。LectureLens 仍逐轮重建短地址。最终画面组的缓存命中比例仅约 3%，后续可试验把不带地址的原文和本轮引用索引拆开，并专门测试错绑。

**谁能看答案。** [费曼教学的下一步](https://github.com/wansui976/CoursePilot/blob/73512c64deea3db4da78f38cf302ff934d769d67/course-ai/src-tauri/src/pipeline/feynman_teach.rs#L177-L210) 由对话状态决定何时复述。[开场](https://github.com/wansui976/CoursePilot/blob/73512c64deea3db4da78f38cf302ff934d769d67/course-ai/src-tauri/src/pipeline/feynman_teach.rs#L232) 和[同学角色](https://github.com/wansui976/CoursePilot/blob/73512c64deea3db4da78f38cf302ff934d769d67/course-ai/src-tauri/src/pipeline/feynman_teach.rs#L267) 接收到的信息不同，听者可以暴露学生没讲清的地方，避免从讲稿代填。另有[需确认的记忆提议](https://github.com/wansui976/CoursePilot/blob/73512c64deea3db4da78f38cf302ff934d769d67/course-ai/src-tauri/src/pipeline/assistant/mod.rs#L2094)。LectureLens 采纳了信息隔离。进入变式后，只保留当前变式及其后的作答，评分键不进入辅导。普通课上提示依然要看到原文，模型仍有泄题风险。通过问号校验只证明形状符合要求。

## DeepTutor

**连续性要有边界。** [PromptBlock](https://github.com/HKUDS/DeepTutor/blob/37d9d984683e014a17c01751baf391dbe2933eec/deeptutor/agents/loop/prompt_blocks.py#L24) 区分相对稳定的教学职责与运行时快照。[预算计算](https://github.com/HKUDS/DeepTutor/blob/37d9d984683e014a17c01751baf391dbe2933eec/deeptutor/agents/loop/context_budget.py#L177) 把工具定义、消息和动态块拆账，避免重复计算已嵌入消息的内容。[学习日志](https://github.com/HKUDS/DeepTutor/blob/37d9d984683e014a17c01751baf391dbe2933eec/deeptutor/services/learning_journal/store.py#L134-L159) 默认只带目标和上次会话，完整记录通过工具读取。[记忆召回](https://github.com/HKUDS/DeepTutor/blob/37d9d984683e014a17c01751baf391dbe2933eec/deeptutor/services/memory/recall.py#L120) 保留来源和时间信息。历史记录有先后，最近一次辅导的判断也可能被学生推翻。

这促使我们把策略、实际材料和当前问题拆开。原图缺失或只有旧裁剪时，历史图号不能充当新图事实。学生指出提示有误，辅导要能撤回旧建议。没有证据表明从一次错答能推出稳定的能力水平，所以这次没有增加跨课画像。多轮附加信息仍计入现有请求预留。

**检索和可见内容。** [SmartRetriever](https://github.com/HKUDS/DeepTutor/blob/37d9d984683e014a17c01751baf391dbe2933eec/deeptutor/services/rag/smart_retriever.py#L22-L55) 能接收现成查询或生成变体，并发搜索后略过失败分支，再聚合可用段落。它是可选实现，不能据此断言每个 DeepTutor 请求都走这条路。[原始图表检索](https://github.com/HKUDS/DeepTutor/blob/37d9d984683e014a17c01751baf391dbe2933eec/deeptutor/services/rag/source_visuals.py#L209) 另按页码、图号与可用源文件定位。页码命中与模型能读清一根箭头是两件事。

LectureLens 同样分开定位、授权读取和事实核对。字幕或 OCR 可以定位时间，画面状态只能看实际获准的帧。未能复核版本、范围或帧身份时停止。手选帧已经可见却读错的实验里，增加搜索分支并不能直接解决问题，故本轮没有增加付费查询改写、重排模型或规划循环。

## 另外四个实现

| 项目和入口 | 源码中的具体做法 | 对本项目的判断 |
|---|---|---|
| [ai-video-understanding 的上下文](https://github.com/LeoLiu363/ai-video-understanding/blob/43ff96e9e84b2d136202b17a527f54d39451023d/src/vedioai/context.py#L21) 与 [ask](https://github.com/LeoLiu363/ai-video-understanding/blob/43ff96e9e84b2d136202b17a527f54d39451023d/src/vedioai/ask.py#L162) | 水位分配让短片段先满足，余量给长片段。可复用全文或提纲，按题再搜索或看图。 | 沿用短课全文和长课选段，避免所有命中平均分得很短的片段。视觉请求仍需用户选图或启动找图。 |
| [Stepwise](https://github.com/Padraigobrien08/Stepwise/blob/8cb8d064aae43e12bfdf1a13aa67ccdce643b684/stepwise/retrieval/retriever.py#L68) | 可用近期对话生成假想步骤，先缩小教程范围，再检索步骤，结合交叉编码器和相对、绝对阈值筛选。 | 软件教程中有稳定的操作步骤。学生的错误猜想也能生成一段很像正确操作的假想文字，课堂里要先分清猜想和条件。暂不把假想答案送入证据。 |
| [socratiq 导师](https://github.com/CounterflowLabs/socratiq/blob/9e8d306ed93f7e891609a9a6947afee7f4600553/backend/app/agent/mentor.py#L59)、[提示](https://github.com/CounterflowLabs/socratiq/blob/9e8d306ed93f7e891609a9a6947afee7f4600553/backend/app/agent/prompts/mentor.py) 与 [记忆](https://github.com/CounterflowLabs/socratiq/blob/9e8d306ed93f7e891609a9a6947afee7f4600553/backend/app/memory/manager.py#L50) | 工具调用和结果有界往返。最近消息、情景记录、学习进度与曾有效的策略分开取。 | 借鉴“上次给过什么帮助”。只使用本次可见的提示与学习者实际回复。一次答对不足以证明策略有效。 |
| [OpenMAIC 白板状态](https://github.com/THU-MAIC/OpenMAIC/blob/11b667b5fdb28d9f7db94ae15a8343c0089dba55/lib/chat/pi/director-tail-state.ts#L41) 与 [角色交接](https://github.com/THU-MAIC/OpenMAIC/blob/11b667b5fdb28d9f7db94ae15a8343c0089dba55/lib/chat/pi/prompts.ts#L244) | 把当前元素、表格、图形和连线端点组织成可传递的状态，处理白板修订与交接。 | 课件对象有结构，视频帧只有像素。可借鉴显式图序与当前绑定，不能把测出的色块宽度、相邻字幕当成箭头方向。 |

## 产品路径

[YouLearn](https://www.youlearn.ai/) 把围绕同一材料的对话、笔记与测验放得很近。[RemNote 的视频学习](https://help.remnote.com/en/articles/10180405-learning-from-youtube-videos-in-the-remnote-reader)、[Remy 辅导](https://help.remnote.com/en/articles/15724936-tutoring-sessions-with-remy) 和[费曼模式](https://help.remnote.com/en/articles/18732700-feynman-mode) 提供了先教、先测、学生先讲再追问等不同入口。这里仅参考公开产品说明。

这次选择的交互是让学习者在听完解释后主动换例检验，保留编辑、试答、看完整思路和回原课的选择。换例草稿只在普通文字回答后出现，并为下一次作答保留空间。是否真的能迁移，仍要用未知情境下的学生作答验证。
