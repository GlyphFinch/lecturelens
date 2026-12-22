"""Action location is independent of the model and does not invent visual evidence."""

import pytest
from test_course_tutor import Lecture, line

from lecturelens_agent.study.errors import StudyError
from lecturelens_real_eval.tutor.contracts import MAX_FRAMES
from lecturelens_real_eval.tutor.course_context import choose, course_data
from lecturelens_real_eval.tutor.course_events import event_search
from lecturelens_real_eval.tutor.course_frames import select_frames
from lecturelens_real_eval.tutor.course_navigation import screen_search


@pytest.mark.parametrize("question", ["What's on screen?", "请找出演示", "Open the valve", "show the result"])
def test_no_event_from_generic_words_or_an_absent_subject(question):
    rows = [line(1, "Now we see the result."), line(2, "We are on screen."), line(3, "这是演示")]
    assert not event_search(rows, {}, question)


def test_local_action_beats_a_distant_mention_but_respects_named_files_and_silence():
    rows = [line(i, "Interlude") for i in range(20)]
    rows[0] = line(0, "We'll run sample.py and invert the colors.")
    rows[7] = line(7, "I run different.py and invert the colors.")
    rows[14] = line(14, "Now, sample.py.")
    rows[15] = line(15, "I hit enter to invert the colors.")
    query = "Show the output after we invert the colors in sample.py"
    (hit,) = event_search(rows, {}, query)
    assert hit["times"][0] == 15750
    assert len(hit["times"]) == MAX_FRAMES
    # An action across a long pause cannot lend weight to this filename.
    interrupted = [*rows[11:15], line(30, rows[15]["text"])]
    (hit,) = event_search(interrupted, {}, query)
    assert all(t < 15000 for t in hit["times"])


def test_one_capture_can_be_silent_while_two_spoken_examples_are_kept():
    rows = [line(i, "nothing here") for i in range(16)]
    rows[1] = line(1, "The three by four grid")
    rows[13] = line(13, "The final grid is rotated.")
    query = "Compare the output from the 3×4 grid to the rotated grid"
    hits = event_search(rows, {}, query)
    assert hits[0]["times"][:2] == [1500, 13500]
    hits.extend(screen_search({810: "none", 40123: "rotated grid"}, [query]))
    visual = dict(frame_ms=[], find_frames=True)
    assert select_frames(visual, rows, query, [], hits, None, {}) == [1500, 13500, 40123]
    pinned = visual | dict(frame_ms=[91002])
    assert select_frames(pinned, rows, query, [], hits, None, {}) == [91002, 1500, 40123]
    assert select_frames(pinned, rows, query + " 00:06", [], hits, None, {}) == [91002, 6000]
    with pytest.raises(StudyError, match="TUTOR_FRAME_LIMIT"):
        select_frames(pinned, rows, query + " 00:06 00:07 00:08", [], hits, None, {})


def test_alias_localizes_in_a_long_course_but_does_not_enter_speech_or_search_journal():
    lecture = Lecture({})
    rows = [line(i, "We will continue. " * 8) for i in range(1100)]
    aliases = {rows[611]["evidence_id"]: {"触发器 点亮", "FORBIDDEN_HINT"}}
    visual = dict(frame_ms=[], find_frames=True)
    question = "触发器更新之前的画面"
    turn = dict(
        learner_text=question, ordinal=1, anchor_ms=None, socratic=False, checkpoint=dict(visual=visual)
    )
    selected, at, searches = choose(rows, turn, [], lecture, {}, navigation=aliases)
    assert 0 < len(selected) < len(rows) and rows[611] in selected
    assert select_frames(visual, selected, question, [], searches, lecture, {}) == [610500, 611500, 612500]
    data = course_data(selected, turn, at, "windows")
    assert "FORBIDDEN_HINT" not in str((data, searches))
    assert not data["derived"]
    for overrides in (
        dict(learner_text=question + " 01:04"),
        dict(checkpoint={}),
        dict(checkpoint=dict(visual=dict(frame_ms=[1, 2, 3], find_frames=True))),
    ):
        _, _, searches = choose(rows, turn | overrides, [], lecture, {}, navigation=aliases)
        assert all(s.get("tool") != "event_search" for s in searches)


def test_a_single_page_ocr_match_does_not_mix_in_a_later_action():
    lecture = Lecture({})
    rows = lecture.rows
    rows[35] = line(35, "Now we see the greenhouse operating.")
    visual = dict(frame_ms=[], find_frames=True)
    question = "Which slide shows the greenhouse running?"
    turn = dict(learner_text=question, ordinal=1, anchor_ms=None, checkpoint=dict(visual=visual))
    hits = list(screen_search({177: "Greenhouse", 1110: "next"}, [question]))
    selected, _, searches = choose(rows, turn, [], lecture, {}, screen_hits=hits)
    assert select_frames(visual, selected, question, [], searches + hits, lecture, {}) == [177]
