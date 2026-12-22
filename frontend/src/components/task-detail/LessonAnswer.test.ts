import { flushPromises, mount } from "@vue/test-utils";
import { expect, it, vi } from "vitest";
import LessonAnswer from "./LessonAnswer.vue";
import TutorProse from "./TutorProse.vue";
import { readTable } from "./lessonTable";

it("lets a learner trace one result at a time while keeping evidence and code independently accessible", async () => {
  const text = [
    "Trace", "| Step | Input | Effect |", "|:---|---|--:|", "| 1 | `a[1]` | `1 Lu` |",
    "| 2 | `a[2]` | `2 He` |", "| 3 | `a[3]` | IndexError | [e1]",
    "", "```text", "| Code | Output |", "| ----- | --- |", "| hello | world |", "```",
  ].join("\n");
  const citation = { evidence_id: "e1", text: "source", start_ms: 1, end_ms: 2, source_type: "SUBTITLE" };
  const w = mount(LessonAnswer, { props: { text, citations: [citation] }, slots: { source: '<button class="trusted">来源</button>' } });
  expect(w.findAll("th").map(c => c.text())).toEqual(["Step", "Input", "Effect"]);
  expect(w.findAll("tbody tr")).toHaveLength(3);
  expect(w.get("pre").text()).toContain("| hello | world |");
  await w.get(".controls button").trigger("click");
  const dialog = w.get("dialog");
  const step = dialog.get(".primary");
  expect(dialog.text()).not.toContain("IndexError");
  expect(dialog.text()).toContain("a[1]");
  expect(dialog.text()).not.toContain("a[2]");
  await dialog.get("textarea").setValue("My private prediction");
  await step.trigger("click");
  expect(dialog.text()).toContain("1 Lu");
  expect(dialog.text()).not.toContain("2 He");
  expect(dialog.get<HTMLTextAreaElement>("textarea").element.value).toContain("My private prediction");
  await step.trigger("click");
  expect(dialog.get<HTMLTextAreaElement>("textarea").element.value).toBe("");
  expect(dialog.text()).toContain("a[2]");
  expect(w.findAll(".trusted")).toHaveLength(1);
  await dialog.get("header button").trigger("click");
  expect(w.get("table").text()).toContain("IndexError");
  expect(dialog.find("textarea").exists()).toBe(false);
});

it("leaves tables with unbound columns or embedded replay links alone, and preserves literal bars", () => {
  const text = "|Left|Right|\r\n|---|---|\r\n|`a | b`|$|x|$|\r\n|a\\|b|<img>|";
  expect(readTable(text, 0, () => false)?.rows).toEqual([["`a | b`", "$|x|$"], ["a|b", "<img>"]]);
  expect(readTable("| x | y |\n|---|---|\n| a |", 0, () => false)).toBeUndefined();
  const w = mount(LessonAnswer, { props: { text, compact: true } });
  expect(w.find("table, img").exists()).toBe(false);
  const mixed = "| a | b |\n|--|--|\n| [x] | `a[1]` |";
  expect(readTable(mixed, 0, key => key === "x")).toBeUndefined();
});

it("avoids empty margins without changing blank lines in either the explanation or the output", () => {
  const text = "示例\n\n输出\n\n```text\nline\n\n```\n\n结束";
  const w = mount(LessonAnswer, { props: { text } });
  expect(w.findAllComponents(TutorProse).map(p => p.props("text"))).toEqual(["示例\n\n输出", "结束"]);
  expect(w.get("pre").element.textContent).toBe("line\n");
  expect(w.get(".toolbar").text()).toContain("复制文本");
});

it("protects fenced code and array indices from source parsing", async () => {
  const snippet = "if (a[e1] < 5) {\n\n  printf(\"<angle>\");\n}";
  const text = "```c\n" + snippet + "\n```\n说明 [e1] <img src=x>";
  const citation = { evidence_id: "e1", text: "line", start_ms: 1, end_ms: 2, source_type: "SUBTITLE" };
  const w = mount(LessonAnswer, { props: { text, citations: [citation] }, slots: { source: "<button class='trusted'>来源</button>" } });
  expect(w.findAll(".trusted")).toHaveLength(1);
  expect(w.get("pre").element.textContent).toBe(snippet);
  expect(w.find("img").exists()).toBe(false);
  expect(w.find("angle").exists()).toBe(false);
  const write = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
  await w.get(".toolbar button:last-child").trigger("click");
  expect(write).toHaveBeenCalledWith(snippet);
  write.mockRestore();
});

it("wraps overflowing code for reading only and restores indentation without changing copy", async () => {
  const snippet = "for k in rows:\n    print(k, rows[k])";
  const width = vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockReturnValue(580);
  const visible = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(245);
  const write = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
  const w = mount(LessonAnswer, { props: { text: "```python\n" + snippet + "\n```" } });
  try {
    await flushPromises();
    const toggle = w.get(".toolbar button");
    expect(toggle.text()).toBe("自动换行");
    await toggle.trigger("click");
    expect(w.get("pre").classes()).toContain("wrapped");
    expect(toggle.text()).toBe("保留原行");
    await w.get(".toolbar button:last-child").trigger("click");
    expect(write).toHaveBeenCalledWith(snippet);
    await toggle.trigger("click");
    expect(w.get("pre").classes()).not.toContain("wrapped");
    expect(w.get("pre").element.textContent).toBe(snippet);
  } finally {
    w.unmount();
    width.mockRestore();
    visible.mockRestore();
    write.mockRestore();
  }
});

it("renders native fractions and exponents but leaves links and unsupported markup inert", async () => {
  // happy-dom omits compatMode. Match the standards mode declared by index.html.
  Object.defineProperty(document, "compatMode", { value: "CSS1Compat", configurable: true });
  try { await import("katex"); }
  finally { Reflect.deleteProperty(document, "compatMode"); }
  const w = mount(LessonAnswer, { props: { text: String.raw`\[\frac{a}{b^2}\] \(\includegraphics{https://invalid.example/x}\) \(\illegal{<img src=x>}\)` } });
  await flushPromises();
  await vi.waitFor(() => expect(w.find("mfrac").exists()).toBe(true));
  expect(w.find("msup").exists()).toBe(true);
  expect(w.find("img, a, script").exists()).toBe(false);
  expect(w.text()).toContain("illegal");
  w.unmount();
});

it("groups touching speech only at a single claim, preserving every original address", () => {
  const citations = [0, 1, 2, 4, 5].map((start, i) => ({
    evidence_id: "e" + (i + 1), source_type: i === 4 ? "FRAME" : "SUBTITLE",
    text: "line " + i, start_ms: start * 1000, end_ms: (start + 1) * 1000,
  }));
  const w = mount(LessonAnswer, {
    props: { citations, text: "第一处 [e1][e2]。再看 [e3][e4][e5]" },
    slots: { source: '<span class="group">{{ params.series.map(c => c.evidence_id).join(",") }}</span>' },
  });
  expect(w.findAll(".group").map(g => g.text())).toEqual(["e1,e2", "e3", "e4", "e5"]);
});
