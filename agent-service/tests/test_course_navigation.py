"""Synthetic multilingual lessons. These tests never call a provider."""

import json

import pytest
from test_course_tutor import Lecture, line

from lecturelens_agent.study.errors import StudyError
from lecturelens_real_eval.tutor.course_answer import checked_answer
from lecturelens_real_eval.tutor.course_context import choose, course_data, timeline
from lecturelens_real_eval.tutor.course_frames import select_frames
from lecturelens_real_eval.tutor.course_navigation import align, aligned_search, terms
from lecturelens_real_eval.tutor.light import LIGHT_ABSTENTION


def test_unanswered_text_must_come_from_the_learner_and_carries_no_answer():
    question = {"learner_text": "Which label is above the lake?"}
    proposal = dict(outcome="insufficient_evidence", missing=["above the lake"], steps=[])
    answer, quotes, missing = checked_answer(json.dumps(proposal), [line(1)], question)
    assert answer["text"] == LIGHT_ABSTENTION and not quotes and missing == proposal["missing"]
    for edit in (
        dict(missing=["   "]),
        dict(missing=["above a lake"]),
        dict(missing=["lake", "a new claim"]),
        dict(next_action="study"),
        dict(steps=[dict(text="claim", support=[])]),
    ):
        with pytest.raises(StudyError):
            checked_answer(json.dumps(proposal | edit), [line(1)], question)


def hint(i, text="闪烁的信号灯", source="SUBTITLE_TRANSLATION"):
    return line(i, text) | dict(evidence_id=line(i + 100)["evidence_id"], source_type=source)


def test_navigation_requires_matching_time_for_translation_and_containing_time_for_ocr():
    rows = [line(1), line(2), line(3)]
    assert not align(rows, [hint(0), hint(1) | dict(end_ms=1500), hint(4, source="OCR")])
    assert not align([line(1), line(2) | dict(start_ms=1000, end_ms=2000)], [hint(1)])
    assert align(rows, [hint(2, "SCREEN", "OCR") | dict(start_ms=2777)]) == {
        line(2)["evidence_id"]: {"SCREEN"}
    }
    with pytest.raises(StudyError):
        align(rows, [hint(2, source="SUBTITLE")])


def test_matching_prefers_whole_terms_and_uses_translation_only_for_addresses():
    assert {"信号", "号灯", "get_count"} <= terms("信号灯GET_ＣＯＵＮＴ")
    rows = [line(1), line(2), line(3)]
    aliases = align(rows, [hint(1, "信任 编号 熄灯"), hint(2), hint(3, "照明灯")])
    ranks = list(aligned_search(rows, aliases, ["为什么信号灯变了？"]))
    assert ranks[0]["evidence_ids"] == [rows[1]["evidence_id"]]
    assert "闪烁" not in str(ranks)


def test_whole_transcript_uses_separate_search_lanes_only_for_automatic_images():
    class Lesson(Lecture):
        def read(self, scope, action="CHECK", **kwargs):
            result = super().read(scope, action, **kwargs)
            if action == "TUTOR_TIMELINE":
                result["navigation"] = [hint(41)]
            if action == "TUTOR_SEARCH":
                result["evidence"] = [line(i) for i in (1, 2, 0, 29)]
            return result

    lesson = Lesson({})
    aliases = {}
    rows = timeline(lesson, {}, navigation=aliases)
    turn = dict(ordinal=1, learner_text="帮我找信号灯", anchor_ms=None, socratic=False)
    assert choose(rows, turn, [], lesson, {}, navigation=aliases) == (rows, None, [])
    visual = dict(frame_ms=[], find_frames=True)
    turn.update(checkpoint=dict(visual=visual))
    selected, at, searches = choose(rows, turn, [], lesson, {}, navigation=aliases)
    assert selected == rows and lesson.actions.count("TUTOR_SEARCH") == 1
    assert select_frames(visual, rows, turn["learner_text"], [], searches, lesson, {}) == [1500, 29500, 41500]
    data = course_data(selected, turn, at, "transcript")
    assert not data["derived"] and "闪烁" not in str(data) and "闪烁" not in str(searches)
    assert lesson.actions.count("TUTOR_SEARCH") == 1


def test_long_context_spends_remaining_bytes_near_matches_instead_of_stopping_after_two_neighbors():
    lesson = Lecture({})
    rows = lesson.rows
    turn = dict(ordinal=1, learner_text="哪里有信号灯？", anchor_ms=None)
    selected, _, _ = choose(rows, turn, [], lesson, {}, budget=1370, navigation=align(rows, [hint(14)]))
    indices = {e["start_ms"] // 1000 for e in selected}
    assert set(range(10, 19)) | set(range(27, 36)) <= indices
    assert len(indices) < len(rows)


def test_comparison_queries_keep_their_subjects_and_do_not_spend_a_search_on_format():
    from lecturelens_real_eval.tutor.course_navigation import course_queries

    first = "图中的两个向量，怎么构成平面"
    second = "与末尾的三维情形相比，哪些点重合"
    question = f"{first}？{second}？请用表格。"
    assert course_queries(question) == [question, first, second]
    assert course_queries("What is X? Which angle follows? Use bullets.")[-1] == "Which angle follows"


@pytest.mark.parametrize("question", ["按授课顺序梳理整节课的主线", "Summarize this lecture."])
def test_course_map_reaches_the_middle_even_when_searches_cluster_at_one_end(question):
    lesson = Lecture({})
    rows = [line(i, "An explanation. " * 10) for i in range(500)]
    turn = dict(ordinal=2, learner_text=question)
    history = [dict(learner_text="Here?", anchor_ms=400, cited=[])]
    complete, at, searches = choose(rows, turn, history, lesson, {})
    assert complete == rows and at is None and not searches
    oversize = [line(i, "An explanation. " * 10) for i in range(3000)]
    windows, _, _ = choose(oversize, turn, history, lesson, {})
    assert len(windows) < len(oversize)
    assert {row["start_ms"] // 100000 for row in windows} == set(range(30))
    assert windows[0] == oversize[0] and windows[-1] == oversize[-1]


def test_automatic_and_manual_screen_moments_get_their_own_speech_context():
    lesson = Lecture({})
    rows = [line(i, "Some speech. " * 11) for i in range(800)]
    visual = dict(frame_ms=[], find_frames=True)
    turn = dict(ordinal=1, learner_text="Find triangle", checkpoint=dict(visual=visual))
    hits = [{"tool": "screen_search", "times": [600345]}]
    located, _, _ = choose(rows, turn, [], lesson, {}, screen_hits=hits)
    assert all(r in located for r in rows[599:602])
    visual.update(frame_ms=[234050], find_frames=False)
    one, _, _ = choose(rows, turn, [], lesson, {})
    assert all(r in one for r in rows[230:239])
    for question in ["字符串最后为什么还有一行？", "Why is there a newline at the end of the string?"]:
        same, _, _ = choose(rows, dict(turn, learner_text=question), [], lesson, {})
        assert len(same) <= len(one) + 1
    visual.update(frame_ms=[234050, 521140])
    two, _, _ = choose(rows, turn, [], lesson, {})
    assert all(r in two for r in [*rows[230:239], *rows[517:526]])
    assert len(one) < len(two) < len(located)


def test_overlapping_frame_windows_share_space_and_silent_moments_find_neighboring_speech():
    from lecturelens_real_eval.tutor.course_context import FRAME_WINDOW_BYTES, _screen_budget
    from lecturelens_real_eval.tutor.course_passages import lesson_data

    assert _screen_budget([120, 140, 180], [1, 1, 1]) == FRAME_WINDOW_BYTES
    assert _screen_budget([120, 140, 180], [2, 0, 1]) == FRAME_WINDOW_BYTES + 260
    lesson = Lecture({})
    rows = [line(i, "Some speech. " * 11) for i in range(800) if i not in (234, 235)]
    times = [234050, 235300, 235100]
    visual = dict(frame_ms=times, find_frames=False)
    turn = dict(ordinal=1, learner_text="What changed?", socratic=False, checkpoint=dict(visual=visual))
    selected, _, _ = choose(rows, turn, [], lesson, {})
    assert all(r in selected for r in rows[230:238])
    data = lesson_data(selected, turn, [], None, "windows", moments=times)
    assert data["overlapping_speech"] == {str(ms): [] for ms in times}
    visual.update(frame_ms=[234050, 521140, 755500])
    spread, _, _ = choose(rows, turn, [], lesson, {})
    assert len(selected) < len(spread)
    assert all(r in spread for r in (rows[233], rows[519], rows[753]))
    assert choose(rows, turn, [], lesson, {})[0] == spread


def test_oversized_transcript_never_falls_back_to_teaching_from_translation_or_ocr():
    from types import SimpleNamespace

    from lecturelens_real_eval.tutor.course import CourseTutor

    rows = [line(2), hint(3), hint(4, "Screen text", "OCR")]

    class Oversized(Lecture):
        def read(self, scope, action="CHECK", **kwargs):
            if action == "TUTOR_TIMELINE":
                return dict(complete=False, evidence=[])
            if action == "TUTOR_SEARCH":
                return dict(evidence=rows)
            assert action == "READ"
            return dict(evidence=[row for row in rows if row["evidence_id"] in kwargs["evidence_ids"]])

    tutor = CourseTutor(SimpleNamespace(engine="light"), Oversized({}))
    turn = dict(
        ordinal=1,
        learner_text="What was said?",
        socratic=False,
        anchor_ms=None,
        passage_only=False,
        checkpoint=dict(binding={}),
    )
    state = tutor.prepare({}, turn, [])
    assert state["evidence"] == [line(2)]
    assert "闪烁" not in str(state["messages"]) and "Screen text" not in str(state["messages"])


def test_opening_and_closing_examples_remain_continuous_despite_many_unrelated_hits():
    from lecturelens_real_eval.tutor.light_retrieval import MAX_CONTEXT

    class ManyHits(Lecture):
        def read(self, scope, action="CHECK", **kwargs):
            assert action == "TUTOR_SEARCH"
            return {"evidence": self.rows[100:900:50][:MAX_CONTEXT]}

    lesson = ManyHits({})
    lesson.rows = [line(i, f"Topic {i}. " + "Long explanations. " * 10) for i in range(1000)]
    turn = dict(ordinal=1, learner_text="开头和最后探讨了什么？", anchor_ms=None)
    selected, _, _ = choose(lesson.rows, turn, [], lesson, {})
    localized, _, _ = choose(lesson.rows, dict(turn, anchor_ms=240000), [], lesson, {})
    assert len(localized) < len(selected) < len(lesson.rows)
    assert selected[:50] == lesson.rows[:50] and selected[-50:] == lesson.rows[-50:]
    assert lesson.rows[240] in localized


def test_optical_locator_uses_actual_screen_time_even_during_silence():
    from lecturelens_real_eval.tutor.course_navigation import screen_search

    speech = [line(0), line(1), line(5), line(6), line(9)]
    ocr = {714: "Monday", 1567: "list_items foo", 4000: "list_items > confirmed", 9466: "press any key"}
    match = list(screen_search(ocr, ["在哪显示 list_items 和 confirmed？"]))
    assert match[0]["times"] == [4000, 1567]
    assert "list_items" not in str(match)
    assert not list(screen_search(ocr, ["风向是多少"]))
    locations = [*match, {"query": "where", "evidence_ids": [line(9)["evidence_id"]]}]
    v = dict(frame_ms=[], find_frames=True)
    assert select_frames(v, speech, "where", [], locations, None, {}) == [1567, 4000, 9500]
    assert select_frames(v, speech, "at 00:05", [], locations, None, {}) == [5000]
    assert select_frames(v, [], "where", [], match, None, {}) == [1567, 4000]


def test_screen_find_sends_original_pixels_and_nearby_speech_but_no_ocr_text():
    from lecturelens_real_eval.tutor.course import CourseTutor

    class Screen(Lecture):
        def read(self, scope, action="CHECK", **kwargs):
            result = super().read(scope, action, **kwargs)
            if action == "TUTOR_TIMELINE":
                result["navigation"] = [
                    hint(11, "worksheet load_data injection", "OCR") | dict(start_ms=11107, end_ms=11107),
                    hint(20, "slides", "OCR"),
                ]
            return result

    q = "定位 load_data 的画面"
    turn = dict(
        ordinal=2,
        learner_text=q,
        socratic=False,
        anchor_ms=None,
        passage_only=False,
        checkpoint=dict(visual=dict(frame_ms=[], find_frames=True), binding={}),
    )
    auth = Screen({})
    from types import SimpleNamespace

    runtime = CourseTutor(SimpleNamespace(engine="light"), auth)
    state = runtime.prepare({}, turn, [])
    assert 11107 in state["observed_ms"] and 11500 not in state["observed_ms"]
    assert "injection" not in str(state)
    assert state["coverage"] == "transcript"
    turn["checkpoint"]["visual"] = None
    assert not runtime.prepare({}, turn, [])["observed_ms"]


def test_only_drop_weaker_screens_when_looking_for_one_specific_page():
    from lecturelens_real_eval.tutor.course_navigation import course_queries, screen_search

    ocr = {20: "simulation Start", 4000: "Start button", 8000: "simulation Start", 9030: "time"}
    q = "哪一页提到 simulation？这页的 Start 是什么颜色？"
    hits = list(screen_search(ocr, course_queries(q)))
    assert [h["times"] for h in hits] == [[20, 8000]]
    hits.append({"query": q, "evidence_ids": [line(2)["evidence_id"]]})
    v = dict(frame_ms=[], find_frames=True)
    assert select_frames(v, [line(2)], q, [], hits, None, {}) == [20, 8000]
    for q in (
        "Which slide shows Start and simulation before and after?",
        "对照这页 simulation 和下一页的 Start",
    ):
        assert 4000 in next(screen_search(ocr, [q]))["times"]
    assert 9030 in next(screen_search(ocr, ["Which slide lists simulation Start time?"]))["times"]


def test_frame_clock_never_rounds_across_an_edit():
    from lecturelens_real_eval.tutor.course_context import stated_times

    q = "At 00:00.007, 00:15.9 and 01:08:40.21?"
    assert stated_times(q) == [7, 15900, 4120210]
    assert not stated_times("Wrong clock 00:61 and 00:15.9254")
    v = dict(frame_ms=[7], find_frames=True)
    assert select_frames(v, [], q, [], [], None, {}) == [7, 15900, 4120210]


def test_silent_video_needs_permission_for_images_and_ignores_unverified_ocr_claims():
    from types import SimpleNamespace

    from lecturelens_real_eval.tutor.course import CourseTutor

    class Silent(Lecture):
        def read(self, scope, action="CHECK", **kwargs):
            if action == "TUTOR_TIMELINE":
                return dict(complete=True, evidence=self.rows, navigation=[hint(2, "cat hollow", "OCR")])
            raise AssertionError(action)

    auth = Silent({})
    auth.rows = []
    tutor = CourseTutor(SimpleNamespace(engine="light"), auth)
    turn = dict(
        ordinal=1,
        learner_text="What is written under cat?",
        socratic=False,
        anchor_ms=None,
        passage_only=False,
        checkpoint=dict(binding={}),
    )
    with pytest.raises(StudyError, match="TUTOR_FRAME_REQUIRED"):
        tutor.prepare({}, turn, [])
    turn["checkpoint"]["visual"] = dict(frame_ms=[], find_frames=True)
    state = tutor.prepare({}, turn, [])
    assert state["coverage"] == "frames"
    assert state["observed_ms"] == [2000] and not state["selected"]
    assert not json.loads(state["messages"][1]["content"])["speech"]
    assert "hollow" not in str(state)
    assert tutor.verify_text({}, state) == []
    auth.rows = [line(0)]
    with pytest.raises(StudyError, match="COURSE_UNAVAILABLE_OR_CHANGED"):
        tutor.verify_text({}, state)


def test_spaced_han_optical_words_locate_original_timestamp_without_mutating_speech():
    from lecturelens_real_eval.tutor.course_navigation import course_queries, screen_search

    rows = [line(5, "將會看到什麼？")]
    raw = hint(5, "綠 色   信　號 燈 restart_timer", "OCR")
    matched = 5789
    raw["start_ms"] = matched
    aliases = align(rows, [raw])
    assert aliases[rows[0]["evidence_id"]] == {"綠色信號燈 restart_timer"}
    assert raw["text"] == "綠 色   信　號 燈 restart_timer"
    query = "哪一頁有信號燈？"
    (hit,) = screen_search({matched: raw["text"], 6200: "燈泡"}, course_queries(query), speech=rows)
    assert hit["times"] == [matched] and hit["single_page"]
    assert rows[0]["text"] == "將會看到什麼？"


def test_repeated_heading_cannot_displace_two_distinctive_spoken_landmarks():
    from lecturelens_real_eval.tutor.course_navigation import screen_search

    rows = [line(i) for i in range(27)]
    rows[9] = line(9, "The arched stone entrance is visible.")
    rows[23] = line(23, "Behind the crimson sculpture, look.")
    visual = dict(frame_ms=[], find_frames=True)
    q = "On which slide with a photo of an arched stone entrance is the crimson sculpture?"
    hits = list(screen_search({80: "photo", 2020: "photo", 4090: "photo", 5670: "chart"}, [q], speech=rows))
    assert set(hits[0]["spoken_clues"]) >= {rows[i]["evidence_id"] for i in (9, 23)}
    assert select_frames(visual, rows, q, [], hits, None, {}) == [80, 9500, 23500]
    assert select_frames(visual, rows, "00:00.123", [], hits, None, {}) == [123]
    # An excluded clue may not reintroduce a timestamp as selected evidence.
    assert 23500 not in select_frames(visual, rows[:23], q, [], hits, None, {})


def test_a_matching_optical_label_does_not_pull_in_a_weaker_spoken_example():
    from lecturelens_real_eval.tutor.course_navigation import screen_search

    rows = [line(2, "Open the window."), line(9, "Set the initial value.")]
    v = dict(frame_ms=[], find_frames=True)
    q = "Which screen has the Run button in the window?"
    hits = list(screen_search({7090: "Run button window", 9300: "window"}, [q], speech=rows))
    assert select_frames(v, rows, q, [], hits, None, {}) == [7090]


def test_a_pinned_frame_on_a_medium_course_does_not_attach_every_other_example():
    lesson = Lecture({})
    rows = [line(i, "Example and source text. " * 5) for i in range(140)]
    turn = dict(ordinal=1, learner_text="Which label?", checkpoint=dict(visual=dict(frame_ms=[71230])))
    selected, _, _ = choose(rows, turn, [], lesson, {})
    assert len(selected) < len(rows)
    assert all(r in selected for r in rows[69:74])
    full, _, _ = choose(rows, {**turn, "checkpoint": {}}, [], lesson, {})
    assert full == rows


def test_current_query_keeps_its_worked_example_despite_many_old_citations():
    class ManyHits(Lecture):
        def read(self, scope, action="CHECK", **kwargs):
            assert action == "TUTOR_SEARCH"
            return {"evidence": self.rows[120:280:10] if kwargs["query"] == "old" else []}

    lesson = ManyHits({})
    rows = lesson.rows = [line(i, "Known topic. " * 8) for i in range(300)]
    rows[60] = line(60, "Current marker.")
    previous = [{"learner_text": "old", "cited": [r["evidence_id"] for r in rows[121::10]]}]
    selected, _, searches = choose(
        rows, dict(ordinal=2, learner_text="marker"), previous, lesson, {}, budget=4800
    )
    assert all(r in selected for r in rows[52:69])
    assert rows[120] in selected and rows[121] in selected
    assert [s["query"] for s in searches if "query" in s] == ["marker", "old"]
    assert list(aligned_search(rows, {}, ["absent", "marker"]))[0]["query_index"] == 1


def test_empty_search_samples_interior_and_identifies_real_omissions():
    from types import SimpleNamespace

    from lecturelens_real_eval.tutor.course import CourseTutor

    class Empty(Lecture):
        def read(self, scope, action="CHECK", **kwargs):
            if action == "TUTOR_SEARCH":
                return {"evidence": []}
            return super().read(scope, action, **kwargs)

    lesson = Empty({})
    rows = lesson.rows = [line(i, "A long session. " * 12) for i in range(500)]
    turn = dict(
        ordinal=1,
        learner_text="未知概念",
        anchor_ms=None,
        socratic=False,
        checkpoint=dict(binding=None),
        passage_only=False,
    )
    state = CourseTutor(SimpleNamespace(engine="light"), lesson).prepare({}, turn, [])
    chosen = set(state["selected"])
    assert any(r["evidence_id"] in chosen for r in rows[210:290])
    assert 0 < len(chosen) < len(rows)
    document = json.loads(state["messages"][1]["content"])
    starts = {ms for ref, ms, _ in document["speech"] if ref in document["after_gap"]}
    assert starts == {
        r["start_ms"]
        for i, r in enumerate(rows)
        if i and r["evidence_id"] in chosen and rows[i - 1]["evidence_id"] not in chosen
    }
