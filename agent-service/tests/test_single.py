import json

import pytest
import test_study
from test_study import read
from test_study_approval import decision
from test_study_attempts import save

from lecturelens_agent.study.contracts import StudyCommand
from lecturelens_agent.study.errors import StudyError
from lecturelens_agent.study.store import RunStopped

setup = test_study.setup


def start(setup, **options):
    store, _, runtime, scope = setup
    result = store.command(
        StudyCommand(
            **scope,
            operation="START",
            request_key="single",
            goal="Explain the stopping condition",
            practice_format="single",
            **options,
        ),
        "mock",
    )
    run = next(r for r in store.candidates() if r["run_id"] == result["run"]["run_id"])
    assert run["status"] == "queued_single_v1"
    runtime.execute(run)
    return run


def test_private_solution_and_revision_history(setup):
    store, _, runtime, scope = setup
    run = start(setup, approval_required=True)
    view = read(setup)
    assert view["run"]["status"] == "awaiting_approval"
    assert view["artifact"] is None
    assert "answer_points" not in json.dumps(view, default=str)
    with pytest.raises(StudyError):
        read(setup, "ANSWERS")
    with pytest.raises(StudyError):
        test_study.start(setup)
    decision(setup)
    runtime.execute(next(r for r in store.candidates() if r["run_id"] == run["run_id"]))
    view = read(setup)
    assert view["run"]["model_calls"] == 2
    assert len(view["artifact"]["questions"]) == 1
    assert "answer_points" not in json.dumps(view, default=str)
    assert "answer_points" not in json.dumps(read(setup, "EVENTS"), default=str)
    practice = (
        store,
        dict(**scope, run_id=run["run_id"], artifact_id=view["artifact"]["artifact_id"], question_index=0),
    )
    save(practice)
    assert read(setup, "ANSWERS")["questions"][0]["answer_points"]
    assert save(practice, "edit", 1, "Revised")["version"] == 2


@pytest.mark.parametrize(
    "failure,code,paid",
    [
        ("missing", None, 1),
        ("unknown", "EVIDENCE_SCOPE_MISMATCH", 1),
        ("reject", "SINGLE_EXERCISE_REJECTED", 2),
        ("multiple", "MODEL_TOOL_CONTRACT", 1),
        ("cancel", "USER_CANCELLED", 1),
        ("deleted", "COURSE_UNAVAILABLE_OR_CHANGED", 2),
    ],
)
def test_stops_without_repair(setup, monkeypatch, failure, code, paid):
    store, authority, runtime, scope = setup
    seen = []

    def respond(messages, schemas, timeout, *, review):
        seen.append(json.loads(messages[-1]["content"]))
        if review:
            assert set(seen[-1]) == {"goal", "question", "course"}
            assert list(seen[-1]["course"]) == ["s2"]
            if failure == "deleted":
                authority.valid = False
            return {"calls": [{"name": "reject_problem", "arguments": {"reason": "ambiguous"}}]}
        if failure == "cancel":
            store.command(
                StudyCommand(**scope, operation="CANCEL", run_id=read(setup)["run"]["run_id"]), "mock"
            )
        if failure == "missing":
            return {"calls": [{"name": "missing_evidence", "arguments": {"reason": "unrelated"}}]}
        return {
            "calls": [
                {
                    "name": "set_problem",
                    "arguments": {
                        "question": "What condition?",
                        "sources": ["s99" if failure == "unknown" else "s2"],
                    },
                }
            ]
            * (2 if failure == "multiple" else 1)
        }

    monkeypatch.setattr(runtime.provider, "exercise", respond)
    start(setup)
    view = read(setup)
    assert len(seen) == paid
    assert view["run"]["error_code"] == code
    if code:
        assert view["artifact"] is None
    else:
        assert view["artifact"]["kind"] == "insufficient_evidence"


def test_strict_selection_and_recovery_replay(setup, monkeypatch):
    store, authority, runtime, _ = setup
    original = authority.read

    def scoped(scope, *args, **kwargs):
        return original(scope, *args, **kwargs) | {"learning_scope": scope["learning_scope"]}

    monkeypatch.setattr(authority, "read", scoped)
    persist = store.save_tool

    def crash(*args, **kwargs):
        if kwargs.get("artifact"):
            raise RunStopped()
        return persist(*args, **kwargs)

    monkeypatch.setattr(store, "save_tool", crash)
    calls = []
    exercise = runtime.provider.exercise

    def count(*a, **kw):
        calls.append(kw["review"])
        return exercise(*a, **kw)

    monkeypatch.setattr(runtime.provider, "exercise", count)
    run = start(
        setup,
        learning_scope=dict(version=1, revision=1, kind="segments", policy="strict", evidence_ids=["e2"]),
    )
    assert read(setup)["run"]["status"] == "running"
    monkeypatch.setattr(store, "save_tool", persist)
    runtime.execute(run)
    view = read(setup)
    assert calls == [False, True]
    assert view["run"]["tool_calls"] == 2
    assert "SEARCH" not in authority.reads
    assert view["artifact"]["evidence_ids"] == ["e2"]


def test_concurrent_cold_checkpoint_setup(setup):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from uuid import uuid4

    from psycopg.conninfo import make_conninfo

    store, authority, runtime, _ = setup
    barrier = Barrier(2)

    def initialize(schema):
        dsn = make_conninfo(store.dsn, options=f"-csearch_path={schema},public -cstatement_timeout=10000")
        cold = test_study.StudyStore(dsn)
        barrier.wait(timeout=10)
        test_study.StudyRuntime(cold, authority, runtime.provider).initialize()
        with cold.connect() as conn:
            assert conn.execute("select count(*) AS n from checkpoint_migrations").fetchone()["n"] > 0

    schemas = ["cold_" + uuid4().hex for _ in range(2)]
    with store.connect() as conn:
        for schema in schemas:
            conn.execute("create schema " + schema)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(initialize, schemas))
    finally:
        with store.connect() as conn:
            for schema in schemas:
                conn.execute("drop schema " + schema + " cascade")


def test_only_expanded_search_accepts_more_than_one_page():
    from pydantic import ValidationError

    from lecturelens_agent.study.evidence_contract import NEIGHBORS, READ_PAGE, CourseResult

    scope = dict(owner_id=42, course_id="course", revision=1)
    data = test_study.Authority().read(scope, "SEARCH", evidence_ids=[f"e{i}" for i in range(READ_PAGE + 1)])
    with pytest.raises(ValidationError):
        CourseResult.model_validate(data)
    assert (
        len(CourseResult.model_validate(data, context={"tutor_strategy": NEIGHBORS}).evidence)
        == READ_PAGE + 1
    )
