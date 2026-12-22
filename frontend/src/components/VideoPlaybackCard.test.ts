import { describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import VideoPlaybackCard from "./VideoPlaybackCard.vue";

describe("VideoPlaybackCard pending seek", () => {
  it("applies a seek requested before the player metadata is ready", async () => {
    const wrapper = mount(VideoPlaybackCard, {
      props: {
        title: "课程视频",
        description: "测试视频",
        playbackUrl: "",
        loading: true,
        errorMessage: "",
      },
    });

    wrapper.vm.seekTo(42);
    await wrapper.setProps({ playbackUrl: "/video.mp4", loading: false });
    const video = wrapper.get("video").element as HTMLVideoElement;
    vi.spyOn(video, "play").mockResolvedValue(undefined);

    await wrapper.get("video").trigger("loadedmetadata");

    expect(video.currentTime).toBe(42);
    expect(video.play).not.toHaveBeenCalled();
  });

  it("uses the probed subtitle language and has no static codec warning", () => {
    const wrapper = mount(VideoPlaybackCard, {
      props: {
        title: "课程视频",
        description: "测试视频",
        playbackUrl: "/video.mp4",
        loading: false,
        errorMessage: "",
        subtitleTrackUrl: "/subtitle.vtt",
        subtitleLanguage: "en",
      },
    });

    expect(wrapper.get("track").attributes("srclang")).toBe("en");
    expect(wrapper.text()).not.toContain("当前浏览器可能不支持该视频编码");
  });

  it("shows codec guidance only for a real unsupported-source error and clears it on canplay", async () => {
    const wrapper = mount(VideoPlaybackCard, {
      props: {
        title: "课程视频",
        description: "测试视频",
        playbackUrl: "/video.mp4",
        loading: false,
        errorMessage: "",
      },
    });
    const video = wrapper.get("video").element as HTMLVideoElement;
    Object.defineProperty(video, "error", { configurable: true, value: { code: 4 } });

    await wrapper.get("video").trigger("error");
    expect(wrapper.get("el-alert").attributes("title")).toContain("浏览器不支持该视频编码或格式");

    await wrapper.get("video").trigger("canplay");
    expect(wrapper.find("el-alert").exists()).toBe(false);
  });
});

it("reports bounded positions and forces the final seek coordinate", async () => {
  const wrapper = mount(VideoPlaybackCard, { props: { title: "video", description: "", playbackUrl: "/media", loading: false, errorMessage: "" } });
  const video = wrapper.get("video").element as HTMLVideoElement;
  video.currentTime = 1.234; await wrapper.get("video").trigger("timeupdate");
  video.currentTime = 1.3; await wrapper.get("video").trigger("timeupdate");
  expect(wrapper.emitted("position")).toEqual([[1234]]);
  video.currentTime = 4.567; await wrapper.get("video").trigger("seeked");
  expect(wrapper.emitted("position")!.at(-1)).toEqual([4567]);
  wrapper.unmount();
});
it("clamps restoration to media duration without autoplay", async () => {
  const wrapper = mount(VideoPlaybackCard, { props: { title: "video", description: "", playbackUrl: "/media", loading: false, errorMessage: "", seekRequest: { milliseconds: 100000, sequence: 1 } } });
  const video = wrapper.get("video").element as HTMLVideoElement;
  Object.defineProperty(video, "duration", { value: 12 });
  const play = vi.spyOn(video, "play");
  await wrapper.get("video").trigger("loadedmetadata");
  expect(video.currentTime).toBe(12); expect(play).not.toHaveBeenCalled();
  expect(wrapper.emitted("position")).toEqual([[12000]]);
  wrapper.unmount();
});
it("retains the position through token refresh and respects paused intent", async () => {
  const wrapper = mount(VideoPlaybackCard, { props: { title: "video", description: "", playbackUrl: "/old", loading: false, errorMessage: "" } });
  const old = wrapper.get("video").element as HTMLVideoElement;
  Object.defineProperty(old, "paused", { value: true });
  old.currentTime = 8; await wrapper.get("video").trigger("seeked");
  await wrapper.setProps({ playbackUrl: "", loading: true });
  await wrapper.setProps({ playbackUrl: "/new", loading: false });
  const video = wrapper.get("video").element as HTMLVideoElement;
  const play = vi.spyOn(video, "play");
  await wrapper.get("video").trigger("loadedmetadata");
  expect(video.currentTime).toBe(8); expect(play).not.toHaveBeenCalled();
  wrapper.unmount();
});
it("keeps the latest pending seek and ignores detached metadata positions", async () => {
  const wrapper = mount(VideoPlaybackCard, { props: { title: "video", description: "", playbackUrl: "", loading: true, errorMessage: "" } });
  wrapper.vm.seekTo(2); wrapper.vm.seekTo(9);
  await wrapper.setProps({ playbackUrl: "/media", loading: false });
  await wrapper.get("video").trigger("timeupdate");
  expect(wrapper.emitted("position")).toBeUndefined();
  await wrapper.get("video").trigger("loadedmetadata");
  expect((wrapper.get("video").element as HTMLVideoElement).currentTime).toBe(9);
  expect(wrapper.emitted("position")).toEqual([[9000]]);
  wrapper.unmount();
});

it("listens to one new excerpt at media speed, restores mute, and never replays on restore", async () => {
  const request = { milliseconds: 2000, listenUntilMs: 3000, pause: true, sequence: 1 };
  const w = mount(VideoPlaybackCard, { props: {
    title: "video", playbackUrl: "/media", loading: false, errorMessage: "", lesson: true, seekRequest: request,
  } });
  const el = w.get("video");
  const video = el.element as HTMLVideoElement;
  const play = vi.spyOn(video, "play").mockResolvedValue(undefined);
  const pause = vi.spyOn(video, "pause").mockImplementation(() => {});
  Object.defineProperty(video, "readyState", { value: 3 });
  Object.defineProperty(video, "paused", { configurable: true, value: false });
  await el.trigger("loadedmetadata");
  expect(play).not.toHaveBeenCalled();
  video.muted = true;
  await w.setProps({ seekRequest: { ...request, sequence: 2 } });
  expect(play).toHaveBeenCalledOnce();
  expect(video.muted).toBe(false);
  pause.mockClear();
  video.currentTime = 2.999;
  await el.trigger("timeupdate");
  expect(pause).not.toHaveBeenCalled();
  video.currentTime = 3;
  await el.trigger("timeupdate");
  expect(pause).toHaveBeenCalledOnce();
  expect(video.muted).toBe(true);
  w.vm.stopListening();
  expect(pause).toHaveBeenCalledOnce();
  await w.setProps({ seekRequest: { milliseconds: 5000, sequence: 3, pause: true } });
  expect(play).toHaveBeenCalledOnce();
  await w.setProps({ seekRequest: { ...request, sequence: 4 } });
  expect(video.muted).toBe(false);
  pause.mockClear();
  w.vm.stopListening();
  expect(pause).toHaveBeenCalledOnce();
  expect(video.muted).toBe(true);
  w.unmount();
});
it("a newer navigation or hiding the player withdraws a pending listen before metadata", async () => {
  const request = { milliseconds: 100, listenUntilMs: 2300, pause: true, sequence: 1 };
  const w = mount(VideoPlaybackCard, { props: {
    title: "video", playbackUrl: "/media", loading: false, errorMessage: "", lesson: true,
  } });
  const video = w.get("video");
  const play = vi.spyOn(video.element as HTMLVideoElement, "play").mockResolvedValue(undefined);
  await w.setProps({ seekRequest: request });
  await w.setProps({ inactive: true });
  await w.setProps({ inactive: false });
  await video.trigger("loadedmetadata");
  await w.setProps({ seekRequest: { ...request, sequence: 2 } });
  await w.setProps({ seekRequest: { milliseconds: 1000, pause: true, sequence: 3 } });
  await video.trigger("canplay");
  expect(play).not.toHaveBeenCalled();
  w.unmount();
});

it("reports manual media seeks without treating playback or programmed seeks as intent", async () => {
  const wrapper = mount(VideoPlaybackCard, { props: { title: "video", description: "", playbackUrl: "/media", loading: false, errorMessage: "" } });
  const video = wrapper.get("video");
  await video.trigger("timeupdate");
  wrapper.vm.seekTo(2);
  await video.trigger("loadedmetadata"); await video.trigger("seeking"); await video.trigger("seeked");
  expect(wrapper.emitted("manualSeek")).toBeUndefined();
  (video.element as HTMLVideoElement).currentTime = 7;
  await video.trigger("seeking");
  expect(wrapper.emitted("manualSeek")).toHaveLength(1);
  wrapper.unmount();
});

it("pauses an inactive player without discarding its coordinate or resuming on return", async () => {
  const wrapper = mount(VideoPlaybackCard, { props: { title: "video", description: "", playbackUrl: "/media", loading: false, errorMessage: "" } });
  const video = wrapper.get("video").element as HTMLVideoElement;
  video.currentTime = 17;
  const pause = vi.spyOn(video, "pause"), play = vi.spyOn(video, "play");
  await wrapper.setProps({ inactive: true });
  expect(pause).toHaveBeenCalledOnce();
  expect(video.currentTime).toBe(17);
  await wrapper.setProps({ inactive: false });
  expect(wrapper.get("video").element).toBe(video);
  expect(play).not.toHaveBeenCalled();
  wrapper.unmount();
});

it("cancels token-refresh play intent when hidden and rejects a late play event", async () => {
  const wrapper = mount(VideoPlaybackCard, { props: { title: "video", description: "", playbackUrl: "/old", loading: false, errorMessage: "" } });
  const video = wrapper.get("video").element as HTMLVideoElement;
  Object.defineProperty(video, "paused", { configurable: true, value: false });
  video.currentTime = 8; await wrapper.get("video").trigger("timeupdate");
  const play = vi.spyOn(video, "play"), pause = vi.spyOn(video, "pause");
  await wrapper.setProps({ playbackUrl: "/new" });
  await wrapper.setProps({ inactive: true });
  await wrapper.get("video").trigger("loadedmetadata");
  expect(video.currentTime).toBe(8); expect(play).not.toHaveBeenCalled();
  await wrapper.get("video").trigger("play");
  expect(pause).toHaveBeenCalledTimes(2);
  await wrapper.setProps({ inactive: false });
  await wrapper.get("video").trigger("loadedmetadata");
  expect(play).not.toHaveBeenCalled();
  wrapper.unmount();
});

it("keeps explicit playback intent on a visible token refresh and pauses on unmount", async () => {
  const wrapper = mount(VideoPlaybackCard, { props: { title: "video", description: "", playbackUrl: "/old", loading: false, errorMessage: "" } });
  const video = wrapper.get("video").element as HTMLVideoElement;
  Object.defineProperty(video, "paused", { configurable: true, value: false });
  const play = vi.spyOn(video, "play").mockResolvedValue(undefined), pause = vi.spyOn(video, "pause");
  await wrapper.setProps({ playbackUrl: "/new" });
  await wrapper.get("video").trigger("loadedmetadata");
  expect(play).toHaveBeenCalledOnce(); expect(pause).not.toHaveBeenCalled();
  wrapper.unmount(); expect(pause).toHaveBeenCalledOnce();
});

describe("lesson playback preferences", () => {
  const a = "lecturelens.lesson.v1:[2,\"course\",\"playback\"]";
  const b = "lecturelens.lesson.v1:[3,\"course\",\"playback\"]";
  const lesson = (preferenceKey: string) => mount(VideoPlaybackCard, { props: {
    lesson: true, compact: true, title: "video", playbackUrl: "/course", loading: false, errorMessage: "",
    subtitleText: "WEBVTT\n\n00:00:00.000 --> 00:00:10.000\nExample\n", preferenceKey,
  } });

  it("restores explicit preferences after reload without playing audio or persisting a link", async () => {
    const first = lesson(a);
    await first.get("select").setValue("1.5");
    await first.get('[aria-label="静音"]').trigger("click");
    await first.get('[aria-label="视频字幕"]').trigger("click");
    first.unmount();
    const restored = lesson(a);
    const video = restored.get("video").element;
    const play = vi.spyOn(video, "play");
    await restored.get("video").trigger("loadedmetadata");
    expect([video.playbackRate, video.muted]).toEqual([1.5, true]);
    expect(restored.get(".video-card__subtitle-overlay").text()).toBe("Example");
    expect(JSON.parse(sessionStorage.getItem(a)!)).toEqual({ speed: 1.5, muted: true, captions: true });
    expect(play).not.toHaveBeenCalled();
    await restored.setProps({ preferenceKey: b });
    expect([video.playbackRate, video.muted]).toEqual([1, false]);
    expect(restored.find(".video-card__subtitle-overlay").exists()).toBe(false);
    expect(sessionStorage.getItem(b)).toBeNull();
    await restored.setProps({ preferenceKey: a });
    expect([video.playbackRate, video.muted]).toEqual([1.5, true]);
    restored.unmount();
    sessionStorage.removeItem(a);
  });

  it("ignores unsupported rates and non-boolean settings while allowing controls without storage", async () => {
    sessionStorage.setItem(b, JSON.stringify({ speed: 10, muted: "false", captions: 1 }));
    const wrapper = lesson(b);
    await wrapper.get("video").trigger("loadedmetadata");
    const video = wrapper.get("video").element;
    expect([video.playbackRate, video.muted]).toEqual([1, false]);
    expect(wrapper.get('[aria-label="视频字幕"]').attributes("aria-pressed")).toBe("false");
    await wrapper.setProps({ preferenceKey: "" });
    await wrapper.get("select").setValue("0.75");
    expect(video.playbackRate).toBe(0.75);
    expect(JSON.parse(sessionStorage.getItem(b)!).speed).toBe(10);
    wrapper.unmount();
    sessionStorage.removeItem(b);
  });
});

it.each(["course", "vtt"])("uses the reader's millisecond for %s captions after a sub-millisecond seek drift", async source => {
  const wrapper = mount(VideoPlaybackCard, { props: {
    title: "video", playbackUrl: "/media", loading: false, errorMessage: "", lesson: true, compact: true,
    ...(source === "course"
      ? { captionAt: (seconds: number) => seconds < 8.456 ? "First" : seconds < 10 ? "Second" : "" }
      : { subtitleText: "WEBVTT\n\n00:00.000 --> 00:08.456\nFirst\n\n00:08.456 --> 00:10.000\nSecond\n" }),
  } });
  const video = wrapper.get("video");
  await wrapper.get('[aria-label="视频字幕"]').trigger("click");
  for (const [seconds, expected] of [[8.455, "First"], [8.455998, "Second"], [9.999998, ""]] as const) {
    video.element.currentTime = seconds;
    await video.trigger("seeked");
    expect(wrapper.emitted("position")!.at(-1)).toEqual([Math.round(seconds * 1000)]);
    const overlay = wrapper.find(".video-card__subtitle-overlay");
    expect(overlay.exists() ? overlay.text() : "").toBe(expected);
    expect(video.element.currentTime).toBe(seconds);
  }
  wrapper.unmount();
});

it("uses one half-open VTT interval inline, then returns captions to the native fullscreen player", async () => {
  const wrapper = mount(VideoPlaybackCard, { props: {
    title: "video", playbackUrl: "/media", loading: false, errorMessage: "", lesson: true, compact: true,
    subtitleTrackUrl: "/clip.vtt", subtitleText: "WEBVTT\n\n00:00.000 --> 00:05.000\nFirst\n\n00:05.000 --> 00:09.000\nSecond\n",
  } });
  const video = wrapper.get("video");
  const track = { mode: "disabled" };
  Object.defineProperty(video.element, "textTracks", { value: [track], configurable: true });
  video.element.currentTime = 5;
  await video.trigger("loadedmetadata");
  await wrapper.get('[aria-label="视频字幕"]').trigger("click");
  expect(track.mode).toBe("hidden");
  expect(wrapper.get(".video-card__subtitle-overlay").text()).toBe("Second");
  await video.trigger("webkitbeginfullscreen");
  expect(track.mode).toBe("showing");
  expect(wrapper.find(".video-card__subtitle-overlay").exists()).toBe(false);
  await video.trigger("webkitendfullscreen");
  expect(track.mode).toBe("hidden");
  expect(wrapper.get(".video-card__subtitle-overlay").text()).toBe("Second");
  video.element.currentTime = 9;
  await video.trigger("seeked");
  expect(wrapper.find(".video-card__subtitle-overlay").exists()).toBe(false);
  wrapper.unmount();
});
