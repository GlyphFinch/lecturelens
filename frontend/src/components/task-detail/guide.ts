import type { CourseChapterResponse } from "../../types/chapter";
import type { ResultLearningPackage, ResultSubtitleSegment } from "../../types/result";
import { formatMillisToClock } from "../../utils/time";
import { MAX_TUTOR_QUESTION } from "./tutorDrafts";

export const lessonClock = (ms: number) => formatMillisToClock(ms).replace(/^00:/, "");

export function courseCards(pack?: ResultLearningPackage | null) {
  if (!pack || pack.excerptOnly) return [];
  return [
    ...(pack.qa ?? []).map(({ question, answer }) => ({ question, answer })),
    ...(pack.glossary ?? []).map(({ term, translation, definition }) => ({
      question: `怎样向同学解释「${term}」？`, answer: [translation, definition].filter(Boolean).join(" · "),
    })),
  ].filter(card => card.question.trim() && card.answer.trim());
}

// A chapter's timestamp is a navigation cue. Practice still resolves the
// exact subtitle against the authority before the learner chooses evidence.
export function chapterLine(chapter: CourseChapterResponse, rows: ResultSubtitleSegment[]) {
  const candidates = rows.filter(r => r.startMillis >= chapter.startTimeMillis &&
    r.startMillis < chapter.endTimeMillis && r.endMillis > r.startMillis && r.sourceText.trim());
  return candidates.find(r => chapter.evidence?.some(e => e.startTimeMillis === r.startMillis &&
    e.endTimeMillis === r.endMillis && e.text.trim() === r.sourceText.trim())) ?? candidates[0];
}

export function prompts(pack: ResultLearningPackage | null | undefined, chapters: CourseChapterResponse[],
  time: number, previous?: { question: string; answer: string; insufficient: boolean }) {
  const chapter = chapters.find(c => c.startTimeMillis <= time && time < c.endTimeMillis);
  const glossary = pack?.excerptOnly ? [] : pack?.glossary ?? [];
  const context = previous ? [previous.question, previous.answer].join(" ") : chapter?.summary ?? "";
  const term = glossary.find(t => [t.term, t.translation].some(s => s?.trim() && context.toLowerCase().includes(s.toLowerCase())));
  const topic = term?.term || chapter?.title;
  const questions = previous?.insufficient
    ? ["这节课能确定哪些相关事实？还缺什么信息？", "请定位最接近这个问题的讲解，区分原话和推测。"]
    : previous && topic
      ? [`关于「${topic}」，最容易混淆的两个概念是什么？请结合原课区分。`, `请换个输入演示「${topic}」，停在关键一步让我判断。`]
      : previous
        ? ["能用课程里的另一个例子解释刚才的问题吗？", "刚才讲到的方法在什么情况下不适用？"]
        : [chapter && `「${chapter.title}」这一节解决了什么问题？请结合例子讲解。`,
          !pack?.excerptOnly && pack?.qa?.[0]?.question,
          term && `请用本课的例子解释「${term.term}」。`];
  return questions.filter((q): q is string => !!q && q !== previous?.question && q.length <= MAX_TUTOR_QUESTION);
}

export function guideText(name: string, pack: ResultLearningPackage | null | undefined, chapters: CourseChapterResponse[]) {
  return [name, "AI 整理 · 请对照原课核实",
    pack && [pack.excerptOnly ? "课程摘录" : "摘要", pack.summary,
      ...(pack.keyPoints ?? []).map(p => "• " + p.text)].join("\n"),
    ...chapters.map(c => [lessonClock(c.startTimeMillis) + "  " + c.title, c.summary, c.keywords?.join(" / ")].join("\n")),
    ...courseCards(pack).map(c => [c.question, c.answer].join("\n")),
  ].filter(Boolean).join("\n\n");
}
