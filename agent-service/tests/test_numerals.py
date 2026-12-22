import json

import pytest
from test_course_tutor import line

from lecturelens_agent.study.errors import StudyError
from lecturelens_real_eval.tutor.coaching import COACHING_VERSION, checked_guidance
from lecturelens_real_eval.tutor.course_passages import lesson_data
from lecturelens_real_eval.tutor.course_reply import checked_text
from lecturelens_real_eval.tutor.numerals import conversions, transcription


@pytest.mark.parametrize(("base", "width", "name"), [(8, 3, "octal"), (16, 4, "hex")])
def test_grouping_preserves_digits_from_the_right_and_survives_a_leading_zero(base, width, name):
    for size in range(width, 33):
        bits = ("110100" * 6)[:size]
        first, second = conversions(f"Binary {bits} and 0b0{bits} to {name}", [])
        for working in (first, second):
            padded = "".join(working["groups"])
            assert padded.endswith(working["bits"]) and len(padded) - len(working["bits"]) < width
            assert all(len(group) == width for group in working["groups"])
            assert int(working["numeral"], base) == int(bits, 2)
            assert "".join(working["digits"]) == working["numeral"]
            assert working["base"] == base


def test_follow_up_uses_only_explicit_current_inputs_and_no_prior_model_digits():
    dialogue = [dict(question="二进制 111000 到十六进制", answer="0x777")]
    assert conversions("补零改为 0111000 呢？", dialogue) == [
        dict(bits="0111000", groups=["0011", "1000"], digits=["3", "8"], base=16, numeral="38")
    ]
    assert not conversions("刚才呢？", dialogue)


@pytest.mark.parametrize(
    "question",
    [
        "二进制 1001 到八进制还是十六进制？",
        "Binary 10.101101 to hex",
        "0110011",
        "Binary 0x101010 to hex",
        "二进制 1010 1100 转十六进制",
        "Hint: binary 111100 to hex",
    ],
)
def test_ambiguous_or_partial_numbers_and_hint_requests_get_no_computation(question):
    assert not conversions(question, [])


def test_working_is_separate_from_speech_and_never_supplied_for_self_checks_or_images():
    rows = [line(0, "Group the digits.")]
    turn = dict(ordinal=1, learner_text="Binary 111110 to hex", socratic=False)
    data = lesson_data(rows, turn, [], None, "full")
    assert data["arithmetic"][0]["numeral"] == "3e"
    assert data["speech"][0][-1] == "Group the digits."
    assert "arithmetic" not in lesson_data(rows, turn, [], None, "full", moments=[800])
    assert "arithmetic" not in lesson_data(rows, {**turn, "socratic": True}, [], None, "full")
    assert "arithmetic" not in lesson_data([], turn, [], None, "frames")


def test_work_check_locates_the_first_discrepancy_without_returning_a_solution():
    task = "二进制 1010010110 转十六进制"
    assert transcription(task, "1010 0101 10") == dict(written="1010 0101 10", first_mismatch_from_right=1)
    assert transcription(task, "0010 1000 0110") == dict(
        written="0010 1000 0110", first_mismatch_from_right=2
    )
    for work in ("10 1001 0110", "0010 1001 0110", "0xabc", "1 0 0"):
        assert transcription(task, work) is None
    assert transcription(task + " 和 11000101", "1010 0101 10") is None
    assert transcription(task, "1010 0101 10 or 10 1001 0110") is None


def test_repeated_operand_keeps_the_method_but_does_not_reinstate_a_wrong_answer_as_example():
    rows = [line(0, "Group from the right.")]
    eid = rows[0]["evidence_id"]
    previous = dict(
        learner_text="Binary 1110110 to hex",
        answer=f"```text\n0x16\n``` [{eid}]",
        cited=[eid],
    )
    turn = dict(ordinal=2, learner_text="Compare 1110110 and 01110110", socratic=False)
    data = lesson_data(rows, turn, [previous], None, "full")
    assert "dialogue_examples" not in data
    assert data["dialogue"][0]["calculation_conflict"]
    assert data["dialogue"][0]["answer"][0]["sources"] == [data["speech"][0][0]]
    assert "0x16" not in str(data) and "0x16" in previous["answer"]
    turn["checkpoint"] = {"messages": [{"content": json.dumps(data)}]}
    answer = "[[" + data["speech"][0][0] + "]]\n```text\n0x16\n```"
    with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
        checked_text(answer, rows, turn)
    checked_text(answer, rows, turn, protocol="passages-v9")
    checked_text(answer.replace("0x16", "0x076"), rows, turn)
    previous["answer"] = previous["answer"].replace("0x16", "0x76")
    assert lesson_data(rows, turn, [previous], None, "full")["dialogue_examples"]


def test_only_verified_work_can_supply_the_location_in_the_optional_hint():
    rows = [line(0, "Group from the right.")]
    record = dict(task="Binary 110010 to hex", selected_answer="I wrote 1100 10", answer_version=1)
    state = dict(coaching_version=COACHING_VERSION, guided=True, focus_field="selected_answer")
    turn = dict(ordinal=1, learner_text="Check my work", checkpoint=state)
    response = "[[question e101]]\n1100 10\nWhich positions did you use on the right?"
    result, _, _ = checked_guidance(response, rows, turn, record)
    assert "Group 1" in result["observation"]["text"]
    assert "0010" not in str(result)
    assert result["observation"]["answer_version"] == 1
    with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
        checked_guidance(response.replace("1100 10", "I wrote"), rows, turn, record)
    with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
        checked_guidance(response, rows, turn, {**record, "selected_answer": "11 0010"})
    state["coaching_version"] = 22
    with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
        checked_guidance(response, rows, turn, record)
