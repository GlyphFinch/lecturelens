"""Map sections are selections within the published answer, never new course facts."""

import hashlib
import json

import pytest
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from test_course_tutor import lab as course_lab
from test_learning_plan import detail, focused, guided, plan, remember
from test_tutor import command, run

from lecturelens_agent.study.errors import StudyError
from lecturelens_real_eval.tutor.course_sections import sections
from lecturelens_real_eval.tutor.learning_contract import PlanInput

lab = course_lab


def test_independent_section_does_not_highlight_or_renumber_the_previous_sections_phrases():
    eid = "a" * 64
    source = dict(evidence_id=eid, quotes=["One.", "Two.", "Three."], quote_groups=[[0], [2], [1]])
    answer = f"## Earlier\nA [{eid}]\n\n## Later\nB [{eid}]\n\nC [{eid}]"
    first, second = sections("turn", answer, [source])
    assert first.sources == [dict(evidence_id=eid, quotes=["One."])]
    assert second.sources == [dict(evidence_id=eid, quotes=["Three.", "Two."], quote_groups=[[0], [1]])]
    assert len(source["quotes"]) == 3
    assert second.key == sections("turn", answer, [dict(evidence_id=eid)])[1].key


def install_map(lab):
    store, auth, _, _ = lab
    turn = run(lab, text="Please summarize this class")
    first, second = auth.rows[0], auth.rows[2]
    left, right = first["evidence_id"], second["evidence_id"]
    text = (
        f"## First\nOne [{left}]\n\n## Step\nOther [{right}]\n\n"
        f"Another line [{right}]\n\n## Step\nBoth [{left}][{right}]"
    )
    with store.connect() as conn:
        conn.execute(
            """UPDATE tutor_turn SET answer=%s,citations=%s,
                     checkpoint=jsonb_set(checkpoint,'{lesson_map}','true')
               WHERE turn_id=%s""",
            (text, Jsonb([first, second]), turn["turn_id"]),
        )
    return command(lab, "GET")["turns"][0]


def enroll(lab, turn, index, *, key=None):
    return plan(
        lab,
        "REMEMBER_SECTION",
        request_key=key or f"section-{index}",
        rating="Hard",
        reflection="I am unsure",
        turn_id=turn["turn_id"],
        section_id=turn["sections"][index]["section_id"],
    )


def test_each_section_and_entire_map_can_be_reviewed_independently(lab):
    store, auth, runtime, _ = lab
    turn = install_map(lab)
    ids = [entry["section_id"] for entry in turn["sections"]]
    assert len(set(ids)) == 3
    assert [entry["heading"] for entry in turn["sections"]] == ["First", "Step", "Step"]
    first = enroll(lab, turn, 1)
    assert enroll(lab, turn, 1)["replayed"]
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        enroll(lab, turn, 2, key="section-1")
    with pytest.raises(StudyError, match="LEARNING_ALREADY_SAVED"):
        enroll(lab, turn, 1, key="another")
    both = enroll(lab, turn, 2)
    full = remember(lab, turn_id=turn["turn_id"])
    listing = plan(lab, "LIST")
    assert listing["total"] == 3
    earliest = min((both, full), key=lambda item: item["due"])
    assert {m["evidence_id"]: m["topic_id"] for m in listing["review_marks"]} == {
        auth.rows[2]["evidence_id"]: first["topic_id"],
        auth.rows[0]["evidence_id"]: earliest["topic_id"],
    }
    item = detail(lab, first)["topic"]
    assert item["question"] == "Step" == item["origin"]["question"]
    assert item["origin"]["sources"] == [auth.rows[2]]
    assert "Both" not in item["origin"]["explanation"] and "Another line" in item["origin"]["explanation"]
    assert detail(lab, both)["topic"]["origin"]["sources"] == [auth.rows[0], auth.rows[2]]
    assert detail(lab, full)["topic"]["origin"]["explanation"] == turn["answer"]
    match = dict(turn_id=turn["turn_id"], section_id=ids[1])
    assert plan(lab, "FIND", **match)["saved"] == {"topic_id": first["topic_id"], "section_id": ids[1]}
    assert plan(lab, "FIND", turn_id=turn["turn_id"])["saved"]["topic_id"] == full["topic_id"]
    assert len(auth.requests) == 1
    auth.change = lambda reply: focused(
        reply,
        next_action=dict(kind="question", text="What will you test?"),
        observation=dict(field="student_reflection", quote="unsure", text="Start with one move."),
    )
    guided(lab, first)
    runtime.execute(store.candidates()[0])
    assert command(lab, "GET")["turns"][-1]["status"] == "completed"
    actual = auth.requests[-1]
    assert [line[-1] for line in actual["speech"]] == [auth.rows[2]["text"]]
    assert actual["learner_record"]["task"] == "Step"
    assert not any(s in json.dumps(actual) for s in ("Another line", "Both", auth.rows[0]["text"]))
    plan(lab, "FORGET", topic_id=first["topic_id"], expected_version=1, request_key="drop")
    assert enroll(lab, turn, 1)["replayed"]
    assert not plan(lab, "FIND", **match)["saved"]
    assert plan(lab, "LIST")["total"] == 2
    assert detail(lab, both)["topic"]["version"] == 1


def test_disallow_mismatched_map_foreign_key_and_unsupported_combinations(lab):
    turn = install_map(lab)
    key = turn["sections"][0]["section_id"]
    selection = dict(
        action="REMEMBER_SECTION", turn_id=turn["turn_id"], section_id=key, rating="Good", request_key="k"
    )
    for change in [
        {"turn_id": None, "attempt_id": "x"},
        {"section_id": None},
        {"section_id": "fake"},
        {"action": "REMEMBER"},
        {"section_title": "Student-supplied title"},
    ]:
        with pytest.raises(ValidationError):
            PlanInput(**(selection | change))
    with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
        command(lab, "PLAN", plan=selection | {"section_id": "a" * 64})
    topic = enroll(lab, turn, 0)
    with lab[0].connect() as conn:
        conn.execute("UPDATE tutor_turn SET answer=replace(answer,'One','Different')")
    with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
        detail(lab, topic)
    with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
        guided(lab, topic)
    assert not sections("another", turn["answer"], turn["citations"][:1])
    assert key != sections("another", turn["answer"], turn["citations"])[0].key
    assert len(lab[1].requests) == 1


def test_startup_migrates_the_original_unique_key_without_losing_topics_or_receipts(lab):
    store = lab[0]
    turn = install_map(lab)
    old = remember(lab, turn_id=turn["turn_id"])
    body = PlanInput(
        action="REMEMBER",
        request_key="enroll",
        turn_id=turn["turn_id"],
        rating="Again",
        reflection="I confuse directions",
    ).model_dump_json(exclude={"section_id"})
    with store.connect() as conn:
        assert (
            conn.execute("SELECT digest FROM tutor_plan_receipt").fetchone()["digest"]
            == hashlib.sha256(body.encode()).hexdigest()
        )
        conn.execute("ALTER TABLE tutor_topic ADD UNIQUE(turn_id)")
        conn.execute("ALTER TABLE tutor_topic DROP COLUMN section_title, DROP COLUMN section_id")
    store.initialize()
    store.initialize()
    assert remember(lab, turn_id=turn["turn_id"])["topic_id"] == old["topic_id"]
    assert detail(lab, old)["topic"]["observations"] == 1
    with pytest.raises(StudyError, match="LEARNING_ALREADY_SAVED"):
        plan(lab, "REMEMBER", turn_id=turn["turn_id"], rating="Good", request_key="new")
    assert not enroll(lab, turn, 0)["replayed"]
    assert len(lab[1].requests) == 1
