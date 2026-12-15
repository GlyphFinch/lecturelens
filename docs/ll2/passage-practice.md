# 从字幕练习

2026-12-15，功能提交 `4a3fdf1`，最终代码 `9823f6d885792db09f8cfb82f54a1bd828409efe`，未部署。

在普通跟课页搜索字幕原文或已对齐的译文。搜索在浏览器中完成，播放不会把匹配结果滚走。点时间可回看，点“练这一段”可查看对应原文。保留所选句，可取消勾选前后句。确认目标后点“出一道题”。如果已经写了其他目标，先选择保留草稿或换用新选段。手动限定的默认范围仍然有效。

## 为什么单题可以先做

[单题工作流](../../agent-service/src/lecturelens_agent/study/single.py)已能按指定编号回读原文。旧网关会在读取前统一要求整课索引就绪。使用 2,001 条合成记录并将索引设为失败，旧代码连第 2,001 条的限定读取也拒绝了。新路径沿用单题出题、独立求解和按已保存作答版本反馈的流程，无额外模型调用。

[网关](../../backend/src/main/java/com/example/courselingo/study/StudyController.java)只对严格选段的单题及其后续操作开放此路径。首次预览按当前快照核对原文。重复校验和回读按已选编号查询。搜索、允许扩展到整课的任务和双题练习仍需索引。整课索引容量、课程导入和模型质量没有改变。参见[请求字段](../API.md#从字幕准备单题)及[部署说明](../DEPLOYMENT.md#study-agent-候选部署与回滚)。

## 验证边界

- [Java 回归](../../backend/src/test/java/com/example/courselingo/qa/StudyAuthorityTest.java)覆盖原文时间冲突、取证越界、续作授权和索引失败。[MySQL 测试](../../backend/src/test/java/com/example/courselingo/qa/LearningScopeMySqlIT.java)使用独立测试库及真实迁移，检查版本变化、跨课、跨用户和软删除。
- [浏览器回归](../../frontend/tests/browser/phase4Repair.spec.mjs)使用 HTTP 测试数据，在 1440、768、390 像素宽度从 1,001 条双语字幕中找到倒数第二句，拒绝同时间但正文已变的返回，再勾选两句并核对实际提交的编号。未对千行课程进行模型评测。
- 隔离联调使用内嵌字幕的短二分查找演示课、Java 网关和媒体处理、Python Study 的 Mock 提供方、MySQL 及独立 PostgreSQL。关闭 Java 检索，测试工厂以不可检索的占位对象替代嵌入服务。接口验证重复启动返回同一 Run。390 像素 Chromium 页面另选两段，仅提交一次出题，保存两版作答并分别请求提示。两次提交的作答 ID 不同，核对了每次的学生原句，查看解法后刷新，恢复第 2 版和选段，再切回第 1 版反馈。首次浏览器脚本误把导入后的首句当作可取消的邻句，改按实际分段选择后通过。
- 本机 `ll7-backend-final` 完整 Java 测试通过 2,130 项，无跳过。首次完整运行有 3 项 ASR 源码边界检查命中原有注释，在 `9823f6d` 澄清该注释后重跑。另一次 `ll7-mysql` 含独立 MySQL 范围检查，和完整套件有重叠。前端 `ll7-web` 构建、393 项单测与 39 项浏览器检查通过。Python `ll7-py` 的单题、反馈和试学回归通过 32 项，无跳过。联调记录为 `ll7-live2`。
- Python Study 身份 `study-content-ca1fc926076fdd46`，67 个模块通过核对。Tutor 摘要 `a59515a9143f693de78957edebce39e625f51478bfbb3afb347347dd6f17bf90`。本轮没有外部模型调用，不新增教学质量结论。此前的[反馈评测及限制](feedback.md)仍适用。
