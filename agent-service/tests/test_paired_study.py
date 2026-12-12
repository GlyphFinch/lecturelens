"""One paired grant, real PostgreSQL and ASGI, no external model or Java requests."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from test_study import Authority
from test_study_attempts import save
from test_tutor import offline  # noqa: F401
from test_tutor_light import lab as light_lab  # noqa: F401
from test_tutor_trial import receipt  # noqa: F401

from lecturelens_agent import app as base
from lecturelens_agent.study.acceptance_cost import DEVELOPMENT_AGENT
from lecturelens_agent.study.authority import COMMAND_PATH, signature
from lecturelens_agent.study.contracts import StudyCommand
from lecturelens_agent.study.models import ModelRegistry
from lecturelens_agent.study.provider import MockProvider
from lecturelens_agent.study.runtime import StudyRuntime
from lecturelens_agent.study.store import RunStopped, StudyError, StudyStore
from lecturelens_real_eval.tutor import app
from lecturelens_real_eval.tutor.trial import PairedAuthorization


@pytest.fixture
def paired(receipt, monkeypatch):  # noqa: F811
    old, _, grant, path = receipt
    paired = PairedAuthorization.model_validate(
        grant.model_dump()
        | dict(
            version="lecturelens-light-study-trial-v2",
            mode="real",
            study_candidate=DEVELOPMENT_AGENT,
            study_request_limit=3,
        )
    )
    path.write_text(paired.model_dump_json())
    for key, value in {
        "TUTOR_WITH_REAL_STUDY": "true",
        "TUTOR_ENGINE": "light",
        "TUTOR_PROVIDER": "deepseek-flash",
        "TUTOR_ENABLED": "true",
        "TUTOR_FLASH_API_KEY": "synthetic-never-sent",
        "STUDY_AGENT_ENABLED": "true",
        "STUDY_FEEDBACK_ENABLED": "true",
        "AGENT_LLM_MODE": "real",
        "AGENT_DATABASE_URL": old.dsn,
        "AGENT_JAVA_BASE_URL": "http://127.0.0.1:1",
        "AGENT_LLM_BASE_URL": "http://localhost:11434",
        "AGENT_LLM_MODEL": "offline",
    }.items():
        monkeypatch.setenv(key, value)
    provider = MockProvider()
    monkeypatch.setattr(ModelRegistry, "client", lambda *_: provider)
    monkeypatch.setattr(base, "course_authority", lambda *_: Authority())
    # Drive the actual queue explicitly so stop/recovery races are reproducible.
    monkeypatch.setattr(StudyRuntime, "start", lambda _: None)
    return grant.scope.model_dump(), provider, path


def client():
    return TestClient(app.create_app(retriever=object(), secret="s" * 32))


def session(store, scope, key="session"):
    result = store.command(StudyCommand(**scope, operation="CREATE_SESSION", request_key=key), "real")
    return scope | dict(session_id=result["session_id"])


def practice(scope, fmt="single"):
    return StudyCommand(
        **scope, operation="START", request_key="exercise", goal="Why stop?", practice_format=fmt
    )


def send(api, command, path=COMMAND_PATH):
    stamp = str(int(time.time()))
    body = command.model_dump_json().encode()
    return api.post(
        path,
        content=body,
        headers={
            "X-LectureLens-Timestamp": stamp,
            "X-LectureLens-Signature": signature("s" * 32, stamp, body, path),
        },
    )


def test_only_authorized_student_course_revision_and_workflow_can_queue(paired):
    scope, _, _ = paired
    with client() as api:
        runtime = api.app.state.study
        assert runtime.provider.mode == "real"
        assert api.app.state.tutor.store.grant.scope.model_dump() == scope
        store = runtime.store
        for change in (dict(owner_id=302), dict(course_id="foreign"), dict(revision=2)):
            response = send(api, practice(session(store, scope | change)))
            assert response.status_code == 409 and response.json()["detail"] == "MODEL_TRIAL_SCOPE"
        own = session(store, scope)
        assert send(api, practice(own, "open")).json()["detail"] == "MODEL_TRIAL_SINGLE_ONLY"
        assert not store.candidates()
        assert send(api, practice(own)).status_code == 200
        assert len(store.candidates()) == 1


def test_session_race_restart_and_three_calls_keep_revisions_readable(paired, monkeypatch):
    scope, provider, _ = paired
    sent = []
    exercise = provider.exercise

    def count(messages, schemas, *args, **kwargs):
        sent.append(schemas[0]["function"]["name"])
        return exercise(messages, schemas, *args, **kwargs)

    monkeypatch.setattr(provider, "exercise", count)
    with client() as api:
        store = api.app.state.study.store
        tabs = [session(store, scope, key) for key in ("one", "two")]

        def start(tab):
            try:
                return store.command(practice(tab), "real")["run"]["run_id"]
            except StudyError as error:
                return error.code

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(start, tabs))
        (run,) = store.candidates()
        assert sorted(results) == sorted([run["run_id"], "MODEL_TRIAL_BUSY"])
        (own,) = [tab for tab in tabs if tab["session_id"] == run["session_id"]]
        assert start(own) == run["run_id"]
        plain = StudyStore(store.dsn)
        assert run["run_id"] not in {r["run_id"] for r in plain.candidates()}
        with pytest.raises(RunStopped):
            plain.claim(run["run_id"], "other", 60)
        api.app.state.study.execute(run)
        view = store.command(StudyCommand(**own, operation="READ"), "real")
        assert view["run"]["status"] == "succeeded", view["run"]["error_code"]
        source = own | dict(
            run_id=run["run_id"], artifact_id=view["artifact"]["artifact_id"], question_index=0
        )
        first = save((store, source))
        assert start(session(store, scope, "no-room-for-solution")) == "MODEL_TRIAL_LIMIT"
        feedback = StudyCommand(
            **source, operation="START_FEEDBACK", request_key="hint", attempt_id=first["attempt_id"]
        )
        rid = store.command(feedback, "real")["run"]["run_id"]
    with client() as api:
        runtime = api.app.state.study
        store = runtime.store
        (pending,) = store.candidates()
        runtime.execute(pending)
        assert sent == ["set_problem", "solve_problem", "guide_answer"]
        assert store.command(feedback, "real")["run"]["run_id"] == rid
        updated = save((store, source), "edit", 1, "My revision")
        with pytest.raises(StudyError, match="MODEL_TRIAL_LIMIT"):
            store.command(
                feedback.model_copy(update={"request_key": "next", "attempt_id": updated["attempt_id"]}),
                "real",
            )
        history = store.command(StudyCommand(**own, operation="READ"), "real")
        assert history["feedback_runs"][0]["feedback"]["answer_version"] == 1
        assert history["attempts"][0]["version"] == 2
        with store.connect() as conn:
            assert conn.execute("SELECT count(completed_at) AS n FROM trial_study_call").fetchone()["n"] == 3
            assert conn.execute("SELECT count(*) AS n FROM tutor_flash_call").fetchone()["n"] == 0


@pytest.mark.parametrize("stop", ["stop_code='REVOKED'", "expires_at=now()"])
def test_operator_stop_between_problem_and_solution(paired, monkeypatch, stop):
    scope, provider, _ = paired
    with client() as api:
        runtime = api.app.state.study
        store = runtime.store
        exercise = provider.exercise
        sent = []

        def revoke(*args, **kwargs):
            sent.append(True)
            with store.connect() as conn:
                conn.execute("UPDATE tutor_flash_trial SET " + stop)
            return exercise(*args, **kwargs)

        monkeypatch.setattr(provider, "exercise", revoke)
        own = session(store, scope)
        store.command(practice(own), "real")
        runtime.execute(store.candidates()[0])
        view = store.command(StudyCommand(**own, operation="READ"), "real")
        assert view["run"]["error_code"] == "MODEL_TRIAL_CLOSED"
        assert view["artifact"] is None and len(sent) == 1
        with pytest.raises(StudyError, match="MODEL_TRIAL_CLOSED"):
            store.command(practice(session(store, scope, "new")), "real")


def test_unknown_call_stops_all_tabs_after_restart_and_no_unpaired_fallback(paired, monkeypatch):
    scope, provider, _ = paired

    def timeout(*args, **kwargs):
        raise StudyError("MODEL_TIMEOUT")

    monkeypatch.setattr(provider, "exercise", timeout)
    with client() as api:
        runtime = api.app.state.study
        own = session(runtime.store, scope)
        runtime.store.command(practice(own), "real")
        runtime.execute(runtime.store.candidates()[0])
    with client() as api:
        store = api.app.state.study.store
        assert store.command(practice(own), "real")["run"]["error_code"] == "MODEL_TIMEOUT"
        with pytest.raises(StudyError, match="MODEL_TRIAL_PENDING"):
            store.command(practice(session(store, scope, "new")), "real")
    monkeypatch.delenv("TUTOR_WITH_REAL_STUDY")
    monkeypatch.delenv("TUTOR_ENABLED")
    with pytest.raises(RuntimeError, match="TUTOR_STUDY_GRANT_REQUIRED"), client():
        pytest.fail("a plain worker must not inherit the paired instance")


def test_study_candidate_is_checked_before_opening_trial(paired):
    _, _, path = paired
    path.write_text(path.read_text().replace(DEVELOPMENT_AGENT, "another-build"))
    with pytest.raises(RuntimeError, match="TUTOR_STUDY_BUILD_CHANGED"), client():
        pytest.fail("wrong Study build")


def test_deleted_run_and_older_database_snapshot_do_not_replenish_allowance(paired):
    scope, _, _ = paired
    with client() as api:
        runtime = api.app.state.study
        store = runtime.store
        listing = StudyCommand(**scope, operation="LIST")
        assert send(api, listing).json()["study_trial"] == {
            "calls_left": 3,
            "practice_calls": 2,
            "feedback_calls": 1,
        }
        foreign = listing.model_copy(update={"owner_id": 472})
        assert send(api, foreign).json()["study_trial"] == {"blocked": "MODEL_TRIAL_SCOPE"}
        own = session(store, scope)
        store.command(practice(own), "real")
        runtime.execute(store.candidates()[0])
        with store.connect() as conn:
            conn.execute("DELETE FROM study_run WHERE session_id=%s", (own["session_id"],))
        assert send(api, listing).json()["study_trial"]["calls_left"] == 1
        # Simulate the pre-request ledger on this isolated schema. External intent files survive.
        with store.connect() as conn:
            conn.execute("DELETE FROM trial_study_call")
        assert send(api, listing).json()["study_trial"] == {"blocked": "MODEL_TRIAL_PENDING"}
        with pytest.raises(StudyError, match="MODEL_TRIAL_PENDING"):
            store.command(practice(own), "real")


def test_preexisting_run_cannot_be_claimed_or_charged_by_paired_worker(paired):
    scope, _, _ = paired
    with client() as api:
        store = api.app.state.study.store
        other = StudyStore(store.dsn)
        old = session(other, scope | {"owner_id": 302})
        rid = other.command(practice(old), "real")["run"]["run_id"]
        assert not store.candidates()
        with pytest.raises(RunStopped):
            store.claim(rid, "wrong-worker", 60)
        assert other.command(practice(old), "real")["run"]["status"] == "queued"
        assert (
            store.command(StudyCommand(**scope, operation="LIST"), "real")["study_trial"]["calls_left"] == 3
        )


def test_interrupted_publication_replays_settled_calls_without_new_slots(paired, monkeypatch):
    scope, provider, _ = paired
    with client() as api:
        runtime = api.app.state.study
        store = runtime.store
        own = session(store, scope)
        store.command(practice(own), "real")
        persist = store.save_tool

        def crash(*args, **kwargs):
            if kwargs.get("artifact"):
                raise RunStopped()
            return persist(*args, **kwargs)

        monkeypatch.setattr(store, "save_tool", crash)
        runtime.execute(store.candidates()[0])
        view = store.command(StudyCommand(**own, operation="READ"), "real")
        assert view["run"]["status"] == "running"
        assert view["study_trial"]["calls_left"] == 1
    with client() as api:
        runtime = api.app.state.study
        monkeypatch.setattr(provider, "exercise", lambda *a, **kw: pytest.fail("already observed"))
        runtime.execute(runtime.store.candidates()[0])
        view = runtime.store.command(StudyCommand(**own, operation="READ"), "real")
        assert view["run"]["status"] == "succeeded"
        assert view["study_trial"]["calls_left"] == 1


def test_cancel_before_and_during_model_dispatch(paired, monkeypatch):
    scope, provider, _ = paired
    with client() as api:
        runtime = api.app.state.study
        store = runtime.store
        own = session(store, scope)
        rid = store.command(practice(own), "real")["run"]["run_id"]
        cancelled = store.command(StudyCommand(**own, operation="CANCEL", run_id=rid), "real")
        assert cancelled["study_trial"]["calls_left"] == 3
        next_tab = session(store, scope, "next")
        next_id = store.command(practice(next_tab), "real")["run"]["run_id"]
        exercise = provider.exercise

        def cancel(*args, **kwargs):
            store.command(StudyCommand(**next_tab, operation="CANCEL", run_id=next_id), "real")
            return exercise(*args, **kwargs)

        monkeypatch.setattr(provider, "exercise", cancel)
        runtime.execute(store.candidates()[0])
        view = store.command(StudyCommand(**next_tab, operation="READ"), "real")
        assert view["run"]["status"] == "cancelled" and view["artifact"] is None
        assert view["study_trial"] == {"blocked": "MODEL_TRIAL_PENDING"}


@pytest.mark.parametrize("operation", ["DISCOVER", "PROBE"])
def test_trial_does_not_dispatch_unmetered_model_checks(paired, monkeypatch, operation):
    from lecturelens_agent.study.models import ModelCommand

    scope, _, _ = paired
    with client() as api:
        monkeypatch.setattr(api.app.state.models, "network", lambda *_: pytest.fail("unexpected dispatch"))
        command = ModelCommand(owner_id=scope["owner_id"], operation=operation, connection_id="x", version=1)
        response = send(api, command, "/internal/v1/models/command")
        assert response.status_code == 409 and response.json()["detail"] == "MODEL_TRIAL_SCOPE"
