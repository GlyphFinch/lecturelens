"""Learner-requested reminders, tested against the real PostgreSQL journals."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from psycopg.types.json import Jsonb
from test_course_tutor import lab as course_lab
from test_learning_plan import detail, examples, focused, guided, plan
from test_tutor import command

from lecturelens_agent.study.contracts import StudyCommand
from lecturelens_agent.study.errors import StudyError
from lecturelens_agent.study.store import StudyStore
from lecturelens_real_eval.tutor.learning_contract import AgendaRequest

lab = course_lab
PRIVATE = "MY_PRIVATE_NEXT_STEP"


def feedback(lab, mode="real", kind="guidance"):
    store, _, _, scope = lab
    examples(lab)
    with store.connect() as conn:
        conn.execute("CREATE TABLE evidence_index(owner_id bigint,course_id text,state text)")
        conn.execute(
            """INSERT INTO study_run(run_id,session_id,request_key,goal,status,model_mode,
                      task_kind,source_attempt_id)
               VALUES ('fr','s','fb','focus','succeeded',%s,'feedback','answer1')""",
            (mode,),
        )
        body = dict(mode=mode, kind=kind, observations=[dict(action="revise", observation="PRIVATE_MODEL")])
        conn.execute("INSERT INTO study_feedback VALUES ('f','fr','answer1',%s,now())", (Jsonb(body),))

    def record(disposition, version, key=None):
        cmd = StudyCommand(
            **(scope | {"session_id": "s"}),
            run_id="fr",
            operation="SAVE_FEEDBACK_NOTE",
            request_key=key or f"note-{version}",
            expected_version=version,
            feedback_id="f",
            disposition=disposition,
            note_text=PRIVATE,
        )
        return StudyStore(store.dsn).command(cmd, mode)["note"]

    return record


def save(lab, version=1):
    return plan(lab, "REMEMBER", request_key=f"topic-{version}", rating="Easy", attempt_id=f"answer{version}")


def test_only_the_explicit_choice_drives_focus_and_a_dispute_withdraws_it(lab):
    store, auth, runtime, scope = lab
    note = feedback(lab)
    topic = save(lab)
    save(lab, 2)
    agenda = AgendaRequest(owner_id=scope["owner_id"], courses={"demo": 1})

    def count(expected):
        rows = plan(lab, "LIST_HELP")
        assert runtime.agenda(agenda)["items"][0]["needs_help"] == rows["needs_help"] == expected
        assert len(rows["topics"]) == expected
        assert "PRIVATE" not in str(rows)
        return rows["topics"]

    count(0)
    note("acknowledged", 0)
    count(0)
    asked = note("revisit", 1)
    assert note("revisit", 1) == asked
    with pytest.raises(StudyError, match="FEEDBACK_VERSION_CONFLICT"):
        note("disputed", 1, key="stale")
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        note("disputed", 1)
    [item] = count(1)
    assert item["reminder_id"] == asked["note_id"]
    assert item["answer_version"] == item["observations"] == 1 and item["recommended"] == "explain"
    assert item["due"] == topic["due"]
    assert detail(lab, topic)["topic"]["review_note"]["note_text"] == PRIVATE
    assert not auth.requests
    auth.change = lambda result: focused(result, next_action=dict(kind="question", text="Which direction?"))
    guided(lab, topic)
    runtime.execute(store.candidates()[0])
    assert command(lab, "GET")["turns"][-1]["status"] == "completed"
    assert auth.requests[-1]["learner_record"]["selected_answer"] == "I think left changes"
    forbidden = ("PRIVATE", "UNSELECTED", "revise", asked["note_id"], "reminder_id")
    assert not any(word in json.dumps(auth.requests) for word in forbidden)
    note("disputed", 2)
    count(0)
    assert note("revisit", 1) == asked  # A late receipt cannot reinstate the reminder.
    assert "review_note" not in detail(lab, topic)["topic"]
    assert len(auth.requests) == 1


def test_only_a_review_consumes_the_reminder_and_counts_never_overlap(lab):
    store = lab[0]
    note = feedback(lab)
    note("revisit", 0)
    assert plan(lab, "LIST")["total"] == 0
    topic = save(lab)
    tid = topic["topic_id"]
    plan(lab, "CORRECT", request_key="edit", topic_id=tid, expected_version=1, rating="Good")
    assert plan(lab, "LIST")["needs_help"] == 1
    with store.connect() as conn:
        conn.execute(
            """UPDATE tutor_reflection SET scheduler=jsonb_set(scheduler,'{due}',
               to_jsonb((clock_timestamp() - interval '1 second')::text)) WHERE topic_id=%s""",
            (tid,),
        )
    plan(lab, "REVIEW", request_key="review", topic_id=tid, expected_version=2, rating="Good")
    page = plan(lab, "LIST")
    assert page["needs_help"] == 0 and page["recalled_after_gap"] == 1
    assert "review_note" not in detail(lab, topic)["topic"]
    note("revisit", 1)
    page = plan(lab, "LIST")
    assert page["needs_help"] == 1 and page["recalled_after_gap"] == 0
    assert page["topics"][0]["scheduled_recalled"] == 1
    plan(lab, "CORRECT", request_key="edit2", topic_id=tid, expected_version=3, rating="Easy")
    assert plan(lab, "LIST")["needs_help"] == 1
    note("acknowledged", 2)
    assert plan(lab, "LIST")["recalled_after_gap"] == 1
    assert not lab[1].requests


def test_two_tabs_cannot_publish_conflicting_choices_on_one_feedback_version(lab):
    note = feedback(lab)
    topic = save(lab)
    ready = Barrier(2)

    def publish(action):
        ready.wait(timeout=10)
        try:
            return note(action, 0, key=action)["disposition"]
        except StudyError as exc:
            return exc.code

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(publish, ["revisit", "disputed"]))
    assert results.count("FEEDBACK_VERSION_CONFLICT") == 1
    assert bool(detail(lab, topic)["topic"]["reminder_id"]) == ("revisit" in results)
    assert not lab[1].requests


@pytest.mark.parametrize("mode,kind", [("mock", "guidance"), ("real", "insufficient_evidence")])
def test_only_a_real_available_feedback_can_anchor_a_reminder(lab, mode, kind):
    note = feedback(lab, mode, kind)
    save(lab)
    with pytest.raises(StudyError, match="FEEDBACK_NOT_FOUND"):
        note("revisit", 0)
    assert plan(lab, "LIST")["needs_help"] == 0
    assert note("disputed", 0)["version"] == 1


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE study_run SET source_attempt_id='answer2' WHERE run_id='fr'",
        "UPDATE study_run SET status='cancelled' WHERE run_id='fr'",
        "UPDATE study_session SET owner_id=99 WHERE session_id='s'",
        "UPDATE study_session SET course_id='foreign' WHERE session_id='s'",
        "UPDATE study_session SET revision=4 WHERE session_id='s'",
    ],
)
def test_stale_or_mismatched_feedback_does_not_influence_the_plan(lab, change):
    note = feedback(lab)
    save(lab)
    note("revisit", 0)
    assert plan(lab, "LIST")["needs_help"] == 1
    with lab[0].connect() as conn:
        conn.execute(change)
    assert not plan(lab, "LIST_HELP")["topics"]


def test_upgrade_preserves_prior_notes_and_the_disposition_check(lab):
    note = feedback(lab)
    old = note("acknowledged", 0)
    with lab[0].connect() as conn:
        conn.execute("ALTER TABLE study_feedback_note DROP CONSTRAINT feedback_note_choice")
        conn.execute(
            """ALTER TABLE study_feedback_note ADD CONSTRAINT study_feedback_note_disposition_check
               CHECK (disposition IN ('disputed','acknowledged'))"""
        )
    store = StudyStore(lab[0].dsn)
    store.initialize()
    store.initialize()
    save(lab)
    assert note("acknowledged", 0) == old and not plan(lab, "LIST_HELP")["topics"]
    assert note("revisit", 1)["version"] == 2
    assert plan(lab, "LIST")["needs_help"] == 1
