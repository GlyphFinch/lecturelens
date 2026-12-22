"""The default single exercise should leave the next inference to the learner."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
import test_study
from test_single import start
from test_study import read
from test_study_attempts import save

from lecturelens_agent.study.contracts import StudyCommand
from lecturelens_agent.study.errors import StudyError
from lecturelens_agent.study.single import GUIDANCE_VERSION
from lecturelens_agent.study.store import RunStopped

setup = test_study.setup


@pytest.fixture
def submission(setup, monkeypatch):
    monkeypatch.setenv("STUDY_FEEDBACK_ENABLED", "true")
    store, _, _, scope = setup
    run = start(setup)
    practice = (
        store,
        scope
        | dict(run_id=run["run_id"], artifact_id=read(setup)["artifact"]["artifact_id"], question_index=0),
    )
    answer = save(practice)

    def request(key="f", attempt=answer, approval=False):
        return store.command(
            StudyCommand(
                **practice[1],
                operation="START_FEEDBACK",
                attempt_id=attempt["attempt_id"],
                request_key=key,
                approval_required=approval,
            ),
            "mock",
        )

    return practice, request


def test_one_assessment_per_answer_even_across_tabs_and_restart(setup, submission, monkeypatch):
    practice, request = submission
    store, authority, runtime, _ = setup
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(request, ["tab-a", "tab-b"])
    assert first["run"] == second["run"]
    run = next(r for r in store.candidates() if r["run_id"] == first["run"]["run_id"])
    assert run["status"] == "queued_coach_v1"
    from lecturelens_agent.study.feedback_store import feedback_source

    data = feedback_source(store, run)
    assert set(data["question"]) == {"question", "evidence_ids", "guidance_version"}
    assert data["question"]["guidance_version"] == GUIDANCE_VERSION
    persist = store.save_tool
    calls = []
    send = runtime.provider.exercise

    def observe(messages, schemas, timeout, *, review):
        assert review
        calls.append(json.loads(messages[-1]["content"]))
        return send(messages, schemas, timeout, review=review)

    def crash(*args, **kwargs):
        assert kwargs["feedback"]
        raise RunStopped()

    monkeypatch.setattr(store, "save_tool", crash)
    monkeypatch.setattr(runtime.provider, "exercise", observe)
    authority.reads.clear()
    runtime.execute(run)
    assert request("recover")["run"]["status"] == "running"
    newer = save(practice, "edited", 1, "A different answer")
    monkeypatch.setattr(store, "save_tool", persist)
    runtime.execute(run)
    view = request("open")
    assert view["feedback"]["answer_text"] == "My actual answer"
    assert view["feedback"]["content"]["policy"] == f"single_guidance_v{GUIDANCE_VERSION}"
    assert view["run"]["model_calls"] == len(calls) == 1
    assert set(calls[0]) == {"answer", "question", "course"}
    assert isinstance(calls[0]["question"], str)
    assert "SEARCH" not in authority.reads
    assert request("second", newer)["run"]["run_id"] != run["run_id"]


def test_coach_approval_cannot_be_bypassed(setup, submission):
    _, request = submission
    store, _, runtime, scope = setup
    rid = request(approval=True)["run"]["run_id"]

    def execute():
        runtime.execute(next(row for row in store.candidates() if row["run_id"] == rid))

    execute()
    view = request(approval=True)
    assert view["run"]["status"] == "awaiting_approval"
    assert not view["feedback"]
    with pytest.raises(StudyError):
        request("other")
    store.command(
        StudyCommand(
            **scope,
            run_id=rid,
            operation="DECIDE_APPROVAL",
            request_key="decision",
            approval_decision="approve",
        ),
        "mock",
    )
    execute()
    assert request(approval=True)["feedback"]["answer_version"] == 1


@pytest.mark.parametrize(
    "case,expected",
    [
        ("quote", "MODEL_FEEDBACK_CONTRACT"),
        ("scope", "EVIDENCE_SCOPE_MISMATCH"),
        ("method", "EVIDENCE_SCOPE_MISMATCH"),
        ("timeout", "MODEL_TIMEOUT"),
        ("cancel", "USER_CANCELLED"),
        ("missing", None),
        ("changed", "COURSE_UNAVAILABLE_OR_CHANGED"),
    ],
)
def test_coach_failure_boundaries(setup, submission, monkeypatch, case, expected):
    _, request = submission
    store, authority, runtime, scope = setup
    rid = request()["run"]["run_id"]
    send = runtime.provider.exercise

    def respond(*args, **kwargs):
        result = send(*args, **kwargs)
        item = result["calls"][0]
        if case == "quote":
            item["arguments"]["learner_quote"] = "invented"
        elif case == "scope":
            item["arguments"]["sources"] = ["s999"]
        elif case == "method":
            item["arguments"]["method_quote"] = "invented"
        elif case == "timeout":
            raise StudyError("MODEL_TIMEOUT")
        elif case == "cancel":
            store.command(StudyCommand(**scope, operation="CANCEL", run_id=rid), "mock")
        elif case == "missing":
            return {"calls": [{"name": "missing_evidence", "arguments": {"reason": "untrusted"}}]}
        elif case == "changed":
            authority.valid = False
        return result

    monkeypatch.setattr(runtime.provider, "exercise", respond)
    runtime.execute(next(row for row in store.candidates() if row["run_id"] == rid))
    view = request()
    assert view["run"]["error_code"] == expected
    assert view["run"]["model_calls"] == 1
    if case == "missing":
        assert view["feedback"]["content"]["kind"] == "insufficient_evidence"
        assert "untrusted" not in json.dumps(view["feedback"])
    else:
        assert view["feedback"] is None
    if case in ("timeout", "cancel"):
        assert view["run"]["resend_blocked"]
        assert read(setup)["feedback_runs"][0]["resend_blocked"]
        assert request("new-tab")["run"]["run_id"] == rid


def test_no_fresh_charge_after_expired_crash(setup, submission, monkeypatch):
    store, _, runtime, _ = setup
    _, request = submission
    rid = request()["run"]["run_id"]

    def stopped(*args, **kwargs):
        raise RunStopped()

    monkeypatch.setattr(runtime.provider, "exercise", stopped)

    def resume():
        runtime.execute(next(r for r in store.candidates() if r["run_id"] == rid))

    resume()
    with store.connect() as conn:
        conn.execute("UPDATE study_run SET deadline=now()-interval '1 second' WHERE run_id=%s", (rid,))
    resume()
    view = request("new-tab")
    assert view["run"]["run_id"] == rid
    assert view["run"]["status"] == "budget_exceeded"
    assert view["run"]["resend_blocked"]
    assert view["run"]["model_calls"] == 1


def test_can_resume_after_cancelling_before_provider_reservation(setup, submission):
    store, _, _, scope = setup
    _, request = submission
    rid = request()["run"]["run_id"]
    view = store.command(StudyCommand(**scope, run_id=rid, operation="CANCEL"), "mock")
    assert not view["run"]["resend_blocked"]
    assert request("new-tab")["run"]["run_id"] != rid
