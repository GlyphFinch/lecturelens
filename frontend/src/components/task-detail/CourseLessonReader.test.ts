import { flushPromises, mount } from "@vue/test-utils";
import { defineComponent, ref } from "vue";
import { expect, it, vi } from "vitest";
import { listTopics } from "../../api/learningPlan";
import { providePlan } from "./learningPlan";
import CourseLessonReader from "./CourseLessonReader.vue";

vi.mock("../../api/learningPlan", async original => ({
  ...await original<typeof import("../../api/learningPlan")>(), listTopics: vi.fn(),
}));

it("offers recall at the exact unique subtitle, independent of filtering or nearby frames", async () => {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  const opened = vi.fn();
  const mark = { topic_id: "a", source_type: "SUBTITLE", start_ms: 0, end_ms: 1000,
    evidence_id: "one", due_now: true } as const;
  vi.mocked(listTopics).mockResolvedValue({
    revision: 3, total: 4, ready: 4, topics: [], more: true, now: new Date().toISOString(), needs_help: 0,
    review_marks: [mark, { ...mark, start_ms: 1000, end_ms: 2000 }, { ...mark, start_ms: 2000, end_ms: 2999 },
      { ...mark, start_ms: 3000, end_ms: 4000, source_type: "FRAME" }],
  });
  const wrapper = mount(defineComponent({
    components: { CourseLessonReader },
    setup() {
      const plan = providePlan(ref("lesson"), ref(7), opened);
      const subtitles = [0, 1, 1, 2, 3].map((n, segmentIndex) => ({
        segmentIndex, sourceText: "line " + segmentIndex, startMillis: n * 1000, endMillis: (n + 1) * 1000,
      }));
      return { plan, result: { taskId: "lesson", subtitles }, user: ref(7) };
    },
    template: '<CourseLessonReader task-id="lesson" :user-id="user" :result="result" :position="0" visible demo :loading="false" :mobile="false" error="" />',
  }), { global: { stubs: { CourseChaptersPanel: true } } });
  try {
    await flushPromises();
    expect(wrapper.findAll(".recall-mark")).toHaveLength(1);
    expect(opened).not.toHaveBeenCalled();
    await wrapper.get(".recall-mark").trigger("click");
    expect(opened).toHaveBeenCalledOnce();
    expect(wrapper.vm.plan.selection.value).toBe("a");
    await wrapper.get(".search input").setValue("line 1");
    expect(wrapper.find(".recall-mark").exists()).toBe(false);
    await wrapper.get(".search input").setValue("");
    wrapper.vm.user = 11;
    await flushPromises();
    expect(wrapper.find(".recall-mark").exists()).toBe(false);
  } finally {
    wrapper.unmount();
    vi.unstubAllGlobals();
  }
});
