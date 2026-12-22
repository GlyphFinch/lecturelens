import { expect, it } from "vitest";
import { tutorDrafts } from "./tutorDrafts";

it("does not lose a frame restriction or accept a wider pending request on reload", () => {
  const draft = () => tutorDrafts(605, "restricted", 14);
  const turn = { client_turn_id: "q", visual_revision: 14, frame_ms: [0], find_frames: false,
    text: "question", socratic: false, frames_only: true };
  const saved = { framesOnly: true, frames: [0], findFrames: false, text: "question",
    socratic: false, sending: { key: "req", turn } };
  draft().write("", saved);
  expect(draft().read("")?.sending?.turn).toEqual(turn);
  draft().write("", { ...saved, framesOnly: false });
  expect(draft().read("")).toBeUndefined();
  draft().write("", { ...saved, sending: { key: "req", turn: { ...turn, frames_only: undefined } } });
  expect(draft().read("")).toBeUndefined();
  draft().write("", { ...saved, frames: [], sending: undefined });
  expect(draft().read("")).toBeUndefined();
  draft().write("");
});
