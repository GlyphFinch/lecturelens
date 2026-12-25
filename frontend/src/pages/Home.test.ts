import { mount } from "@vue/test-utils";
import { expect, it } from "vitest";
import Home from "./Home.vue";

const create = () => mount(Home, {
  global: {
    stubs: {
      RouterLink: { props: ["to"], template: '<a :href="to"><slot /></a>' },
    },
  },
});

it("offers a working entry in a standard build and separates engineering evidence", () => {
  const wrapper = create();
  expect(wrapper.get(".hero a").attributes("href")).toBe("/register");
  expect(wrapper.find('a[href="/demo"]').exists()).toBe(false);
  expect(wrapper.find('a[href="/login"]').exists()).toBe(true);
  expect(wrapper.find('#engineering a[href*="l4-benchmark"]').exists()).toBe(true);
  expect(wrapper.find('#engineering a[href*="HUMAN_ACCEPTANCE_REPORT.md"]').exists()).toBe(true);
});
