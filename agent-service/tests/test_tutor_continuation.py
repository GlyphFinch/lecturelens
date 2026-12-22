"""One authorized observation can start a new conversation without an implicit dispatch."""

import json

import httpx
import pytest
from pydantic import ValidationError
from test_course_tutor import lab as course_lab
from test_learning_plan import examples, focused, guided, remember
from test_tutor import command, run, submit
from test_tutor_flash import envelope

from lecturelens_agent.study.errors import StudyError
from lecturelens_real_eval.tutor.contracts import Command
from lecturelens_real_eval.tutor.store import TutorStore

lab = course_lab


def branch(lab, parent, key="resume"):
    return command(lab, "CREATE", prior_turn_id=parent["turn_id"], request_key=key)


def use(lab, view):
    lab[3]["session_id"] = view["session"]["session_id"]


def test_a_child_can_follow_a_full_conversation_without_copying_the_other_turns_or_debits(lab):
    store, auth, runtime, scope = lab
    store.daily_calls = 8
    assert command(lab, "LIST")["supports_continuation"]
    turns = [run(lab, f"turn-{i}", f"Unique prior problem {i}") for i in range(6)]
    with pytest.raises(StudyError, match="TUTOR_SESSION_BUDGET"):
        submit(lab, "too-many")
    parent = scope["session_id"]
    picked = turns[2]
    view = branch(lab, picked)
    assert view["turns"] == [] and view["session"]["continued"]
    assert view["continuation"] == {
        "session_id": parent,
        "turn_id": picked["turn_id"],
        "ordinal": 3,
        "learner_text": picked["learner_text"],
        "images": [],
    }
    assert view["personal"]["remaining"] == 2 and view["session"]["model_calls"] == 0
    assert view["session"]["max_turns"] == 6
    assert branch(lab, picked)["session"] == view["session"]
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        branch(lab, turns[5])
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        command(lab, "CREATE", request_key="resume")
    assert len(auth.requests) == 6
    use(lab, view)
    runtime.initialize()
    answer = run(lab, "follow", "Would that change my starting point?")
    assert answer["outcome"] == "answered" and answer["citations"]
    [prior] = auth.requests[-1]["dialogue"]
    assert prior["question"] == picked["learner_text"] and prior["from_other_conversation"]
    assert prior["answer"] == [{"text": "Check the first move.", "sources": ["e101"]}]
    assert all(other["learner_text"] not in str(auth.requests[-1]) for other in turns if other != picked)
    assert command(lab, "GET")["continuation"] == view["continuation"]
    assert branch(lab, picked)["turns"] == [answer]
    # A second branch must not recursively import the first branch's parent.
    use(lab, branch(lab, answer, key="branch-again"))
    run(lab, "nested", "What about an empty input?")
    assert [e["question"] for e in auth.requests[-1]["dialogue"]] == [answer["learner_text"]]
    assert command(lab, "LIST")["personal"]["remaining"] == 0
    assert len(auth.requests) == 8


def test_missing_history_is_a_scoped_abstention_not_a_rejected_claim_or_new_dispatch(lab):
    store, auth, runtime, _ = lab
    picked = run(lab)
    use(lab, branch(lab, picked))
    calls = []

    def wire(request):
        calls.append(1)
        return httpx.Response(
            200, json=envelope(choices=[dict(finish_reason="stop", message=dict(content="NEED_DIALOGUE"))])
        )

    store.transport = httpx.MockTransport(wire)
    turn = run(lab, "later", "What did I do after that?")
    assert turn["outcome"] == "insufficient_evidence"
    assert turn["needs_dialogue"] and not turn["citations"]
    assert "NEED_DIALOGUE" not in str(turn)
    runtime.initialize()
    assert command(lab, "GET")["turns"] == [turn]
    assert submit(lab, "later", "What did I do after that?")["replayed"]
    assert calls == [1]


@pytest.mark.parametrize("field,wrong", [("owner_id", 47), ("course_id", "other"), ("revision", 2)])
def test_denied_continuation_does_not_create_an_empty_session(lab, field, wrong):
    store, _, _, scope = lab
    parent = run(lab)
    for prior in (parent["turn_id"], "unknown"):
        with pytest.raises(StudyError, match="TUTOR_TURN_NOT_FOUND") as exc:
            store.command(
                Command(
                    **(scope | {field: wrong}), operation="CREATE", prior_turn_id=prior, request_key="new"
                )
            )
        assert exc.value.status == 404
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM tutor_session").fetchone()["n"] == 1


def test_never_attaches_to_guidance_and_an_explicit_passage_has_no_parent_dialogue(lab):
    store, auth, runtime, _ = lab
    examples(lab)
    ordinary = run(lab, "ordinary", "The unrelated course question")
    use(lab, branch(lab, ordinary))
    command(lab, "TURN", text="Only this passage", anchor_ms=2500, passage_only=True, client_turn_id="short")
    runtime.execute(store.candidates()[0])
    assert auth.requests[-1]["dialogue"] == []
    topic = remember(lab, attempt_id="answer1")
    auth.change = lambda result: focused(result, next_action=dict(kind="question", text="Which direction?"))
    guided(lab, topic)
    runtime.execute(store.candidates()[0])
    final = command(lab, "GET")["turns"][-1]
    assert final["status"] == "completed" and final["guided"]
    assert ordinary["learner_text"] not in json.dumps(auth.requests[-1])
    with pytest.raises(StudyError, match="TUTOR_TURN_NOT_FOUND"):
        branch(lab, final, "no-coaching")


def test_failed_cancelled_or_invalid_parent_is_rejected_and_tombstone_purges_both_sessions(lab):
    store, auth, _, scope = lab
    parent = run(lab)
    child = branch(lab, parent)
    submit(lab, "cancelled")
    stopped = command(lab, "CANCEL", client_turn_id="cancelled")["turns"][-1]
    with pytest.raises(StudyError, match="TUTOR_TURN_NOT_FOUND"):
        branch(lab, stopped, "stopped")
    with pytest.raises(ValidationError):
        Command(**scope, operation="TURN", prior_turn_id=parent["turn_id"], client_turn_id="x", text="No")
    ordinary = Command(**scope, operation="CREATE", prior_turn_id=parent["turn_id"], request_key="x")
    with pytest.raises(StudyError, match="TUTOR_CONTINUATION_UNSUPPORTED"):
        TutorStore(store.dsn).command(ordinary)
    use(lab, child)
    with store.connect() as conn:
        conn.execute(
            "UPDATE tutor_session SET status='stale' WHERE session_id=%s",
            (child["continuation"]["session_id"],),
        )
    with pytest.raises(StudyError, match="TUTOR_TURN_NOT_FOUND"):
        submit(lab, "late")
    with store.connect() as conn:
        conn.execute("CREATE TABLE evidence_index(owner_id bigint,course_id text,state text)")
        conn.execute(
            "INSERT INTO evidence_index VALUES (%s,%s,'DELETED')", (scope["owner_id"], scope["course_id"])
        )
    store.purge_deleted()
    with store.connect() as conn:
        assert not conn.execute("SELECT 1 FROM tutor_session").fetchall()
        assert not conn.execute("SELECT 1 FROM tutor_turn").fetchall()
        assert conn.execute("SELECT count(*) AS n FROM tutor_personal_call").fetchone()["n"] == 1
    assert len(auth.requests) == 1
