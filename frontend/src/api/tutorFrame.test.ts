import { expect, it, vi } from "vitest";
import { searchTutorFrames } from "./tutorFrame";
import { http } from "./http";
vi.mock("./http", () => ({ http: { post: vi.fn() } }));
vi.mock("./authToken", () => ({ authHeader: () => ({ Authorization: "test" }) }));

const at = (at_ms: number) => ({ at_ms, jpeg: "/9j/valid", evidence_id: String(at_ms).padStart(64, "0") });
const signal = new AbortController().signal;
const request = () => searchTutorFrames("a+b", 2, "word", [1], 3, signal);
it("keeps the course, scope and question out of preview caches and query strings", async () => {
  const frames = [at(1), at(0)];
  vi.mocked(http.post).mockResolvedValue({ data: { data: { revision: 2, frames } } });
  expect(await request()).toEqual(frames);
  expect(http.post).toHaveBeenCalledWith("/api/tasks/a%2Bb/tutor/frame-search", { revision: 2, text: "word", frame_ms: [1] },
    { headers: { Authorization: "test" }, signal });
});
it.each([[1, [at(1)]], [2, []], [2, [at(0), at(1)]], [2, [at(1), at(1)]], [2, [at(1), at(-1)]],
  [2, [at(1), at(3), at(4), at(5)]], [2, [{ ...at(1), jpeg: "data:other" }]], [2, [{ ...at(1), evidence_id: "wrong" }]]])
("rejects mismatched or unsafe previews for revision %s and %o", async (revision, frames) => {
  vi.mocked(http.post).mockResolvedValue({ data: { data: { revision, frames } } });
  await expect(request()).rejects.toThrow();
});
