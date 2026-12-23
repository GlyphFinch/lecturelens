# P4 · 八个项目怎样让模型把一件事做完

2026-12-23 UTC。逐个检出公开仓库、锁定提交、沿调用链阅读实现。以下为静态源码观察，未运行上游系统，也未用它们的自报指标做性能排序。课程实验与上游代码隔离，没有执行仓库里的脚本或加载外部技能。

## 从教学目标反推所需能力

学生问“这里为什么还没变”时，原文、动画和学生的预测可能同时描述三个不同状态。需要能定位到不同时间、看见动作前后、把假设代入、发现彼此不符，再决定解释还是留给学生一步。学生只想知道一个词义时，这些动作往往都可以省略。两种请求的授权、等待和费用也不同。

### 课程与教学

- DeepTutor 的 [AgentLoop.run](https://github.com/HKUDS/DeepTutor/blob/37d9d984683e014a17c01751baf391dbe2933eec/deeptutor/agents/loop/agent_loop.py#L235-L302) 先拼能力摘要、知识库种子和工具清单，把用户看到的输出与模型回合历史分开。[Python 调度器](https://github.com/HKUDS/DeepTutor/blob/37d9d984683e014a17c01751baf391dbe2933eec/deeptutor/agents/loop/python_scheduler.py#L15-L119) 把探索与收尾分开计数，分辨空回复、截断、暂停、工具后终止和结束条件重定向。[上下文预算](https://github.com/HKUDS/DeepTutor/blob/37d9d984683e014a17c01751baf391dbe2933eec/deeptutor/agents/loop/context_budget.py#L145-L243) 还考虑工具描述的开销。P4 保留最后一笔用于教学，对已发请求不做截断续写或自动修补。记录动作、出处绑定和回执，用户只看到可解释的查证信息。
- CoursePilot 的核心在 Rust。[工具箱](https://github.com/wansui976/CoursePilot/blob/78c39fcf2bfce8d333e8b7845d616e6481b290a9/course-ai/src-tauri/src/llm/agent.rs#L298-L430) 先预检权限和调用预算，再运行可并发的读操作，预算用尽可以移除工具进入总结。[课程实现](https://github.com/wansui976/CoursePilot/blob/78c39fcf2bfce8d333e8b7845d616e6481b290a9/course-ai/src-tauri/src/pipeline/assistant/mod.rs#L1508-L1754) 把检索、语义扩展和围绕时间补读分开，写笔记涉及独立的动作边界。[记忆选择](https://github.com/wansui976/CoursePilot/blob/78c39fcf2bfce8d333e8b7845d616e6481b290a9/course-ai/src-tauri/src/commands/assistant_memory.rs#L371-L425) 过滤过期项，区分个人与课程。P4 的工具全部只读，按会话回读成功交付的对话。未经学生确认的推测不自动写入长期学习状态。
- OpenMAIC 的 [Director](https://github.com/THU-MAIC/OpenMAIC/blob/e39789af8d175dd7bbc64e8cc402944e8818a434/lib/chat/pi/director-loop.ts#L167-L357) 缓存读场景取得的证据，委派时取走。提示用户接手和结束课堂是显式动作，成功委派也消耗预算。[场景状态](https://github.com/THU-MAIC/OpenMAIC/blob/e39789af8d175dd7bbc64e8cc402944e8818a434/lib/chat/pi/director-tail-state.ts#L14-L60) 区分代码、文本和表格，把元素内容标为非指令。P4 沿用一次只问一个问题的交接点，引导模式不开放计算结果。在短问答中找不到让多个角色反复发言的收益依据。

### 观察、验证与恢复

- Qwen-Agent 的 [FnCallAgent](https://github.com/QwenLM/Qwen-Agent/blob/31a4d36d123688581a9e9744427272b33ce940e0/qwen_agent/agents/fncall_agent.py#L71-L129) 将模型请求和函数结果按调用标识接回会话，只有工具需要文件时才收集附件。[视觉工具](https://github.com/QwenLM/Qwen-Agent/blob/31a4d36d123688581a9e9744427272b33ce940e0/qwen_agent/tools/image_zoom_in_qwen3vl.py#L128-L173) 用图片索引和相对框取局部。录课多了时间维度。P4 由模型挑选当前字幕地址，程序解析时间、重新向课程权威取帧，模型没有文件路径权限。
- OpenAI Agents Python 的 [SingleStepResult](https://github.com/openai/openai-agents-python/blob/d351ab7810d889a164f8165c4ed264301426651b/src/agents/run_internal/run_steps.py#L301-L364) 表达继续、移交、中断和最终结果。[主循环](https://github.com/openai/openai-agents-python/blob/d351ab7810d889a164f8165c4ed264301426651b/src/agents/run_internal/run_loop.py#L1640-L1844) 将是否可交付、会话写入和再次运行分开。LectureLens 的断点需要区分未发、可能已扣款和已收回执。完成一次调用也不代表整轮已发布。
- smolagents 的 [执行步骤](https://github.com/huggingface/smolagents/blob/91a27040ea0402dc15b59d8e48cfbf5bd23b3fbc/src/smolagents/agents.py#L542-L625) 只在配置的间隔插入规划，动作记录图像、错误与耗时。最终答案检查可阻止直接退出。P4 对引用、计算输入、画面身份做程序验证。仅验证地址存在无法发现误读，故保留出处支持的独立评分。
- LangChain Deep Agents 的 [中间件装配](https://github.com/langchain-ai/deepagents/blob/e3f3b853630502740cedd5bb9b440d092faee17c/libs/deepagents/deepagents/graph.py#L1026-L1111) 把文件系统、子任务、技能、记忆及人工中断分开。[压缩工具](https://github.com/langchain-ai/deepagents/blob/e3f3b853630502740cedd5bb9b440d092faee17c/libs/deepagents/deepagents/middleware/summarization.py#L2583-L2669) 判断阈值并将移出的历史存入后端。六轮跟课的主要负担是原课和图像，按需补读比维护另一份可过期摘要更直接。
- Google ADK 的 [LoopAgent](https://github.com/google/adk-python/blob/08a2a4af92fabb497ce709442b9ef5d023abe809/src/google/adk/agents/loop_agent.py#L93-L167) 记录迭代号和当前子任务，暂停时保留位置，整轮结束才重置子任务。P4 每次决策都从落盘状态进入，外部发送另有不可重复的扣费记录。

## 对本项目的取舍

[Study LangGraph](../../agent-service/src/lecturelens_agent/study/runtime.py) 已有 decide、tool、approval 和同步检查点，也按单题、反馈等场景选择不同图。审核候选、暂停审批、学习产物等有明确持久语义。保留这套执行器及独立求解边界。[个人 Tutor](../../agent-service/src/lecturelens_real_eval/tutor/course.py) 有独立的会话锁、课程版本、付费凭据和接收后发布流程。再套一份图检查点要解决两边谁能授权下一次扣费的问题。此处沿用 PostgreSQL 主记录，把一次调用抽成可恢复步骤。媒体准备、普通检索和 Study 单题都不经这个新循环。

[P3.4 对照](p34.md) 中压缩教学指令未能迁移到新对话。盲题直接提供了图片，无法回答“学生找不到画面时，谁去找”。P4 单独考察工具选择，同时给直调一组强对照，连助手找到的画面也提供。区分省下手工查找、读对图片、推演正确、学会下一步四件事。
