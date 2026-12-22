"""Opt-in course memory: real PG constraints and transactions, invented teaching examples."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from test_course_tutor import lab as course_lab
from test_tutor import command, run

from lecturelens_agent.study.errors import StudyError
from lecturelens_real_eval.tutor.coaching import (
    COACH,
    COACHING_VERSION,
    checked_guidance,
    coaching_request,
    step_digest,
)
from lecturelens_real_eval.tutor.contracts import Command
from lecturelens_real_eval.tutor.course import CourseTutor
from lecturelens_real_eval.tutor.course_context import TRANSCRIPT_BYTES, related_speech
from lecturelens_real_eval.tutor.course_frames import model_input
from lecturelens_real_eval.tutor.learning import can_find_related
from lecturelens_real_eval.tutor.learning_contract import PlanInput
from lecturelens_real_eval.tutor.light import LightTutorRuntime
from lecturelens_real_eval.tutor.light_retrieval import MAX_CONTEXT

lab = course_lab


def plan(lab, action, **fields):
    return command(lab, "PLAN", plan=dict(action=action, **fields))


def remember(lab, **fields):
    return plan(
        lab, "REMEMBER", request_key="enroll", rating="Again", reflection="I confuse directions", **fields
    )


def detail(lab, topic):
    return plan(lab, "GET", topic_id=topic["topic_id"])


def examples(lab, *, choice=False, mode="real"):
    store, auth, _, scope = lab
    q = {
        "question": "Which side moves?",
        "evidence_ids": [auth.rows[8]["evidence_id"], auth.rows[10]["evidence_id"]],
        "answer": "PRIVATE_ANSWER",
        "rubric": "PRIVATE_RUBRIC",
        "answer_points": ["PRIVATE_KEY"],
    }
    payload = {"questions": [q], "citations": [auth.rows[8], auth.rows[10], auth.rows[40]]}
    result = None
    if choice:
        q.update(
            kind="choice",
            options=[dict(id="a", text="left"), dict(id="b", text="right")],
            correct_option_id="b",
        )
        result = Jsonb(dict(is_correct=False, correct_option_id="b", citations=[auth.rows[8]]))
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO study_session(session_id,owner_id,course_id,revision) VALUES ('s',%s,%s,1)",
            (scope["owner_id"], scope["course_id"]),
        )
        conn.execute(
            """INSERT INTO study_run(run_id,session_id,request_key,goal,status,model_mode)
                        VALUES ('r','s','start','moving','succeeded',%s)""",
            (mode,),
        )
        conn.execute(
            "INSERT INTO study_artifact(artifact_id,run_id,call_id,content) VALUES ('art','r','call',%s)",
            (Jsonb(payload),),
        )
        for version, text in enumerate(["I think left changes", "UNSELECTED_ANSWER"], 1):
            conn.execute(
                """INSERT INTO study_attempt(attempt_id,artifact_id,question_index,version,request_key,
                                 answer_text,selected_option_id,choice_result)
                          VALUES (%s,'art',0,%s,%s,%s,%s,%s)""",
                (f"answer{version}", version, str(version), text, "a" if choice else None, result),
            )


def test_explicit_topic_survives_restart_and_correction_is_not_a_second_review(lab):
    store, auth, runtime, scope = lab
    turn = run(lab)
    assert plan(lab, "LIST")["total"] == 0
    saved = remember(lab, turn_id=turn["turn_id"])
    assert remember(lab, turn_id=turn["turn_id"])["replayed"]
    with pytest.raises(StudyError, match="LEARNING_ALREADY_SAVED"):
        plan(lab, "REMEMBER", turn_id=turn["turn_id"], rating="Good", request_key="other")
    fresh = (store, auth, CourseTutor(store, auth), scope)
    first = detail(fresh, saved)
    entry = first["topic"]
    assert entry["observations"] == 1 and entry["recommended"] == "explain"
    assert entry["origin"]["question"] == turn["learner_text"]
    assert entry["due"] > entry["last_reviewed_at"]
    updated = plan(
        fresh,
        "CORRECT",
        topic_id=entry["topic_id"],
        expected_version=1,
        request_key="change",
        rating="Easy",
        reflection="I had read it backwards",
    )
    second = detail(lab, saved)
    assert updated["due"] > saved["due"] and updated["version"] == 2
    assert len(second["history"]) == 1 and "confuse" not in str(second)
    assert second["history"][0]["observed_at"] == first["history"][0]["observed_at"]
    assert second["topic"]["recommended"] == "vary"
    with store.connect() as conn:
        conn.execute("UPDATE tutor_topic SET due=clock_timestamp()-interval '1 day'")
    listing = plan(lab, "LIST")
    assert listing["ready"] == 1 and listing["topics"][0]["recommended"] == "recall"
    current = plan(
        fresh, "REVIEW", topic_id=entry["topic_id"], expected_version=2, request_key="next", rating="Hard"
    )
    assert current["version"] == 3 and len(detail(lab, saved)["history"]) == 2
    assert len(auth.requests) == 1


def test_forget_leaves_no_replayable_profile_or_resurrecting_receipts(lab):
    store, auth, _, _ = lab
    examples(lab)
    topic = remember(lab, attempt_id="answer1")
    drop = dict(topic_id=topic["topic_id"], expected_version=1, request_key="forget")
    plan(lab, "FORGET", **drop)
    assert plan(lab, "FORGET", **drop)["replayed"]
    assert remember(lab, attempt_id="answer1")["replayed"] and not plan(lab, "LIST")["total"]
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        remember(lab, attempt_id="answer2")
    with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
        detail(lab, topic)
    with store.connect() as conn:
        assert not conn.execute("SELECT * FROM tutor_reflection").fetchall()
        assert "confuse" not in str(conn.execute("SELECT * FROM tutor_plan_receipt").fetchall())
        assert conn.execute("SELECT count(*) AS n FROM study_attempt").fetchone()["n"] == 2
    assert not auth.requests


def test_racing_reviews_cannot_double_advance(lab):
    examples(lab)
    topic = remember(lab, attempt_id="answer1")

    def review(k):
        try:
            return plan(
                lab, "REVIEW", topic_id=topic["topic_id"], expected_version=1, request_key=k, rating="Good"
            )["version"]
        except StudyError as e:
            return e.code

    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(review, ["a", "b"])) == {2, "LEARNING_VERSION_CONFLICT"}
    assert detail(lab, topic)["topic"]["observations"] == 2


def test_scheduled_recall_uses_the_previous_due_date_even_across_corrections(lab):
    store, auth, runtime, _ = lab
    examples(lab)
    topic = remember(lab, attempt_id="answer1")
    tid = topic["topic_id"]
    first = detail(lab, topic)
    assert first["topic"]["last_scheduled"] is None
    assert first["history"][0]["scheduled_for"] is None

    def record(action, version, rating):
        return plan(
            lab,
            action,
            request_key=f"v{version}",
            topic_id=tid,
            expected_version=version,
            rating=rating,
            reflection=f"thought-{version}",
        )

    record("REVIEW", 1, "Good")
    early = detail(lab, topic)
    assert not early["topic"]["last_scheduled"] and early["topic"]["scheduled_count"] == 0
    assert not early["topic"]["recalled_after_gap"] and plan(lab, "LIST")["recalled_after_gap"] == 0
    assert early["history"][0]["scheduled_for"] == first["topic"]["due"]
    # Simulate the previous due boundary having elapsed in the isolated test database.
    with store.connect() as conn:
        conn.execute(
            """UPDATE tutor_reflection SET scheduler=jsonb_set(scheduler,'{due}',
               to_jsonb((clock_timestamp() - interval '1 second')::text)) WHERE version=2"""
        )
    record("REVIEW", 2, "Hard")
    late = detail(lab, topic)["topic"]
    assert late["last_scheduled"] and late["previous_rating"] == "Good"
    assert (late["scheduled_count"], late["scheduled_recalled"]) == (1, 0)
    changed = record("CORRECT", 3, "Easy")
    corrected = detail(lab, topic)
    assert corrected["topic"]["observations"] == 3
    assert corrected["topic"]["previous_rating"] == "Good"
    assert corrected["topic"]["scheduled_count"] == corrected["topic"]["scheduled_recalled"] == 1
    assert corrected["topic"]["recalled_after_gap"] and plan(lab, "LIST")["recalled_after_gap"] == 1
    assert "thought-2" not in str(corrected)
    auth.change = lambda result: focused(result, next_action=dict(kind="question", text="Which side?"))
    guided(lab, changed)
    runtime.execute(store.candidates()[0])
    wire = auth.requests[-1]
    history = wire["learner_record"]["self_rating_history"]
    assert history["recalled_after_gap"]
    assert history["scheduled_count"] == history["scheduled_recalled"] == 1
    assert history["previous_rating"] == "Good" and history["last_scheduled"] is True
    assert wire["learner_record"]["student_reflection"] == "thought-3"
    for hidden in ("thought-1", "thought-2", "confuse directions", "UNSELECTED", "PRIVATE_", "observed_at"):
        assert hidden not in str(wire)
    record("REVIEW", 4, "Good")
    assert plan(lab, "LIST")["recalled_after_gap"] == 1
    record("REVIEW", 5, "Again")
    record("REVIEW", 6, "Easy")
    early = detail(lab, topic)["topic"]
    assert early["scheduled_recalled"] == 1 and not early["recalled_after_gap"]
    assert plan(lab, "LIST")["recalled_after_gap"] == 0


def test_a_missed_selected_choice_stays_in_focus_after_correcting_the_initial_self_rating(lab):
    from lecturelens_real_eval.tutor.learning_contract import AgendaRequest

    store, auth, runtime, scope = lab
    examples(lab, choice=True)
    topic = remember(lab, attempt_id="answer1")
    tid = topic["topic_id"]
    plan(lab, "CORRECT", request_key="correct", topic_id=tid, expected_version=1, rating="Easy")
    with store.connect() as conn:
        conn.execute("CREATE TABLE evidence_index(owner_id bigint,course_id text,state text)")
    request = AgendaRequest(owner_id=scope["owner_id"], courses={"demo": 1})
    focused_list = plan(lab, "LIST_HELP")
    assert runtime.agenda(request)["items"][0]["needs_help"] == focused_list["needs_help"] == 1
    assert focused_list["topics"][0]["needs_help"] and focused_list["topics"][0]["recommended"] == "explain"
    assert focused_list["topics"][0]["answer_version"] == 1
    assert not any(x in str(focused_list) for x in ["PRIVATE_", "correct_option_id", "UNSELECTED"])
    plan(lab, "REVIEW", request_key="review", topic_id=tid, expected_version=2, rating="Good")
    assert runtime.agenda(request)["items"][0]["needs_help"] == 0
    assert not plan(lab, "LIST_HELP")["topics"]
    item = plan(lab, "LIST")["topics"][0]
    assert not item["recalled_after_gap"] and item["choice_correct"] is False
    assert not auth.requests


def test_focus_on_difficult_items_filters_before_paging_without_extra_writes(lab, monkeypatch):
    from lecturelens_real_eval.tutor import learning

    store, auth, _, scope = lab
    examples(lab)
    monkeypatch.setattr(learning, "PAGE", 1)
    difficult = remember(lab, attempt_id="answer1")
    other = plan(lab, "REMEMBER", request_key="other", attempt_id="answer2", rating="Good")
    with store.connect() as conn:
        conn.execute(
            "UPDATE tutor_topic SET due=now()-interval '1 hour' WHERE topic_id=%s", (other["topic_id"],)
        )
    first = plan(lab, "LIST")
    assert first["review_marks"] == [
        {
            "topic_id": other["topic_id"],
            "due_now": True,
            "source_type": "SUBTITLE",
            "start_ms": auth.rows[8]["start_ms"],
            "end_ms": auth.rows[8]["end_ms"],
            "evidence_id": auth.rows[8]["evidence_id"],
        }
    ]
    assert first["topics"][0]["topic_id"] == other["topic_id"] and first["more"]
    assert first["next_due"] == difficult["due"]
    selected = plan(lab, "LIST_HELP")
    assert selected["total"] == 2 and selected["needs_help"] == 1 and selected["ready"] == 1
    assert [t["topic_id"] for t in selected["topics"]] == [difficult["topic_id"]]
    assert not selected["more"] and not plan(lab, "LIST_HELP", after=1)["topics"]
    assert "confuse directions" not in str(selected)
    with pytest.raises(ValidationError):
        PlanInput(action="LIST_HELP", request_key="x", reflection="y")
    plan(lab, "CORRECT", request_key="fix", topic_id=difficult["topic_id"], expected_version=1, rating="Good")
    assert not plan(lab, "LIST_HELP")["topics"]
    assert not auth.requests


def test_markers_are_scoped_to_live_sources_across_pages_without_exposing_review_notes(lab, monkeypatch):
    from lecturelens_real_eval.tutor import learning

    store, auth, runtime, scope = lab
    examples(lab)
    monkeypatch.setattr(learning, "PAGE", 1)
    auth.lesson_text = "[[e101]]\nBegin with the original."
    turn = run(lab)
    question = remember(lab, turn_id=turn["turn_id"])
    practice = plan(
        lab, "REMEMBER", request_key="next", attempt_id="answer1", rating="Hard", reflection="My work"
    )
    first = plan(lab, "LIST")
    marks = first["review_marks"]
    assert len(first["topics"]) == 1 and len(marks) == 2
    assert marks == plan(lab, "LIST", after=1)["review_marks"]
    assert {item["evidence_id"] for item in marks} == {
        turn["citations"][0]["evidence_id"],
        auth.rows[8]["evidence_id"],
    }
    assert all(not item["due_now"] for item in marks)
    assert not any(k in str(marks) for k in ("My work", "left changes", "PRIVATE", "directions"))
    for replacement in (dict(owner_id=12345678), dict(course_id="elsewhere"), dict(revision=4321)):
        with store.connect() as conn:
            assert not learning.review_marks(
                conn, {**scope, **replacement, "experiment": store.experiment}, first["now"]
            )
    plan(lab, "CORRECT", topic_id=question["topic_id"], expected_version=1, rating="Good", request_key="fix")
    assert [m["topic_id"] for m in plan(lab, "LIST")["review_marks"]] == [practice["topic_id"]]
    plan(lab, "FORGET", topic_id=practice["topic_id"], expected_version=1, request_key="forget")
    assert not plan(lab, "LIST")["review_marks"]
    assert len(auth.requests) == 1


def test_unsupported_scopes_and_simulated_study_cannot_seed_a_profile(lab):
    store, auth, runtime, scope = lab
    examples(lab, mode="mock")
    with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
        remember(lab, attempt_id="answer1")
    with pytest.raises(StudyError, match="LEARNING_DISABLED"):
        LightTutorRuntime(store, auth).command(Command(**scope, operation="PLAN", plan={"action": "LIST"}))
    with pytest.raises(ValidationError):
        PlanInput(action="REMEMBER", attempt_id="x", turn_id="y", rating="Good", request_key="x")
    with pytest.raises(ValidationError):
        Command(
            **scope,
            operation="TURN",
            client_turn_id="r",
            text="Help",
            guided=dict(topic_id="x", expected_version=1),
            frame_ms=[0],
        )
    assert not auth.requests


@pytest.mark.parametrize("field,value", [("course_id", "other"), ("revision", 2), ("owner_id", 90)])
def test_origin_and_plan_are_isolated_even_if_ids_are_known(lab, field, value):
    store, auth, runtime, scope = lab
    examples(lab)
    selected = remember(lab, attempt_id="answer1")
    turn = run(lab)
    # The authority permits the second course; the PG projection must independently reject the old IDs.
    other = {**scope, field: value}
    auth.scope[field] = value
    foreign = (store, auth, runtime, other)
    assert not plan(foreign, "LIST")["total"]
    with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
        detail(foreign, selected)
    for item in [dict(attempt_id="answer2"), dict(turn_id=turn["turn_id"])]:
        with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
            remember(foreign, **item)


def focused(result, *, next_action, observation=None):
    ref = result.pop("steps")[0]["support"][0]["ref"]
    focus = observation or dict(field="selected_answer", quote="left changes", text="Check the direction.")
    result.update(
        sources=[ref],
        field=focus["field"],
        quote=focus["quote"],
        observation=focus["text"],
        next_action=next_action["kind"],
        instruction=next_action["text"],
    )


def guided(lab, topic, client="coach", **selection):
    return command(
        lab,
        "TURN",
        text="Help me decide the next step.",
        client_turn_id=client,
        guided=dict(topic_id=topic["topic_id"], expected_version=topic["version"], **selection),
    )


def test_related_note_locates_a_new_method_locally_and_preserves_the_original_links(lab):
    store, auth, runtime, _ = lab
    examples(lab, choice=True)
    auth.rows[3]["text"] = "Read the directions from the origin."
    topic = remember(lab, attempt_id="answer1")
    assert detail(lab, topic)["topic"]["supports_related"]
    auth.change = lambda result: focused(
        result,
        observation=dict(field="student_reflection", quote="confuse directions", text="Check your note."),
        next_action=dict(kind="question", text="Which point did you start at?"),
    )
    guided(lab, topic, focus="reflection")
    runtime.execute(store.candidates()[0])
    assert "TUTOR_TIMELINE" not in auth.actions
    assert [row[1] for row in auth.requests[-1]["speech"]] == [8000, 10000]
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        guided(lab, topic, focus="related")
    guided(lab, topic, "extend", focus="related")
    assert guided(lab, topic, "extend", focus="related")["replayed"]
    runtime.execute(store.candidates()[0])
    turn = command(lab, "GET")["turns"][-1]
    assert turn["status"] == "completed" and turn["guided"]["focus"] == "related"
    request = auth.requests[-1]
    assert request["dialogue"] == [] and request["focus_field"] == "student_reflection"
    assert "task" not in request["learner_record"] and "options" not in request["learner_record"]
    assert request["learner_record"]["student_reflection"] == "I confuse directions"
    assert {3000, 8000, 10000} <= {row[1] for row in request["speech"]}
    assert turn["citations"][0]["start_ms"] == request["speech"][0][1]
    assert "TUTOR_SEARCH" not in auth.actions and auth.actions.count("TUTOR_TIMELINE") == 3
    assert not request["derived"]
    assert {r["focus"] for r in detail(lab, topic)["history"][0]["guidance"]} == {"related", "reflection"}
    for key in (
        "selected_answer",
        "selected_option",
        "answer_version",
        "PRIVATE_",
        "left changes",
        "UNSELECTED",
    ):
        assert key not in str(request)
    with store.connect() as conn:
        _, stored = store.rows(conn, turn["turn_id"])
        searches = stored["checkpoint"]["searches"]
        assert "confuse" not in str(searches)
        assert searches[1]["tool"] == "related_speech"
        assert auth.rows[3]["evidence_id"] in searches[1]["evidence_ids"]


def test_related_material_only_adds_complete_speech_windows_and_never_replaces_a_missing_link(lab):
    _, auth, _, _ = lab
    rows = auth.rows
    for row in rows:
        row["text"] = "Another topic" if row["start_ms"] % 2000 else "Neighbors"
    original = [rows[-1]["evidence_id"]]
    hint = {rows[29]["evidence_id"]: {"名称"}}
    result = related_speech(rows, hint, original, "名称", "Neighbors", 1)
    assert rows[29] in result and rows[-1] in result and len(result) <= 1 + MAX_CONTEXT
    assert "名称" not in str(result)
    rows[-1]["text"] = "x" * TRANSCRIPT_BYTES
    assert related_speech(rows, hint, original, "名称", "Neighbors", 1) == [rows[-1]]
    with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
        related_speech(rows[:-1], hint, original, "名称", "Neighbors", 1)
    for medium in ("FRAME", "OCR", "SUBTITLE_TRANSLATION"):
        assert not can_find_related({"sources": [rows[0], {"source_type": medium}]}, "note")


@pytest.mark.parametrize("change", ["CORRECT", "FORGET", "transcript"])
def test_related_note_rechecks_permission_and_content_before_dispatch(lab, monkeypatch, change):
    store, auth, runtime, _ = lab
    examples(lab)
    topic = remember(lab, attempt_id="answer1")
    guided(lab, topic, focus="related")
    before = runtime.before_dispatch

    def intervene(session, state):
        if change == "transcript":
            auth.rows[0] = {**auth.rows[0], "text": "Another version"}
        else:
            fields = {"rating": "Good", "reflection": "Withdrawn"} if change == "CORRECT" else {}
            plan(lab, change, topic_id=topic["topic_id"], expected_version=1, request_key="change", **fields)
        return before(session, state)

    monkeypatch.setattr(runtime, "before_dispatch", intervene)
    runtime.execute(store.candidates()[0])
    assert not auth.requests
    if change == "transcript":
        # Version drift invalidates the whole conversation, including reads.
        with pytest.raises(StudyError, match="TUTOR_SESSION_STALE"):
            command(lab, "GET")
        with store.connect() as conn:
            turn = conn.execute(
                "SELECT status,error_code,model_calls FROM tutor_turn WHERE session_id=%s",
                (lab[3]["session_id"],),
            ).fetchone()
        assert turn == dict(status="failed", error_code="COURSE_UNAVAILABLE_OR_CHANGED", model_calls=0)
    else:
        assert command(lab, "GET")["turns"][-1]["status"] == "failed"


def test_reflection_only_excludes_attempt_and_the_other_discussion_even_at_the_same_version(lab):
    store, auth, runtime, _ = lab
    examples(lab, choice=True)
    topic = remember(lab, attempt_id="answer1")
    assert detail(lab, topic)["topic"]["supports_reflection_focus"]
    auth.change = lambda result: focused(result, next_action=dict(kind="question", text="Old question?"))
    guided(lab, topic)
    runtime.execute(store.candidates()[0])
    assert command(lab, "GET")["turns"][0]["status"] == "completed"
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        guided(lab, topic, focus="reflection")
    auth.change = lambda result: focused(
        result,
        observation=dict(field="student_reflection", quote="confuse directions", text="Check your note."),
        next_action=dict(kind="question", text="Which way?"),
    )
    guided(lab, topic, "note", focus="reflection")
    assert guided(lab, topic, "note", focus="reflection")["replayed"]
    runtime.execute(store.candidates()[0])
    turn = command(lab, "GET")["turns"][-1]
    assert turn["status"] == "completed" and turn["guided"]["focus"] == "reflection"
    assert turn["observation"]["answer_version"] is None
    request = auth.requests[-1]
    assert request["dialogue"] == [] and request["focus_field"] == "student_reflection"
    assert request["learner_record"]["options"] == [dict(id="a", text="left"), dict(id="b", text="right")]
    assert request["learner_record"]["student_reflection"] == "I confuse directions"
    for sensitive in (
        "Old question?",
        "selected_answer",
        "selected_option",
        "answer_version",
        "I think left changes",
        "UNSELECTED_ANSWER",
        "correct_option_id",
        "choice_correct",
        "PRIVATE_",
    ):
        assert sensitive not in str(request)
    auth.change = lambda result: focused(
        result,
        observation=dict(field="learner_question", quote="decide", text="Check that step."),
        next_action=dict(kind="question", text="Where is the boundary?"),
    )
    guided(lab, topic, "reply", focus="reflection")
    runtime.execute(store.candidates()[0])
    [previous] = auth.requests[-1]["dialogue"]
    assert previous["next_step"] == "Which way?"
    assert "Old question?" not in str(auth.requests[-1]) and "left changes" not in str(auth.requests[-1])
    transcript = command(lab, "GET")
    first, _, last = transcript["turns"]
    sid = transcript["session"]["session_id"]
    assert detail(lab, topic)["history"][0]["guidance"] == [
        dict(focus="reflection", session_id=sid, turn_id=last["turn_id"]),
        dict(focus=None, session_id=sid, turn_id=first["turn_id"]),
    ]
    assert "guidance" not in plan(lab, "LIST")["topics"][0]
    assert "guidance" not in auth.requests[-1]["learner_record"]


def test_correction_paging_and_inactive_sessions_do_not_redirect_earlier_coaching(lab):
    store, auth, runtime, _ = lab
    examples(lab)
    topic = remember(lab, attempt_id="answer1")
    auth.change = lambda result: focused(result, next_action=dict(kind="question", text="Which line?"))
    guided(lab, topic)
    runtime.execute(store.candidates()[0])
    original = command(lab, "GET")["turns"][-1]
    auth.change = lambda result: result.clear()
    guided(lab, topic, "invalid")
    runtime.execute(store.candidates()[0])
    assert command(lab, "GET")["turns"][-1]["status"] == "failed"
    target = dict(topic_id=topic["topic_id"], rating="Hard", reflection="I confuse directions")
    plan(lab, "REVIEW", expected_version=1, request_key="second", **target)
    plan(lab, "CORRECT", expected_version=2, request_key="fix", **target)
    now, before = detail(lab, topic)["history"]
    assert now["version"] == 3 and "guidance" not in now
    assert before["guidance"][0]["turn_id"] == original["turn_id"]
    assert plan(lab, "GET", topic_id=topic["topic_id"], after=1)["history"] == [before]
    assert len(auth.requests) == 2
    with store.connect() as conn:
        conn.execute("UPDATE tutor_session SET status='stale'")
    assert all("guidance" not in item for item in detail(lab, topic)["history"])


def test_comparison_is_a_distinct_consent_for_two_consecutive_visible_notes_only(lab):
    store, auth, runtime, _ = lab
    examples(lab, choice=True)
    first = remember(lab, attempt_id="answer1")
    tid = first["topic_id"]
    assert not detail(lab, first)["topic"].get("supports_comparison")
    with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
        guided(lab, first, focus="comparison")
    plan(lab, "REMEMBER", request_key="elsewhere", rating="Again", reflection="OUTSIDE", attempt_id="answer2")

    def write(action, version, rating, note):
        return plan(
            lab,
            action,
            topic_id=tid,
            expected_version=version,
            request_key=str(version),
            rating=rating,
            reflection=note,
        )

    write("REVIEW", 1, "Hard", "I struggle with right")
    before = write("REVIEW", 2, "Easy", "OVERWRITTEN")
    now = write("CORRECT", 3, "Good", "I can read the diagram")
    assert detail(lab, now)["topic"]["supports_comparison"]
    with pytest.raises(StudyError, match="LEARNING_VERSION_CONFLICT"):
        guided(lab, before, focus="comparison")
    auth.change = lambda result: focused(
        result,
        observation=dict(
            field="student_reflection",
            quote="read the diagram",
            text="「struggle with right」 was about direction; your new note is about reading the diagram.",
        ),
        next_action=dict(kind="question", text="Which direction?"),
    )
    guided(lab, now, focus="comparison")
    assert guided(lab, now, focus="comparison")["replayed"]
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        guided(lab, now, focus="reflection")
    runtime.execute(store.candidates()[0])
    [turn] = command(lab, "GET")["turns"]
    assert turn["status"] == "completed" and turn["guided"]["focus"] == "comparison"
    assert "struggle with right" in turn["observation"]["text"]
    assert turn["observation"]["answer_version"] is None
    assert detail(lab, now)["history"][0]["guidance"][0]["focus"] == "comparison"
    [request] = auth.requests
    record = request["learner_record"]
    assert record["previous_review"] == dict(rating="Hard", reflection="I struggle with right")
    assert (
        record["student_reflection"] == "I can read the diagram" and record["current_self_rating"] == "Good"
    )
    assert request["dialogue"] == [] and request["focus_field"] == "student_reflection"
    for excluded in (
        "I confuse directions",
        "OVERWRITTEN",
        "OUTSIDE",
        "selected_answer",
        "selected_option",
        "I think left changes",
        "UNSELECTED_ANSWER",
        "correct_option_id",
        "PRIVATE_",
    ):
        assert excluded not in str(request)
    auth.change = lambda result: focused(
        result,
        observation=dict(field="student_reflection", quote="read the diagram", text="Trace a row."),
        next_action=dict(kind="question", text="Which direction?"),
    )
    guided(lab, now, "just-one", focus="reflection")
    runtime.execute(store.candidates()[0])
    assert (
        auth.requests[-1]["dialogue"] == [] and "previous_review" not in auth.requests[-1]["learner_record"]
    )
    blank = write("REVIEW", 4, "Hard", "  ")
    latest = write("REVIEW", 5, "Hard", "I tried again")
    assert not detail(lab, latest)["topic"].get("supports_comparison")
    with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
        guided(lab, latest, "blank-between", focus="comparison")
    with pytest.raises(StudyError, match="LEARNING_VERSION_CONFLICT"):
        guided(lab, blank, "stale", focus="comparison")
    assert len(auth.requests) == 2


@pytest.mark.parametrize("focus", ["reflection", "related"])
def test_empty_or_corrected_reflection_never_turns_into_answer_coaching(lab, focus):
    _, auth, _, _ = lab
    examples(lab)
    topic = remember(lab, attempt_id="answer1")
    new = plan(
        lab,
        "CORRECT",
        topic_id=topic["topic_id"],
        expected_version=1,
        rating="Good",
        reflection=" ",
        request_key="withdraw",
    )
    with pytest.raises(StudyError, match="LEARNING_VERSION_CONFLICT"):
        guided(lab, topic, focus=focus)
    with pytest.raises(StudyError, match="LEARNING_SOURCE_UNAVAILABLE"):
        guided(lab, new, focus=focus)
    assert command(lab, "GET")["turns"] == [] and not auth.requests


@pytest.mark.parametrize(
    "action",
    [
        dict(kind="replay", text="Watch the first move."),
        dict(kind="question", text="Which index did you change?"),
        dict(kind="practice", text="Change the inputs and predict the remaining side."),
    ],
)
def test_model_action_selects_the_next_tool_while_only_the_chosen_attempt_reaches_coaching(lab, action):
    store, auth, runtime, scope = lab
    examples(lab, choice=True)
    run(lab, "unrelated", "UNRELATED_PROMPT")
    topic = remember(lab, attempt_id="answer1")
    info = detail(lab, topic)["topic"]
    assert info["choice_correct"] is False and info["origin"]["answer_text"] == "I think left changes"
    auth.change = lambda result: focused(result, next_action=action)
    guided(lab, topic)
    assert guided(lab, topic)["replayed"]
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        command(lab, "TURN", text="Help me decide the next step.", client_turn_id="coach")
    runtime.execute(store.candidates()[0])
    turn = command(lab, "GET")["turns"][-1]
    assert turn["status"] == "completed" and turn["coverage"] == "plan"
    assert turn["next_action"]["kind"] == action["kind"]
    assert turn["method_links"] and turn["answer"] == "Check the direction."
    assert turn["citations"][0]["quotes"] == []
    assert turn["observation"]["quote"] == "left changes" and turn["observation"]["answer_version"] == 1
    if action["kind"] == "replay":
        assert turn["next_action"]["evidence_id"] == auth.rows[8]["evidence_id"]
    request = auth.requests[-1]
    assert request["dialogue"] == [] and len(request["speech"]) == 2
    assert request["learner_record"]["selected_answer"] == "I think left changes"
    assert request["learner_record"]["student_reflection"] == "I confuse directions"
    assert "choice_correct" not in str(request)
    for forbidden in (
        "PRIVATE_",
        "UNSELECTED_ANSWER",
        "correct_option_id",
        "UNRELATED_PROMPT",
    ):
        assert forbidden not in str(request) and forbidden not in str(info)
    with store.connect() as conn:
        saved = conn.execute("SELECT checkpoint FROM tutor_turn WHERE client_turn_id='coach'").fetchone()[
            "checkpoint"
        ]
    assert "I think left" not in str(saved) and "I confuse directions" not in str(saved)
    auth.change = None
    run(lab, "open", "Back to ordinary speech?")
    assert "learner_record" not in auth.requests[-1]
    assert "Help me decide" not in str(auth.requests[-1])


@pytest.mark.parametrize("phase", ["before", "during"])
def test_withdrawn_topic_stops_generation_or_publication_and_keeps_the_real_debit(lab, phase):
    store, auth, runtime, scope = lab
    examples(lab)
    topic = remember(lab, attempt_id="answer1")
    guided(lab, topic)

    def withdraw():
        plan(lab, "FORGET", request_key="withdraw", topic_id=topic["topic_id"], expected_version=1)

    def receive(result):
        focused(result, next_action=dict(kind="question", text="Which side?"))
        withdraw()

    if phase == "before":
        withdraw()
    else:
        auth.change = receive
    runtime.execute(store.candidates()[0])
    turn = command(lab, "GET")["turns"][-1]
    assert turn["status"] == "failed" and turn["error_code"] == "LEARNING_SOURCE_UNAVAILABLE"
    assert not turn["answer"] and not turn["next_action"] and not turn["citations"]
    assert len(auth.requests) == int(phase == "during")
    with store.connect() as conn:
        charges = conn.execute("SELECT * FROM tutor_personal_call").fetchall()
        assert len(charges) == len(auth.requests) and all(c["received_at"] for c in charges)


def test_plan_snapshot_cannot_be_reused_after_correction_or_in_an_ordinary_turn(lab):
    store, auth, runtime, scope = lab
    topic = remember(lab, turn_id=run(lab)["turn_id"])
    plan(
        lab,
        "CORRECT",
        request_key="correction",
        rating="Good",
        expected_version=1,
        topic_id=topic["topic_id"],
    )
    with pytest.raises(StudyError, match="LEARNING_VERSION_CONFLICT"):
        guided(lab, topic)
    auth.change = lambda result: result.update(next_action=dict(kind="practice", text="Hidden request"))
    assert run(lab, "request")["error_code"] == "TUTOR_PROTOCOL_FAILURE"


def test_course_tombstone_hides_then_purges_topic_history(lab):
    store, auth, runtime, scope = lab
    topic = remember(lab, turn_id=run(lab)["turn_id"])
    with store.connect() as conn:
        conn.execute("CREATE TABLE evidence_index(owner_id bigint,course_id text,state text)")
        conn.execute("INSERT INTO evidence_index VALUES(34,'demo','DELETED')")
    with pytest.raises(StudyError, match="COURSE_UNAVAILABLE_OR_CHANGED"):
        detail(lab, topic)
    store.purge_deleted()
    with store.connect() as conn:
        for table in ["tutor_topic", "tutor_reflection", "tutor_plan_receipt"]:
            assert not conn.execute(f"SELECT * FROM {table}").fetchall()
        assert conn.execute("SELECT count(*) AS n FROM tutor_personal_call").fetchone()["n"] == 1


def test_guidance_can_do_diagnostic_followups_without_crossing_a_version_or_attempt(lab):
    store, auth, runtime, scope = lab
    store.daily_calls = 4
    examples(lab)
    first = remember(lab, attempt_id="answer1")
    other = plan(lab, "REMEMBER", request_key="second", rating="Easy", attempt_id="answer2")
    auth.change = lambda result: focused(result, next_action=dict(kind="question", text="Which side?"))

    def ask(topic, name):
        sent = len(auth.requests)
        guided(lab, topic, name)
        runtime.execute(store.candidates()[0])
        assert len(auth.requests) == sent + 1
        return auth.requests[-1]

    assert not ask(first, "one")["dialogue"]
    assert not ask(other, "two")["dialogue"]
    auth.change = lambda result: focused(
        result,
        observation=dict(field="learner_question", quote="next step", text="The first move is clear."),
        next_action=dict(kind="question", text="Which one remains?"),
    )
    request = ask(first, "three")
    assert command(lab, "GET")["turns"][-1]["status"] == "completed"
    assert "selected_answer" not in str(request) and "student_reflection" not in str(request)
    auth.change = lambda result: focused(result, next_action=dict(kind="question", text="Which side?"))
    assert len(request["dialogue"]) == 1 and request["dialogue"][0]["next_step"] == "Which side?"
    assert request["dialogue"][0]["activity"] == "question"
    assert "answer" not in request["dialogue"][0] and "Check the direction." not in str(request)
    assert "active problem" in request["response_instructions"]
    assert list(request)[-1] == "learner_question"
    assert "UNSELECTED_ANSWER" not in str(request)
    revised = plan(
        lab, "REVIEW", request_key="better", topic_id=first["topic_id"], expected_version=1, rating="Good"
    )
    assert not ask(revised, "four")["dialogue"]
    listing = plan(lab, "LIST")
    assert listing["total"] == 2 and listing["needs_help"] == 0
    assert listing["topics"][0]["question"] == "Which side moves?"
    assert "UNSELECTED_ANSWER" not in str(listing)
    assert "I confuse directions" not in str(listing)


def test_method_frame_precedes_the_current_problem_and_never_supersedes_the_learners_reply():
    step = "现在改成从右往左移动。第一步在哪？"
    current = "我觉得还是左边，不对吗？"
    data = dict(
        dialogue=[],
        learner_question=current,
        socratic=False,
        observed_ms=[42],
        speech=[["e201", 500, 1500, "Compare the sides."]],
        derived=[["TRANSLATION", "e202", 500, 1500, "Translation"]],
    )
    system, task = coaching_request(
        dict(role="system", content="coach"),
        data,
        dict(task="Original question", selected_answer="OLD_ATTEMPT", student_reflection="OLD_NOTE"),
        [dict(next_step=step, activity="question")],
        dict(coaching_version=COACHING_VERSION),
    )
    parts = [{"type": "text", "text": "frame_ms=42"}, {"type": "image_url", "image_url": {"url": "url"}}]
    payload, image_bytes = model_input(
        [system, dict(role="user", content=json.dumps(task))], parts, method_images=True
    )
    assert image_bytes == len("url")
    content = json.loads(payload)["messages"][1]["content"]
    assert content[1:-1] == parts
    context = json.loads(content[-1]["text"])
    assert "OLD_" not in str(context)
    assert context["dialogue"][-1]["next_step"] == step
    assert context["learner_question"] == current and context["focus_field"] == "learner_question"
    assert context["method_links"] == ["e201", 42]
    assert "replay_areas" not in context
    assert "中文" in context["response_instructions"] and "新条件" in context["response_instructions"]
    with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
        coaching_request(system, {}, {}, [], dict(coaching_version=3))


def test_coaching_has_an_unambiguous_outcome_and_one_separate_question(lab):
    store, auth, runtime, _ = lab
    examples(lab)
    topic = remember(lab, attempt_id="answer1")
    auth.change = lambda result: focused(result, next_action=dict(kind="question", text="Which side?"))
    guided(lab, topic)
    runtime.execute(store.candidates()[0])
    with store.connect() as conn:
        state = conn.execute("SELECT checkpoint FROM tutor_turn WHERE client_turn_id='coach'").fetchone()
    prompt = state["checkpoint"]["messages"][0]["content"]
    assert "socratic_prompt" not in prompt and "[[question e101]]" in prompt
    assert "UNSUPPORTED" in prompt and "four plain text lines" in prompt


@pytest.mark.parametrize(
    ("field", "quote", "question", "error"),
    [
        ("selected_answer", "I think left", "Which direction?", None),
        ("student_reflection", "I confuse", "Which direction?", "TUTOR_CITATION_MISMATCH"),
        ("selected_answer", "UNSELECTED_ANSWER", "Which direction?", "TUTOR_CITATION_MISMATCH"),
        ("selected_answer", "PRIVATE_KEY", "Which direction?", "TUTOR_CITATION_MISMATCH"),
        ("task", "Which side moves", "Which direction?", "TUTOR_CITATION_MISMATCH"),
        ("learner_question", "next step", "Which? And then?", "TUTOR_PROTOCOL_FAILURE"),
    ],
)
def test_cannot_relabel_another_attempt_or_a_solution_as_the_learners_own_step(
    lab, field, quote, question, error
):
    store, auth, runtime, _ = lab
    examples(lab)
    topic = remember(lab, attempt_id="answer1")
    auth.change = lambda result: focused(
        result,
        observation=dict(field=field, quote=quote, text="Look at the stated condition."),
        next_action=dict(kind="question", text=question),
    )
    guided(lab, topic)
    runtime.execute(store.candidates()[0])
    turn = command(lab, "GET")["turns"][-1]
    assert turn["error_code"] == error and len(auth.requests) == 1
    if error:
        assert turn["status"] == "failed" and not turn["observation"] and not turn["citations"]
    else:
        assert turn["observation"]["quote"] == quote
        assert all(row["source_type"] == "SUBTITLE" for row in turn["citations"])


@pytest.mark.parametrize(
    ("selection", "expected", "absent"),
    [
        ({}, "只有原问题", "核对选中这版"),
        ({"student_reflection": "想不通"}, "具体卡住", "两次笔记"),
        ({"selected_answer": "选择左边"}, "选中这版", "两次笔记"),
        (
            {"student_reflection": "按面积比较", "previous_review": {"reflection": "按长度比较"}},
            "明确对照两次笔记",
            "选中这版",
        ),
    ],
)
def test_help_is_conditioned_on_what_the_learner_shared(selection, expected, absent):
    def request(spaced):
        _, data = coaching_request(
            dict(role="system", content="coach"),
            dict(learner_question="用一个例子提示我"),
            dict(
                task="比较两个图形",
                current_self_rating="Good",
                self_rating_history=dict(recalled_after_gap=spaced),
                **selection,
            ),
            [],
            dict(coaching_version=COACHING_VERSION),
        )
        return data["response_instructions"]

    initial = request(False)
    assert expected in initial and absent not in initial
    assert "到期时" not in initial and "到期时" in request(True)


@pytest.mark.parametrize("speech", [[], [["e102", 13, 80, "Look for the destination."]]])
def test_only_lesson_speech_enables_drafting_a_new_exercise(speech):
    original = "请告诉我答案"
    current = "换个条件帮我准备一题"
    _, data = coaching_request(
        dict(role="system", content="coach"),
        dict(learner_question=current, observed_ms=[8], speech=speech),
        dict(task=original, student_reflection="我忽略了方向"),
        [],
        dict(coaching_version=COACHING_VERSION),
    )
    assert data["learner_question"] == current and data["learner_record"]["task"] == original
    assert data["method_links"] == (["e102", 8] if speech else [8])
    assert set(data["available_actions"]) == (
        {"replay", "question", "practice"} if speech else {"replay", "question"}
    )
    assert ("出题工具" in data["response_instructions"]) is bool(speech)
    assert ("完整题干" in data["response_instructions"]) is bool(speech)


@pytest.mark.parametrize(
    "question, constraint", [("比较两次笔记", "沿用课程的规则"), ("Compare notes", "rules fixed")]
)
def test_transfer_changes_the_input_and_preserves_the_method(question, constraint):
    _, data = coaching_request(
        dict(role="system", content="coach"),
        dict(learner_question=question),
        dict(task="Trace", student_reflection="now", previous_review=dict(reflection="before")),
        [],
        dict(coaching_version=COACHING_VERSION),
    )
    assert constraint in data["response_instructions"]
    assert ("初始状态" if question == "比较两次笔记" else "initial state") in data["response_instructions"]
    assert data["focus_field"] == "student_reflection"
    assert data["learner_record"]["previous_review"]["reflection"] == "before"


def test_comparison_evidence_belongs_to_the_correct_note_and_version():
    state = dict(coaching_version=COACHING_VERSION, guided=True, focus_field="student_reflection")
    turn = dict(ordinal=1, learner_text="Compare my notes", checkpoint=state)
    record = dict(student_reflection="measure area", previous_review=dict(reflection="measure length"))
    rows = [dict(evidence_id="1" * 64, source_type="FRAME", start_ms=123)]
    response = "[[question 123]]\narea\nWhich units fit the new shape?\n"
    checked_guidance(response + "「length」 changed to area.", rows, turn, record)
    for invalid in ("「area」 changed.", "「volume」 changed.", "Compare your notes."):
        with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
            checked_guidance(response + invalid, rows, turn, record)
    state["coaching_version"] = 19
    checked_guidance(response + "Compare your notes.", rows, turn, record)


def test_comparison_addresses_expand_only_from_the_consented_old_note_in_the_hint():
    state = dict(coaching_version=COACHING_VERSION, guided=True)
    turn = dict(ordinal=1, learner_text="比较两次", checkpoint=state)
    record = dict(
        task="形状", student_reflection="这次看面积", previous_review=dict(reflection="先看图。我只看长度。")
    )
    rows = [dict(evidence_id="1" * 64, source_type="SUBTITLE")]
    _, data = coaching_request(dict(content="coach"), dict(learner_question="比较两次"), record, [], state)
    assert data["earlier_passages"] == {"p1": "先看图。", "p2": "我只看长度。"}
    response = "[[practice e101]]\n看面积\n比较两个边长不同的正方形。\n"
    proposed = response + "p2 这次换了比较对象。"
    result, _, _ = checked_guidance(proposed, rows, turn, record)
    assert result["observation"]["text"] == "「我只看长度。」这次换了比较对象。"
    assert "长度" not in result["next_action"]["text"]
    for invalid in ("p3 未选中。", "p2", "p2   "):
        with pytest.raises(StudyError):
            checked_guidance(response + invalid, rows, turn, record)
    state["coaching_version"] = 21
    with pytest.raises(StudyError):
        checked_guidance(proposed, rows, turn, record)


def test_coaching_checks_the_selected_work_even_when_a_later_note_claims_a_different_error():
    record = dict(task="Binary 10111101 to hex", selected_answer="1010 1101", student_reflection="1011 1100")
    _, data = coaching_request(
        dict(content="coach"),
        dict(learner_question="Check my work"),
        record,
        [],
        dict(coaching_version=COACHING_VERSION),
    )
    assert data["transcription_check"] == dict(written="1010 1101", first_mismatch_from_right=2)
    assert "earlier_passages" not in data and "arithmetic" not in data


@pytest.mark.parametrize("version", [*range(3, COACHING_VERSION + 1)])
def test_a_request_for_one_step_keeps_the_publication_rules_of_its_own_version(version):
    state = dict(
        coaching_version=version,
        guided=True,
        focus_field="learner_question",
        previous_step=step_digest("Which side?", legacy=version < 5),
    )
    turn = dict(ordinal=1, learner_text="I started on the right", checkpoint=state)
    rows = [dict(evidence_id="1" * 64, source_type="FRAME", start_ms=123)]

    def parse(text):
        if version >= 10:
            hint = "You picked the right-hand side."
            lines = [hint, text] if version == 10 else [text, hint]
            return checked_guidance("\n".join(["[[question 123]]", "on the right", *lines]), rows, turn, {})
        value = dict(
            outcome="answered",
            field="learner_question",
            quote="on the right",
            observation="You picked the right-hand side.",
            sources=[123],
            next_action="question",
            instruction=text,
        )
        return checked_guidance(json.dumps(value), rows, turn, {})

    for invalid in ("Which side?", "Which side.", "??", "Which side? And why?", "。"):
        with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
            parse(invalid)
    assert parse("What comes first?")[0]["next_action"]["kind"] == "question"
    prompt = "请在图中指出第一步的起点。"
    if version < 5:
        with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
            parse(prompt)
    else:
        assert parse(prompt)[0]["next_action"]["text"] == prompt
    literal = '执行 `print("???")` 会看到几行？'
    if version < 6:
        with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
            parse(literal)
    else:
        assert parse(literal)[0]["next_action"]["text"] == literal
        for invalid in (literal + "为什么？", '`print("???")`'):
            with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
                parse(invalid)


def test_plain_coaching_lines_preserve_tex_and_validate_links_against_the_selected_method():
    rows = [
        dict(evidence_id="1" * 64, source_type="SUBTITLE", start_ms=23),
        dict(evidence_id="2" * 64, source_type="FRAME", start_ms=250),
        dict(evidence_id="3" * 64, source_type="TRANSLATION", start_ms=45),
    ]
    turn = dict(
        ordinal=1,
        learner_text="I used a ratio",
        checkpoint=dict(coaching_version=COACHING_VERSION, guided=True, focus_field="student_reflection"),
    )

    def proposal(header="[[replay 250 e101]]", quote="the sign", end="Compare the two levels."):
        return checked_guidance(
            f"{header}\n{quote}\n{end}\n" + r"Check $\frac{dy}{dx}$.",
            rows,
            turn,
            dict(student_reflection="I reversed the sign"),
        )

    reply, links, _ = proposal()
    assert reply["observation"]["text"] == r"Check $\frac{dy}{dx}$."
    assert list(links) == ["2" * 64, "1" * 64]
    assert reply["next_action"]["evidence_id"] == "2" * 64
    for header in ("[[replay e101]]", "[[replay 251]]", "[[question 250 e103]]", "[[practice 250]]"):
        with pytest.raises(StudyError, match="TUTOR_(FRAME_NOT_CITED|CITATION_MISMATCH)"):
            proposal(header)
    with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
        proposal(quote="a ratio")
    for end in ("Compare. [[question 250]]", "First.\nSecond.", "See [e101]"):
        with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
            proposal(end=end)
    assert checked_guidance("UNSUPPORTED", rows, turn, {})[0]["outcome"] == "insufficient_evidence"


def test_legacy_json_links_are_only_current_scoped_method_examples_and_never_relabel_quotes():
    rows = [
        dict(evidence_id="1" * 64, source_type="SUBTITLE", start_ms=23),
        dict(evidence_id="2" * 64, source_type="FRAME", start_ms=250),
        dict(evidence_id="3" * 64, source_type="TRANSLATION", start_ms=45),
    ]
    turn = dict(
        ordinal=4,
        learner_text="I placed 2 on the right",
        checkpoint=dict(
            coaching_version=9,
            guided=True,
            focus_field="learner_question",
            previous_step=step_digest("Which side?"),
        ),
    )

    def parse(proposal):
        return checked_guidance(json.dumps(proposal), rows, turn, dict(selected_answer="My first guess"))

    def check(**changes):
        proposal = dict(
            outcome="answered",
            field="learner_question",
            quote="2 on the right",
            observation="You chose the right-hand side.",
            sources=[250, "e401"],
            next_action="replay",
            instruction="Look at the shorter row.",
        )
        return parse(proposal | changes)

    reply, quotes, _ = check()
    assert reply["next_action"]["evidence_id"] == "2" * 64 and quotes == {"2" * 64: [], "1" * 64: []}
    assert check(area="bottom")[0]["next_action"]["area"] == "bottom"
    with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
        check(area="end", sources=["e401", 250])
    turn["checkpoint"]["coaching_version"] = 8
    assert check(area="end", sources=["e401", 250])[0]["next_action"]["area"] == "end"
    turn["checkpoint"]["coaching_version"] = 7
    with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
        check(area="bottom")
    turn["checkpoint"]["coaching_version"] = 9
    for sources in [
        [],
        ["e301", 250],
        ["e403", 250],
        [249],
        ["e401"],
        [250, "1" * 64],
        [True],
        [250.0],
        ["250"],
    ]:
        with pytest.raises(StudyError):
            check(sources=sources)
    for changes in [
        dict(field="selected_answer", quote="My first guess"),
        dict(area="end"),
        dict(area="bottom", sources=["e401", 250]),
        dict(area="the answer"),
        dict(area="left", next_action="question"),
        dict(observation="Look at [e301]"),
        dict(next_action="practice", instruction="Try another.", sources=[250]),
        dict(next_action="question", instruction="Which  SIDE?"),
        dict(instruction="At 04:21"),
        dict(next_action=dict(kind="replay", sources=[250], text="Look left.")),
        dict(steps=[dict(text="My first guess", support=[dict(quote="My first guess")])]),
        dict(outcome="insufficient_evidence"),
    ]:
        with pytest.raises(StudyError):
            check(**changes)
    with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
        parse(
            dict(
                outcome="answered",
                field="learner_question",
                quote="2 on the right",
                observation="You chose the right-hand side.",
                next_action="question",
                instruction="Name the first condition.",
            )
        )
    reply, quotes, _ = parse(dict(outcome="insufficient_evidence", sources=[]))
    assert reply["outcome"] == "insufficient_evidence" and not quotes


def test_reflection_can_be_the_focus_without_an_attempt(lab):
    store, auth, runtime, _ = lab
    topic = remember(lab, turn_id=run(lab)["turn_id"])
    auth.change = lambda result: focused(
        result,
        observation=dict(
            field="student_reflection", quote="confuse directions", text="Trace the first move."
        ),
        next_action=dict(kind="question", text="Which direction?"),
    )
    guided(lab, topic)
    runtime.execute(store.candidates()[0])
    turn = command(lab, "GET")["turns"][-1]
    assert turn["status"] == "completed" and turn["observation"]["answer_version"] is None
    assert auth.requests[-1]["focus_field"] == "student_reflection"


def test_agenda_one_signed_page_no_questions_keys_notes_or_stale_topics(lab, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    from lecturelens_agent.study.authority import signature
    from lecturelens_real_eval.tutor.app import AGENDA_PATH, PATH, create_app

    store, auth, runtime, scope = lab
    examples(lab)
    topic = remember(lab, attempt_id="answer1")
    plan(lab, "REMEMBER", request_key="later", attempt_id="answer2", rating="Easy")
    with store.connect() as conn:
        conn.execute("CREATE TABLE evidence_index(owner_id bigint,course_id text,state text)")
        conn.execute(
            "UPDATE tutor_topic SET due=now()-interval '2 hours' WHERE topic_id=%s", (topic["topic_id"],)
        )
        conn.execute(
            "UPDATE tutor_topic SET due=now()+interval '1 hour' WHERE topic_id!=%s", (topic["topic_id"],)
        )
    secret = "offline-only-tutor-agenda-test-secret-32-bytes"
    monkeypatch.setattr(runtime, "start", lambda: None)
    app = create_app(tutor=runtime, retriever=object(), secret=secret)
    with TestClient(app) as client:

        def read(*, owner=scope["owner_id"], courses=None, sign=AGENDA_PATH, **extra):
            body = json.dumps(
                dict(owner_id=owner, courses={"demo": 1} if courses is None else courses, **extra)
            ).encode()
            timestamp = str(int(time.time()))
            return client.post(
                AGENDA_PATH,
                content=body,
                headers={
                    "X-LectureLens-Timestamp": timestamp,
                    "X-LectureLens-Signature": signature(secret, timestamp, body, sign),
                },
            )

        assert read(sign=PATH).status_code == 401
        for data in [
            dict(courses={}),
            dict(courses={"demo": True}),
            dict(courses={"demo": -1}),
            dict(owner="34"),
            dict(include_notes=True),
        ]:
            assert read(**data).status_code == 422
        page = read(courses={"demo": 1, "other": 1}).json()
        assert page["owner_id"] == 34 and len(page["items"]) == 1
        entry = page["items"][0]
        assert set(entry) == {
            "course_id",
            "revision",
            "ready",
            "needs_help",
            "total",
            "first_due",
            "next_due",
            "observed",
        }
        assert (
            entry["course_id"],
            entry["revision"],
            entry["total"],
            entry["ready"],
            entry["needs_help"],
        ) == ("demo", 1, 2, 1, 1)
        assert entry["first_due"] < entry["observed"] < entry["next_due"]
        assert not read(owner=35).json()["items"]
        assert not read(courses={"demo": 2}).json()["items"]
        with store.connect() as conn:
            conn.execute("INSERT INTO evidence_index VALUES (34,'demo','DELETED')")
        assert not read().json()["items"]
    assert not auth.requests


def test_related_followup_stays_with_the_last_check_and_excludes_the_old_task():
    state = dict(coaching_version=COACHING_VERSION, guided={"focus": "related"})
    dialogue = [dict(question="Try a new example", next_step="For a new value, which step changes?")]
    record = dict(
        task="OLD_TASK", options=["OLD_OPTION"], student_reflection="NOTE", current_self_rating="Hard"
    )
    _, data = coaching_request(
        dict(role="system", content=COACH),
        dict(learner_question="Now change the value"),
        record,
        dialogue,
        state,
    )
    assert data["learner_record"] == {}
    assert data["dialogue"] == dialogue and data["focus_field"] == "learner_question"
    assert "OLD_TASK" not in str(data) and "OLD_OPTION" not in str(data)
    assert record["task"] == "OLD_TASK"


def test_adaptive_return_pins_the_last_challenge_and_reply_across_sessions(lab):
    store, auth, runtime, scope = lab
    examples(lab)
    original = remember(lab, attempt_id="answer1")
    auth.change = lambda result: focused(result, next_action=dict(kind="question", text="Which side?"))
    guided(lab, original)
    runtime.execute(store.candidates()[0])
    auth.change = lambda result: focused(
        result,
        observation=dict(field="learner_question", quote="left", text="Check direction."),
        next_action=dict(kind="question", text="Where does it start?"),
    )
    command(
        lab,
        "TURN",
        text="I start on the left",
        client_turn_id="reply",
        guided=dict(topic_id=original["topic_id"], expected_version=1),
    )
    runtime.execute(store.candidates()[0])
    old = command(lab, "GET")["turns"][-1]
    current = plan(
        lab,
        "REVIEW",
        topic_id=original["topic_id"],
        expected_version=1,
        rating="Good",
        reflection="I can trace from the right",
        request_key="r",
    )
    scope["session_id"] = command(lab, "CREATE", session_id=None, request_key="return")["session"][
        "session_id"
    ]
    prior = detail(lab, current)["topic"]["prior_coaching"]
    assert prior == dict(
        turn_id=old["turn_id"],
        activity="question",
        challenge="Where does it start?",
        prompt="Which side?",
        reply="I start on the left",
    )
    assert "prior_coaching" not in str(plan(lab, "LIST"))
    for pin in [None, "foreign"]:
        with pytest.raises(StudyError, match="LEARNING_VERSION_CONFLICT"):
            guided(lab, current, focus="adaptive", previous_turn_id=pin)
    auth.change = lambda result: focused(
        result,
        observation=dict(
            field="student_reflection",
            quote="c1",
            text="clarify p1 Direction is now explicit. Check the reason.",
        ),
        next_action=dict(kind="question", text="Which edge constrains this move?"),
    )
    selected = dict(focus="adaptive", previous_turn_id=old["turn_id"])
    guided(lab, current, **selected)
    runtime.execute(store.candidates()[0])
    [turn] = command(lab, "GET")["turns"]
    assert turn["status"] == "completed"
    assert plan(lab, "LIST")["unfinished"] == dict(
        topic_id=current["topic_id"], version=2, assessment="clarify"
    )
    assert turn["observation"]["quote"] == "I can trace from the right"
    assert turn["observation"]["assessment"] == "clarify"
    assert turn["observation"]["prior_quote"] == "I confuse directions"
    assert turn["guided"]["previous_turn_id"] == old["turn_id"]
    assert guided(lab, current, **selected)["replayed"]
    request = auth.requests[-1]
    assert request["learner_record"]["prior_coaching"]["reply"] == prior["reply"]
    for secret in ["PRIVATE", "UNSELECTED", "I think left changes", "Check direction.", old["turn_id"]]:
        assert secret not in str(request)
    plan(
        lab,
        "CORRECT",
        topic_id=original["topic_id"],
        expected_version=2,
        rating="Again",
        reflection="",
        request_key="fix",
    )
    assert "unfinished" not in plan(lab, "LIST")
    assert not detail(lab, current)["topic"].get("supports_adaptive")
    with pytest.raises(StudyError, match="LEARNING_VERSION_CONFLICT"):
        guided(lab, current, "late", **selected)


@pytest.mark.parametrize(
    "reason,kind",
    [
        ("gap p1 Still stuck.", "practice"),
        ("clarify p9 Unknown.", "question"),
        ("mastered p1 All done.", "question"),
        ("transfer p1 Good.", "replay"),
    ],
)
def test_adaptive_evidence_and_strategy_must_match(lab, reason, kind):
    store, auth, runtime, _ = lab
    examples(lab)
    first = remember(lab, attempt_id="answer1")
    now = plan(
        lab,
        "REVIEW",
        topic_id=first["topic_id"],
        expected_version=1,
        rating="Hard",
        reflection="Still lost",
        request_key="r",
    )
    auth.change = lambda result: focused(
        result,
        observation=dict(field="student_reflection", quote="c1", text=reason),
        next_action=dict(kind=kind, text="Which edge constrains this move?"),
    )
    guided(lab, now, focus="adaptive")
    runtime.execute(store.candidates()[0])
    assert command(lab, "GET")["turns"][0]["status"] == "failed"
    assert len(auth.requests) == 1


def test_addressed_coaching_keeps_code_and_resolves_only_current_clauses():
    state = dict(
        coaching_version=COACHING_VERSION,
        adaptive_version=2,
        guided={"focus": "adaptive"},
        focus_field="student_reflection",
    )
    turn = dict(checkpoint=state, ordinal=1, learner_text="Next step")
    rows = [dict(evidence_id="rule", source_type="SUBTITLE")]
    record = dict(
        student_reflection="I was unsure. I now test the condition.", prior_note={"reflection": "I guessed."}
    )
    body = "What happens?\n```\nif active:\n    work()\n```"
    response = "[[practice e101]]\nc2\n" + body + "\ntransfer p1 Your reasoning has changed."
    result = checked_guidance(response, rows, turn, record)[0]
    assert result["observation"]["quote"] == "I now test the condition."
    assert result["next_action"]["text"] == body
    for key in ["p1", "c0", "c3", "c2 c1"]:
        with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
            checked_guidance(response.replace("c2", key), rows, turn, record)
    state["focus_field"] = "learner_question"
    follow = "[[question e101]]\nc1\nWhich branch?\nclarify The reason is missing."
    assert checked_guidance(follow, rows, turn, record)[0]["observation"]["quote"] == "Next step"
    with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
        checked_guidance(follow.replace("c1", "c2"), rows, turn, record)


def test_adaptive_followup_switches_after_replay_and_retires_only_current_suggestion(lab):
    store, auth, runtime, _ = lab
    examples(lab)
    first = remember(lab, attempt_id="answer1")
    current = plan(
        lab,
        "REVIEW",
        topic_id=first["topic_id"],
        expected_version=1,
        rating="Hard",
        reflection="I still guess",
        request_key="next",
    )

    def step(client, kind, status, instruction):
        auth.change = lambda result: focused(
            result,
            observation=dict(
                field="student_reflection", quote="c1", text=f"{status} p1 Check the condition."
            ),
            next_action=dict(kind=kind, text=instruction),
        )
        guided(lab, current, client, focus="adaptive")
        runtime.execute(store.candidates()[0])
        return command(lab, "GET")["turns"][-1]

    assert step("start", "replay", "gap", "Listen for the first move.")["status"] == "completed"
    assert plan(lab, "LIST")["unfinished"]["assessment"] == "gap"
    assert step("retry", "replay", "clarify", "Listen again.")["status"] == "failed"
    assert "replay" not in auth.requests[-1]["response_schema"]["properties"]["action"]["enum"]
    assert (
        step("respond", "practice", "transfer", "If the direction changes, what moves?")["status"]
        == "completed"
    )
    assert "unfinished" not in plan(lab, "LIST")
    assert detail(lab, current)["topic"]["last_rating"] == "Hard"
    assert "I still guess" not in str(auth.requests[-1])
    assert "I confuse directions" not in str(auth.requests[-1])


def test_adaptive_variation_replaces_old_problem_even_after_an_intermediate_hint():
    state = dict(coaching_version=COACHING_VERSION, guided={"focus": "adaptive"})
    old = dict(task="old input", options=["old option"], student_reflection="old reflection")
    dialogue = [
        dict(question="original", activity="question", next_step="old hint"),
        dict(question="old reply", activity="practice", next_step="use X"),
        dict(question="try X", activity="practice", next_step="use Y"),
        dict(question="try Y", activity="replay", next_step="look at rule"),
    ]
    _, data = coaching_request(
        dict(content=COACH),
        dict(learner_question="unsure about Y", speech=[["e401", 0, 1, "rule"]]),
        old,
        dialogue,
        state,
    )
    assert data["learner_record"] == {}
    assert data["dialogue"] == [dict(question=None, activity="practice", next_step="use Y"), dialogue[-1]]
    assert data["active_problem"] == {"task": "use Y"}
    assert data["focus_field"] == "learner_question"
    assert data["available_actions"] == ["question", "practice"]
    assert "old" not in str(data)


def test_learning_path_rebuilds_after_correction_and_isolates_variations(lab):
    store, auth, runtime, scope = lab
    store.daily_calls = 8
    examples(lab)
    first = remember(lab, attempt_id="answer1")
    tid = first["topic_id"]

    def review(version, text, action="REVIEW"):
        return plan(
            lab,
            action,
            topic_id=tid,
            expected_version=version,
            rating="Good",
            reflection=text,
            request_key=f"review{version}",
        )

    def step(t, client, finding, task, kind="question"):
        auth.finding = finding
        auth.change = lambda result: focused(
            result,
            observation=dict(field="student_reflection", quote="c1", text="clarify p1 A small hint."),
            next_action=dict(kind=kind, text=task),
        )
        guided(lab, t, client, focus="adaptive")
        runtime.execute(store.candidates()[0])
        turn = command(lab, "GET")["turns"][-1]
        assert turn["status"] == "completed"
        return turn

    current = review(1, "old reasoning")
    step(current, "initial", "reasoned", "SECRET_CASE", "practice")
    assert detail(lab, current)["topic"]["learning_path"][0]["responses"] == {}
    step(current, "lost", "stuck", "Where does the movement start?")
    step(current, "lost2", "stuck", "Which marker is fixed?")
    assert "trace" not in auth.requests[-1]["response_schema"]["properties"]["technique"]["enum"]
    assert auth.requests[-1]["dialogue"][-1]["shown_hint"] == "A small hint."
    last = step(current, "try", "reasoned", "SECRET_OTHER", "practice")
    path = detail(lab, current)["topic"]["learning_path"]
    assert path[0]["turn_id"] == last["turn_id"]
    assert path[0]["responses"] == dict(practice={"stuck": 1}, trace={"stuck": 1}, contrast={"reasoned": 1})
    assert path[0]["last_reasoned"] == 2 and path[0]["last_difficulty"] == 2
    assert "learning_path" not in str(plan(lab, "LIST"))
    current = review(2, "fresh reasoning")
    scope["session_id"] = command(lab, "CREATE", session_id=None, request_key="fresh")["session"][
        "session_id"
    ]
    step(current, "resume", "reasoned", "new input", "practice")
    step(current, "reply", "partial", "What remains?")
    payload = auth.requests[-1]
    assert payload["learner_record"] == {}
    assert payload["learning_path"][0]["responses"] == path[0]["responses"]
    assert not any(
        word in str(payload) for word in ("SECRET_", "old reasoning", "fresh reasoning", last["turn_id"])
    )
    fixed = review(3, "correction", "CORRECT")
    assert detail(lab, fixed)["topic"]["learning_path"] == path
    review(4, "")
    review(5, "next")
    again = review(6, "another")
    assert detail(lab, again)["topic"]["learning_path"] == []


def test_previous_addressed_adaptive_checkpoint_still_publishes():
    state = dict(
        coaching_version=24, adaptive_version=3, guided={"focus": "adaptive"}, focus_field="learner_question"
    )
    msg = dict(
        outcome="answered",
        assessment="clarify",
        current="c1",
        previous=None,
        sources=["e101"],
        action="question",
        instruction="What is the first step?",
        reason="Check the premise.",
    )
    turn = dict(checkpoint=state, ordinal=1, learner_text="I guessed.")
    rows = [dict(evidence_id="rule", source_type="SUBTITLE")]
    result = checked_guidance(json.dumps(msg), rows, turn, {})[0]
    assert result["observation"]["assessment"] == "clarify"
    assert "finding" not in result["observation"]


def test_method_preference_tracks_reversals_and_never_transfers_across_skills():
    from lecturelens_real_eval.tutor.teaching import summarize

    def reaction(n, method, result, skill="order"):
        return dict(version=n, observation=dict(responded_to=method, finding=result, skill=skill))

    events = [
        reaction(1, "trace", "reasoned"),
        reaction(2, "example", "stuck"),
        reaction(3, "example", "reasoned", "condition"),
    ]
    path = {s["skill"]: s for s in summarize(events, links=False)}
    assert path["order"]["try_first"] == "trace" and path["order"]["change_from"] == ["example"]
    assert path["condition"]["try_first"] == "example" and "change_from" not in path["condition"]
    events.extend([reaction(4, "trace", "error"), reaction(5, "example", "reasoned")])
    latest = summarize(events, links=False)[0]
    assert latest["try_first"] == "example" and latest["change_from"] == ["trace"]
    assert latest["responses"]["trace"] == {"reasoned": 1, "error": 1}


@pytest.mark.parametrize("case", ["new_support", "same_hint", "same_move", "older", "hidden", "other"])
def test_same_atomic_task_requires_visible_changed_support(case):
    state = dict(coaching_version=COACHING_VERSION, guided={"focus": "adaptive"})
    discussion = [
        dict(
            activity="question",
            question="lost",
            next_step="What changes?",
            finding="stuck",
            move="example",
            shown_hint="Walk one step.",
        )
    ]
    if case == "hidden":
        discussion[0].pop("shown_hint")
    coaching_request(
        dict(content=COACH),
        dict(learner_question="still lost", speech=[["e101", 0, 1, "rule"]]),
        dict(task="original"),
        discussion,
        state,
    )
    if case == "older":
        state["coaching_version"] = 26
    turn = dict(checkpoint=state, ordinal=1, learner_text="still lost")
    msg = dict(
        outcome="answered",
        skill="order",
        finding="partial" if case == "other" else "stuck",
        current="c1",
        previous=None,
        sources=["e101"],
        action="question",
        technique="example" if case == "same_move" else "contrast",
        instruction="What changes?",
        reason=" WALK one STEP!" if case == "same_hint" else "Compare A with B.",
    )
    args = (json.dumps(msg), [dict(evidence_id="rule", source_type="SUBTITLE")], turn, {})
    if case == "new_support":
        reply = checked_guidance(*args)[0]
        assert reply["observation"]["move"] == "contrast"
        assert reply["observation"]["responded_to"] == "example"
        assert state["previous_step"] == step_digest("What changes?")
    else:
        with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
            checked_guidance(*args)


def test_adaptive_hint_never_replaces_givens_or_turns_into_a_prior_note():
    state = dict(coaching_version=COACHING_VERSION, guided={"focus": "adaptive"})
    discussion = [dict(activity="question", question="help", next_step="Assume B instead.")]
    system, data = coaching_request(
        dict(content=COACH),
        dict(learner_question="Why B?", speech=[["e201", 0, 1, "rule"]]),
        dict(task="Given A", options=["A", "B"], student_reflection="superseded"),
        discussion,
        state,
    )
    assert data["active_problem"] == dict(task="Given A", options=["A", "B"])
    assert data["dialogue"] == discussion
    assert "superseded" not in str(data)
    assert "previous" not in data["response_schema"]["properties"]
    assert "learning_path" not in system["content"]
