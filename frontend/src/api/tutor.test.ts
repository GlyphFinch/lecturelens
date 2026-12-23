import { expect, it, vi } from "vitest";
import { continueTutorSession, questionHistory, submitTutorTurn } from "./tutor";
import { http } from "./http";
vi.mock("./http", () => ({ http: { post: vi.fn() } }));
vi.mock("./authToken", () => ({ authHeader: () => ({}) }));

it("sends a restricted turn to a distinct gateway path even at time and revision zero", async () => {
  vi.mocked(http.post).mockResolvedValue({ data: { data: {} } });
  const body = { client_turn_id: "k", text: "Why?", socratic: false };
  await submitTutorTurn("t", "s", body);
  await submitTutorTurn("t", "s", { ...body, anchor_ms: 0 });
  await submitTutorTurn("t", "s", { ...body, anchor_ms: 0, passage_revision: 0 });
  expect(vi.mocked(http.post).mock.calls.map(([url]) => url.split("/").pop())).toEqual(["turns", "focused-turns", "passage-turns"]);
});

it.each([undefined, "reflection", "comparison", "related", "adaptive"] as const)("isolates %s coaching without sending any saved work", async focus => {
  vi.mocked(http.post).mockResolvedValue({ data: { data: {} } });
  const selection = { topic_id: "t", expected_version: 4, revision: 0 };
  const body = { client_turn_id: "k", text: "Where next?" };
  await submitTutorTurn("a/b", "s/2", {
    ...body, socratic: false, guidance: { ...selection, answer_version: 2, frame_count: 1, focus },
  });
  expect(http.post).toHaveBeenLastCalledWith("/api/tasks/a%2Fb/tutor/sessions/s%2F2/" +
    (focus ? focus + "-turns" : "guided-turns"), { ...body, ...selection }, { headers: {} });
});

it("keeps terms out of the history URL and passes the exact course revision, cursor and abort signal", async () => {
  const signal = new AbortController().signal;
  vi.mocked(http.post).mockResolvedValue({ data: { data: { questions: [], revision: 0, next_before: null } } });
  const result = await questionHistory("a/b", 0, "original follow-up", "prior", signal);
  expect(http.post).toHaveBeenLastCalledWith("/api/tasks/a%2Fb/tutor/history",
    { revision: 0, query: "original follow-up", before: "prior" }, { headers: {}, signal });
  expect(result.next_before).toBeNull();
});

it("binds a continuation on a dedicated path and rejects silent whole-session fallbacks", async () => {
  const grant = { session: { revision: 0 }, continuation: { turn_id: "chosen" } };
  vi.mocked(http.post).mockResolvedValue({ data: { data: grant } });
  expect(await continueTutorSession("a/b", 0, "chosen", "branch")).toBe(grant);
  expect(http.post).toHaveBeenLastCalledWith("/api/tasks/a%2Fb/tutor/sessions/continuations",
    { revision: 0, prior_turn_id: "chosen", request_key: "branch" }, { headers: {} });
  await expect(continueTutorSession("a/b", 1, "chosen", "branch")).rejects.toThrow();
  await expect(continueTutorSession("a/b", 0, "other", "branch")).rejects.toThrow();
});

it("isolates a frame restriction at the gateway and rejects a missing revision", async () => {
  vi.mocked(http.post).mockResolvedValue({ data: { data: {} } });
  const body = { client_turn_id: "k", text: "Why?", socratic: false, frame_ms: [0], find_frames: false };
  await submitTutorTurn("t", "s", { ...body, visual_revision: 0, frames_only: true });
  expect(http.post).toHaveBeenLastCalledWith("/api/tasks/t/tutor/sessions/s/frames-only-turns",
    { ...body, visual_revision: 0 }, { headers: {} });
  await expect(submitTutorTurn("t", "s", { ...body, frames_only: true })).rejects.toThrow();
});

it("never sends a restricted region through a route that may ignore the crop", async () => {
  vi.mocked(http.post).mockResolvedValue({ data: { data: {} } });
  const body = { client_turn_id: "q", text: "What?", socratic: true, frame_ms: [0], find_frames: false, visual_revision: 0,
    frame_crop: { frame_ids: ["a".repeat(64)], region: { left: 0, top: 2, right: 6, bottom: 5, width: 10, height: 5 } } };
  await submitTutorTurn("t", "s", { ...body, frames_only: true });
  expect(http.post).toHaveBeenLastCalledWith("/api/tasks/t/tutor/sessions/s/region-turns", body, { headers: {} });
  await expect(submitTutorTurn("t", "s", body)).rejects.toThrow();
  await expect(submitTutorTurn("t", "s", { ...body, frames_only: true, find_frames: true })).rejects.toThrow();
  await expect(submitTutorTurn("t", "s", { ...body, frames_only: true, frame_ms: [0, 1] })).rejects.toThrow();
});

it("binds investigations to one revision and keeps automatic images opt-in", async () => {
  vi.mocked(http.post).mockResolvedValue({ data: { data: {} } });
  const base = { client_turn_id: "c", text: "Check", socratic: false };
  await submitTutorTurn("t", "s", { ...base, investigation_revision: 0 });
  expect(http.post).toHaveBeenLastCalledWith("/api/tasks/t/tutor/sessions/s/investigation-turns",
    { ...base, frame_ms: [], find_frames: false, visual_revision: 0 }, { headers: {} });
  await expect(submitTutorTurn("t", "s", { ...base, investigation_revision: 0, visual_revision: 1,
    find_frames: true })).rejects.toThrow();
});
