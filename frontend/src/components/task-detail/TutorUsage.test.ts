import { mount } from "@vue/test-utils";
import { expect, it } from "vitest";
import TutorUsage from "./TutorUsage.vue";

const today = { utc_date: "2026-12-21", reserved: 4, dispatched: 3, reported: 2, tokens: 7210, peak_nano_usd: 1012345 };
const account = { configured: true, remaining: 5, unsettled: true, today };
const global = { stubs: { teleport: true } };

it("distinguishes reserved, dispatched, reported and unknown without sending anything", async () => {
  const w = mount(TutorUsage, { props: { account, unavailable: true }, global });
  const dialog = w.get("dialog").element;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; };
  const link = w.get("button");
  expect(link.text()).toBe("查看用量");
  await link.trigger("click");
  expect(dialog.open).toBe(true);
  expect(w.get("dl").text()).toContain("已占用次数4 次已发起请求3 次已收到用量2 次");
  expect(w.text()).toContain("7,210 tokens");
  expect(w.text()).toContain("$0.0010");
  expect(w.text()).toContain("有 1 次请求的用量和费用未知");
  await w.get("dialog button").trigger("click");
  expect(dialog.open).toBe(false);
  w.unmount();
});

it("does not report zero cost for unknown sends or round small charges to zero", async () => {
  const w = mount(TutorUsage, { props: { account: { ...account, today: { ...today, reported: 0, peak_nano_usd: 0 } } }, global });
  expect(w.text()).not.toContain("$");
  await w.setProps({ account: { ...account, today: { ...today, peak_nano_usd: 12 } } });
  expect(w.text()).toContain("低于 $0.0001");
  await w.setProps({ account: { configured: true, remaining: 1, unsettled: false } });
  expect(w.find("button").exists()).toBe(false);
  expect(w.text()).toBe("今日还可问 1 次");
  w.unmount();
});

it("labels a shared quota in model calls once investigations are available", () => {
  const w = mount(TutorUsage, { props: { account: { ...account, investigation_calls: 3, unsettled: false } }, global });
  expect(w.get("button").text()).toBe("今日还可调用 5 次");
  expect(w.get("dialog").text()).toContain("最多调用 3 次");
  w.unmount();
});
