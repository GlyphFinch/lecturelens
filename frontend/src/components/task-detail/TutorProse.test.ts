import { mount } from "@vue/test-utils";
import { expect, it } from "vitest";
import TutorProse from "./TutorProse.vue";

it("formats supported notation and keeps code, unknown formulas and HTML inert", () => {
  const text = "**每层** \\(n\\log n\\) `a ** b` \\(x^{2}\\) <img src=x>";
  const w = mount(TutorProse, { props: { text } });
  expect(w.get("strong").text()).toBe("每层");
  expect(w.get("code").text()).toBe("a ** b");
  expect(w.text()).toContain("n log n");
  expect(w.text()).toContain("\\(x^{2}\\)");
  expect(w.find("img").exists()).toBe(false);
});
