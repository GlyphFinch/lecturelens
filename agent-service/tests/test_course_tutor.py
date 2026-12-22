"""PostgreSQL, local transport and invented course material. No model quality claims."""

import hashlib
import json
import os
import uuid

import httpx
import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from test_tutor import command, offline, run, submit  # noqa: F401
from test_tutor_flash import CHARGE, envelope

from lecturelens_agent.study.errors import StudyError
from lecturelens_agent.study.models import ModelCommand, ModelRegistry
from lecturelens_agent.study.store import StudyStore
from lecturelens_real_eval.tutor.contracts import Command
from lecturelens_real_eval.tutor.course import CourseTutor
from lecturelens_real_eval.tutor.course_answer import checked_answer
from lecturelens_real_eval.tutor.course_context import choose, label, timeline
from lecturelens_real_eval.tutor.personal import PersonalStore
from lecturelens_real_eval.tutor.store import HISTORY_PAGE


def line(i, text=None):
    return dict(
        evidence_id=hashlib.sha256(str(i).encode()).hexdigest(),
        start_ms=i * 1000,
        end_ms=(i + 1) * 1000,
        text=text or f"Step {i} now.",
        source_type="SUBTITLE",
    )


class Lecture:
    def __init__(self, scope):
        self.scope = scope.copy()
        self.rows = [line(i) for i in range(51)]
        self.actions, self.requests = [], []
        self.change = None
        self.lesson_text = None

    def read(self, scope, action="CHECK", **kw):
        if any(scope[k] != self.scope[k] for k in self.scope):
            raise StudyError("COURSE_UNAVAILABLE_OR_CHANGED")
        self.actions.append(action)
        if action == "TUTOR_TIMELINE":
            return dict(evidence=self.rows, complete=True)
        if action == "TUTOR_SEARCH":
            return dict(evidence=[self.rows[15 if kw["query"].startswith("How") else 31]])
        if action == "READ":
            return dict(evidence=[e for e in self.rows if e["evidence_id"] in kw["evidence_ids"]])
        if action == "TUTOR_FOCUS":
            return dict(evidence=[self.rows[2], self.rows[1], self.rows[3]])
        assert action == "CHECK"
        return dict(evidence=[])

    def wire(self, request):
        assert request.url == "https://api.deepseek.com/chat/completions"
        assert request.headers["Authorization"] == "Bearer private-synthetic-key"
        obj = json.loads(request.content)
        data = json.loads(obj["messages"][1]["content"])
        coach = data["coverage"] == "plan"
        adaptive = "response_schema" in data
        assert obj["response_format"]["type"] == ("json_object" if adaptive else "text")
        self.requests.append(data)
        ref, *_, text = data["speech"][0]
        result = dict(
            outcome="answered",
            steps=[dict(text="Check the first move.", support=[dict(ref=ref, quote=text)])],
        )
        if self.change:
            self.change(result)
        if adaptive:
            status, prior, reason = result["observation"].split(" ", 2)
            content = json.dumps(
                dict(
                    outcome="answered",
                    finding=getattr(self, "finding", None)
                    or {"gap": "error", "clarify": "uncertain", "transfer": "reasoned"}.get(status, status),
                    skill="condition",
                    technique=data["response_schema"]["properties"]["technique"]["enum"][0],
                    current=result["quote"],
                    previous=None if data["dialogue"] else prior,
                    sources=result["sources"],
                    action=result["next_action"],
                    instruction=result["instruction"],
                    reason=reason,
                )
            )
        elif coach and "next_action" in result:
            content = (
                f"[[{result['next_action']} {' '.join(map(str, result['sources']))}]]\n"
                f"{result['quote']}\n{result['instruction']}\n{result['observation']}"
            )
        elif "next_action" in result:
            content = json.dumps(result)
        else:
            content = self.lesson_text or f"[[{ref}]]\nCheck the first move."
        message = dict(content=content)
        if data.get("calculation") or (data["dialogue"] and data["dialogue"][-1].get("self_check")):
            assert obj["thinking"]["type"] == "enabled" and obj["reasoning_effort"] == "low"
        else:
            assert obj["thinking"]["type"] == "disabled" and "reasoning_effort" not in obj
        return httpx.Response(200, json=envelope(choices=[dict(finish_reason="stop", message=message)]))


@pytest.fixture
def lab():
    dsn = os.environ["AGENT_TEST_DATABASE_URL"]
    schema = "course_" + uuid.uuid4().hex
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    scoped = make_conninfo(dsn, options=f"-csearch_path={schema},public")
    registry = ModelRegistry(scoped, "this-is-the-offline-test-credential-secret")
    registry.initialize()
    StudyStore(scoped).initialize()
    scope = dict(owner_id=34, course_id="demo", revision=1)
    auth = Lecture(scope)
    owner = scope["owner_id"]
    cid = registry.command(
        ModelCommand(
            owner_id=owner,
            operation="SAVE",
            connection=dict(
                name="test",
                base_url="https://api.deepseek.com",
                api_key="private-synthetic-key",
                model_ids=["deepseek-flash"],
            ),
        )
    )["connection_id"]
    route = dict(connection_id=cid, model="deepseek-flash")
    registry.command(
        ModelCommand(owner_id=owner, operation="ROUTE", bindings=dict(decision=route, review=route))
    )
    store = PersonalStore(scoped, registry, 3, transport=httpx.MockTransport(auth.wire))
    runtime = CourseTutor(store, auth)
    runtime.initialize()
    scope["session_id"] = runtime.command(Command(**scope, operation="CREATE", request_key="course"))[
        "session"
    ]["session_id"]
    yield store, auth, runtime, scope
    runtime.close()
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_history_reads_questions_across_sessions_with_stable_boundaries_and_no_model_call(lab):
    store, auth, _, scope = lab
    assert command(lab, "LIST")["supports_history"]
    assert command(lab, "LIST")["supports_plan"]
    with store.connect() as conn:
        for i in range(HISTORY_PAGE + 2):
            conn.execute(
                """INSERT INTO tutor_session(session_id,owner_id,course_id,revision,engine,experiment)
                   VALUES(%s,%s,%s,%s,%s,%s)""",
                (f"s{i}", scope["owner_id"], scope["course_id"], 1, store.engine, store.experiment),
            )
            conn.execute(
                """INSERT INTO tutor_turn(turn_id,session_id,client_turn_id,ordinal,learner_text,status,socratic)
                   VALUES(%s,%s,'same',1,'关于 Python','completed',false)""",
                (f"t{i:03}", f"s{i}"),
            )
        conn.execute(
            """INSERT INTO tutor_turn(turn_id,session_id,client_turn_id,ordinal,learner_text,status,socratic)
               VALUES('z','s0','later',2,'Python 的 %_ 和 0','failed',false)"""
        )

    def search(query="", before=None):
        return command(lab, "HISTORY", history={"query": query, "before": before})

    first = search()
    assert len(first["questions"]) == HISTORY_PAGE and first["questions"][0]["turn_id"] == "z"
    assert first["next_before"] == first["questions"][-1]["turn_id"]
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO tutor_turn(turn_id,session_id,client_turn_id,ordinal,learner_text,status,socratic)
               VALUES('after','s0','last',3,'新问题','completed',false)"""
        )
    rest = search(before=first["next_before"])
    assert rest["next_before"] is None
    ids = [r["turn_id"] for r in first["questions"] + rest["questions"]]
    assert ids == ["z", *[f"t{i:03}" for i in reversed(range(HISTORY_PAGE + 2))]]
    assert search("  python 的 %_  ")["questions"] == [first["questions"][0]]
    assert set(first["questions"][0]) == {
        "session_id",
        "turn_id",
        "ordinal",
        "created_at",
        "status",
        "learner_text",
    }
    assert not search(before="absent")["questions"]
    assert not search("关于", "z")["questions"]
    assert auth.actions.count("CHECK") >= 2 and not auth.requests
    assert command(lab, "LIST")["personal"]["remaining"] == 3


def test_history_never_uses_out_of_scope_session_or_cursor_and_rechecks_deletions(lab, monkeypatch):
    store, auth, _, scope = lab
    turn = submit(lab)["turns"][0]
    with store.connect() as conn:
        for index, (owner, course, revision, engine, experiment, status) in enumerate(
            [
                (234, "demo", 1, store.engine, store.experiment, "active"),
                (34, "other", 1, store.engine, store.experiment, "active"),
                (34, "demo", 2, store.engine, store.experiment, "active"),
                (34, "demo", 1, "p8", store.experiment, "active"),
                (34, "demo", 1, store.engine, "previous", "active"),
                (34, "demo", 1, store.engine, store.experiment, "stale"),
            ]
        ):
            sid = f"foreign{index}"
            conn.execute(
                """INSERT INTO tutor_session(session_id,owner_id,course_id,revision,engine,experiment,status)
                   VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                (sid, owner, course, revision, engine, experiment, status),
            )
            conn.execute(
                """INSERT INTO tutor_turn(turn_id,session_id,client_turn_id,ordinal,learner_text,status,socratic)
                   VALUES(%s,%s,'x',1,'foreign','completed',false)""",
                (sid, sid),
            )
    page = command(lab, "HISTORY", history={})
    assert [r["turn_id"] for r in page["questions"]] == [turn["turn_id"]]
    assert not command(lab, "HISTORY", history={"before": "foreign0"})["questions"]
    original = store.history

    def revoke(cmd):
        page = original(cmd)
        auth.scope["revision"] = scope["revision"] + 1
        return page

    monkeypatch.setattr(store, "history", revoke)
    with pytest.raises(StudyError, match="COURSE_UNAVAILABLE_OR_CHANGED"):
        command(lab, "HISTORY", history={})
    auth.scope["revision"] = scope["revision"]
    with store.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS evidence_index(owner_id bigint, course_id text, state text)")
        conn.execute("INSERT INTO evidence_index VALUES(34,'demo','DELETED')")
    with pytest.raises(StudyError, match="COURSE_UNAVAILABLE_OR_CHANGED"):
        command(lab, "HISTORY", history={})
    assert not auth.requests


def test_course_complete_prior_sources_and_reload_without_another_charge(lab):
    store, auth, runtime, scope = lab
    result = run(lab)
    assert result["status"] == "completed", result
    assert result["coverage"] == "transcript" and result["citations"][0]["quotes"] == ["Step 0 now."]
    assert result["transcript"] == {"available": len(auth.rows), "included": len(auth.rows)}
    assert "private-synthetic" not in str(result) and "binding" not in str(result)
    assert len(auth.requests[0]["speech"]) == len(auth.rows)
    assert "TUTOR_SEARCH" not in auth.actions and auth.actions.count("TUTOR_TIMELINE") == 3
    assert submit(lab)["replayed"] and len(auth.requests) == 1
    assert run(lab, "next", "Why?")["status"] == "completed"
    assert auth.requests[1]["dialogue"][0]["answer"][0]["sources"] == [label(2, 0)]
    with store.connect() as conn:
        charges = conn.execute("SELECT peak_nano_usd FROM tutor_personal_call").fetchall()
    assert [c["peak_nano_usd"] for c in charges] == [CHARGE, CHARGE]
    personal = command(lab, "GET")["personal"]
    assert personal["remaining"] == 1
    today = personal["today"]
    assert today == dict(
        reserved=2, dispatched=2, reported=2, tokens=300, peak_nano_usd=2 * CHARGE, utc_date=today["utc_date"]
    )


def test_one_cue_can_support_different_points_after_publication_reload_and_followup(lab):
    _, auth, _, _ = lab
    auth.rows = [line(0, "Start here. The next"), line(1, "operation is optional.")]
    auth.lesson_text = "[[e101]]\nLocate the beginning.\n[[e102]]\nThen choose whether to continue."
    turn = run(lab)
    first, last = turn["citations"]
    assert first["quotes"] == ["Start here.", "The next"]
    assert first["quote_groups"] == [[0], [1]]
    assert last["quotes"] == ["operation is optional."] and "quote_groups" not in last
    assert command(lab, "GET")["turns"][-1]["citations"] == [first, last]
    auth.lesson_text = None
    run(lab, "follow", "Why is the next step optional?")
    points = auth.requests[-1]["dialogue"][0]["answer"]
    assert [p["sources"] for p in points] == [["e201"], ["e202"]]
    assert len(auth.requests) == 2


def test_daily_usage_distinguishes_no_send_and_previous_day_pending_for_this_owner(lab):
    store, _, _, scope = lab
    with store.connect() as conn:
        conn.execute("SET LOCAL timezone TO 'Pacific/Kiritimati'")
        conn.execute(
            """INSERT INTO tutor_personal_call(turn_id, owner_id, request_sha256,
                                              reserved_at, dispatched_at, received_at)
               VALUES ('pending', %s, 'unsettled', date_trunc('day',now(),'UTC') - interval '1 second',
                       now(), NULL), ('cancelled', %s, 'cancelled', now(), NULL, now()),
                      ('other', 99, 'other', now(), now(), NULL)""",
            (scope["owner_id"], scope["owner_id"]),
        )
        today = conn.execute("SELECT (now() AT TIME ZONE 'UTC')::date AS d").fetchone()["d"]
        debit = store.allowance(conn, scope["owner_id"])
    assert debit == {
        "today": dict(reserved=1, dispatched=0, reported=0, tokens=0, peak_nano_usd=0, utc_date=str(today)),
        "remaining": 2,
        "unsettled": True,
    }
    with store.connect() as conn:
        conn.execute("UPDATE tutor_personal_call SET received_at=now() WHERE turn_id='pending'")
    assert not command(lab, "LIST")["personal"]["unsettled"]


def test_passage_excludes_full_timeline_history_and_failed_assumptions(lab):
    store, auth, runtime, _ = lab
    run(lab)
    auth.actions.clear()
    command(lab, "TURN", text="Here?", anchor_ms=2456, passage_only=True, client_turn_id="focus")
    runtime.execute(store.candidates()[0])
    assert "TUTOR_TIMELINE" not in auth.actions and "TUTOR_SEARCH" not in auth.actions
    request = auth.requests[-1]
    assert not request["dialogue"] and len(request["speech"]) == 3 and request["coverage"] == "passage"
    assert request["playback_focus"]["ms"] == 2456


@pytest.mark.parametrize("marked", [False, True])
def test_interrupted_cancellation_keeps_the_debit_and_only_releases_proven_non_send(lab, marked):
    store, _, _, scope = lab
    turn = submit(lab)["turns"][0]
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO tutor_personal_call(turn_id, owner_id, request_sha256, dispatched_at)
               VALUES (%s,%s,'wire',CASE WHEN %s THEN now() END)""",
            (turn["turn_id"], scope["owner_id"], marked),
        )
    assert command(lab, "LIST")["personal"]["unsettled"]
    result = command(lab, "CANCEL", client_turn_id=turn["client_turn_id"])
    assert result["turns"][0]["status"] == "cancelled"
    assert not store.candidates()
    debit = command(lab, "LIST")["personal"]
    assert debit["unsettled"] is marked
    assert debit["remaining"] == 2 and debit["today"]["reserved"] == 1
    assert debit["today"]["dispatched"] == int(marked)


@pytest.mark.parametrize("variant", ["id", "quote", "empty", "forged", "missing", "refusal"])
def test_step_support_bound_to_exact_current_observation(variant):
    turn = {"ordinal": 2, "learner_text": "Why? And runtime?"}
    step = dict(text="Check the first move", support=[dict(ref=label(2, 0), quote="Step 0")])
    proposal = dict(outcome="answered", steps=[step], missing=["runtime?"])
    if variant == "id":
        step["support"][0]["ref"] = label(1, 0)
    elif variant == "quote":
        step["support"][0]["quote"] = "Step 1"
    elif variant == "empty":
        step["support"] = []
    elif variant == "forged":
        step["text"] += f" [{line(0)['evidence_id']}]"
    elif variant == "missing":
        proposal["missing"] = ["secret answer"]
    elif variant == "refusal":
        proposal["outcome"] = "insufficient_evidence"
    with pytest.raises(StudyError):
        checked_answer(json.dumps(proposal), [line(0), line(1)], turn)


def test_explicit_times_and_separated_hits_survive_long_lecture(lab):
    _, auth, _, scope = lab
    rows = timeline(auth, scope)
    turn = dict(ordinal=2, learner_text="How was it derived? What follows at 00:24?", anchor_ms=6500)
    previous = [dict(learner_text="How many?", cited=[rows[41]["evidence_id"]])]
    selected, at, searches = choose(rows, turn, previous, auth, scope, budget=1200)
    assert searches and at == 6500
    times = [r["start_ms"] // 1000 for r in selected]
    assert len(times) < len(rows) and times == sorted(set(times))
    assert {0, 5, 6, 7, 15, 24, 31, 41, 50} <= set(times)


def test_unsettled_send_blocks_other_conversations_even_after_restart(lab):
    store, auth, runtime, scope = lab
    auth.change = lambda _: (_ for _ in ()).throw(httpx.ReadTimeout("offline test"))
    assert run(lab)["error_code"] == "TUTOR_FLASH_TIMEOUT"
    personal = command(lab, "LIST")["personal"]
    assert personal["unsettled"]
    assert personal["today"]["dispatched"] == 1 and personal["today"]["reported"] == 0
    second = command(lab, "CREATE", request_key="replacement")["session"]
    scope.update(session_id=second["session_id"])
    assert (
        run((store, auth, CourseTutor(store, auth), scope))["error_code"] == "TUTOR_FLASH_UNRESOLVED_CHARGE"
    )
    assert len(auth.requests) == 1


def test_recheck_before_publishing_and_preserve_invalid_result(lab):
    store, auth, _, _ = lab
    auth.change = lambda result: auth.rows.__setitem__(0, line(0, "different"))
    submit(lab)
    lab[2].execute(store.candidates()[0])
    with pytest.raises(StudyError, match="TUTOR_SESSION_STALE"):
        command(lab, "GET")
    with store.connect() as conn:
        [row] = conn.execute("SELECT * FROM tutor_turn").fetchall()
    assert row["error_code"] == "COURSE_UNAVAILABLE_OR_CHANGED"
    assert row["checkpoint"]["phase"] == "received" and not row["answer"] and not row["citations"]
    assert not store.candidates()


def test_budget_cannot_be_reset_by_adding_another_session(lab):
    store, auth, _, scope = lab
    store.daily_calls = 1
    run(lab)
    second = command(lab, "CREATE", request_key="other")["session"]
    scope.update(session_id=second["session_id"])
    assert run(lab)["error_code"] == "TUTOR_DAILY_LIMIT" and len(auth.requests) == 1


def test_route_is_pinned_and_key_never_falls_back_to_another_owner(lab):
    store, auth, runtime, scope = lab
    submit(lab)
    store.registry.command(ModelCommand(owner_id=scope["owner_id"], operation="CLEAR_ROUTES"))
    runtime.execute(store.candidates()[0])
    assert command(lab, "GET")["turns"][0]["error_code"] == "MODEL_TUTOR_ROUTE_REQUIRED"
    assert not command(lab, "LIST")["personal"]["configured"]
    with pytest.raises(StudyError, match="MODEL_TUTOR_ROUTE_REQUIRED"):
        submit(lab, "second")
    assert not auth.requests


def test_literal_address_needs_one_matching_row_and_cannot_stitch_over_gaps():
    rows = [line(0, "On the first slide. Step."), line(9, "On the last slide. Step.")]
    turn = {"ordinal": 3, "learner_text": "Why?"}

    def cite(*support):
        return checked_answer(
            json.dumps(dict(outcome="answered", steps=[dict(text="At both ends", support=support)])),
            rows,
            turn,
        )

    answer, quotes, _ = cite(dict(quote="first slide"), dict(quote="last slide"))
    assert list(quotes) == [e["evidence_id"] for e in rows]
    assert all(f"[{eid}]" in answer["text"] for eid in quotes)
    for words in ("Step.", "slide. Step. On the", "", "different slide"):
        with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
            cite(dict(quote=words))
    _, specific, _ = cite(dict(quote="Step.", ref=label(3, 1)))
    assert specific == {rows[1]["evidence_id"]: ["Step."]}


def test_prepared_checkpoint_after_follow_up_resumes_once(lab):
    store, auth, runtime, scope = lab
    run(lab)
    submit(lab, "next", "Why?")
    candidate = store.candidates()[0]
    tid = candidate["turn_id"]
    with store.connect() as conn:
        session, turn = store.rows(conn, tid)
        checkpoint = runtime.prepare(session, turn, runtime.context(conn, session, turn))
        assert json.loads(checkpoint["messages"][-1]["content"])["dialogue"]
        store.checkpoint(conn, tid, checkpoint)
    CourseTutor(store, auth).execute(candidate)
    assert command(lab, "GET")["turns"][-1]["status"] == "completed"
    assert not store.candidates() and len(auth.requests) == 2


def test_another_account_cannot_read_or_charge_saved_connection(lab):
    store, auth, runtime, scope = lab
    other = {**scope, "owner_id": scope["owner_id"] + 1}
    with store.connect() as conn:
        with pytest.raises(StudyError, match="MODEL_TUTOR_ROUTE_REQUIRED"):
            store.route(conn, other["owner_id"])
    with pytest.raises(StudyError):
        runtime.command(Command(**other, operation="GET"))
    with pytest.raises(StudyError):
        submit((store, auth, runtime, other))
    assert not auth.requests and not store.candidates()


def test_one_verbatim_sentence_can_cross_multiple_touching_cuts():
    rows = [line(0, "Start on"), line(1, "the first"), line(2, "item now."), line(3, "Another item")]
    proposal = dict(
        outcome="answered", steps=[dict(text="Try it.", support=[dict(quote="on the first item")])]
    )
    turn = {"ordinal": 1, "learner_text": "Show how"}
    answer, quotes, _ = checked_answer(json.dumps(proposal), rows, turn)
    assert list(quotes.values()) == [["on"], ["the first"], ["item"]]
    assert list(quotes) == [e["evidence_id"] for e in rows[:3]]
    assert answer["text"].count("[") == 3
    rows[1]["source_type"] = "OCR"
    with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
        checked_answer(json.dumps(proposal), rows, turn)


def test_joint_repeated_speech_requires_a_unique_non_overlapping_ordered_address():
    rows = [line(0, "Call. End."), line(1, "Run. Return."), line(2, "Call. Run. Return.")]
    turn = {"ordinal": 1, "learner_text": "Which?"}

    def address(*words):
        step = dict(text="This is the sequence.", support=[dict(quote=w) for w in words])
        return checked_answer(json.dumps(dict(outcome="answered", steps=[step])), rows, turn)

    _, quotes, _ = address("Call.", "Return.")
    assert quotes == {rows[2]["evidence_id"]: ["Call.", "Return."]}
    for words in [("Return.", "Call."), ("Run.", "Return."), ("Run.", "Run."), ("Run.", "un.")]:
        with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
            address(*words)


def test_socratic_does_not_receive_instructions_to_give_the_conclusion(lab):
    store, auth, runtime, _ = lab
    auth.lesson_text = "[[e101]]\nWhich quantity would you check first?"
    command(lab, "TURN", client_turn_id="check", text="帮我想一想", socratic=True)
    runtime.execute(store.candidates()[0])
    with store.connect() as conn:
        state = conn.execute("SELECT checkpoint FROM tutor_turn WHERE client_turn_id='check'").fetchone()[
            "checkpoint"
        ]
    system = state["messages"][0]["content"]
    assert "Do not show the correction" in system and "include it in full" not in system
    assert "EACH teaching point" not in system
    assert "reply_instructions" not in auth.requests[-1]
    assert "下一步推断" in system and "不给判断或做法" in system and "直接解答" not in system
    assert "不给中间步骤或结果" in system
    assert command(lab, "GET")["turns"][0]["outcome"] == "socratic_prompt"
    auth.lesson_text = "[[e201]]\nCheck the units before comparing."
    command(lab, "TURN", client_turn_id="back", text="我查了高度。请讲解。", socratic=False)
    runtime.execute(store.candidates()[0])
    assert auth.requests[-1]["dialogue"][0]["self_check"] is True
    assert command(lab, "GET")["turns"][-1]["outcome"] == "answered"


def test_reference_is_separate_from_the_course_and_requires_both_sources(lab):
    _, auth, _, _ = lab
    auth.rows[0] = line(0, "You cannot free a null pointer.")
    first = run(lab, "rule", "Why can't we free NULL?")
    assert first["reference_check"] == "c11-free-null"
    assert auth.requests[0]["reference_check"]["source"] == "WG14 N1570 §7.22.3.3 ¶2"
    assert first["citations"][0]["quotes"] == [auth.rows[0]["text"]]
    assert command(lab, "GET")["turns"][0]["reference_check"] == first["reference_check"]
    assert len(auth.requests) == 1
    assert run(lab, "next", "那空指针呢？")["reference_check"] == first["reference_check"]
    assert "reference_check" not in run(lab, "other", "What about iteration?")


def test_question_cannot_supply_its_own_standard_or_introduce_one_into_a_hint(lab):
    _, auth, _, _ = lab
    assert "reference_check" not in run(lab, "first", "free(NULL)?")
    auth.rows[0] = line(0, "free a null pointer.")
    run(lab, "hint", "free(NULL)?", True)
    assert all("reference_check" not in request for request in auth.requests)


def test_committed_turn_wakes_local_worker_but_replay_does_not(lab):
    store, auth, runtime, _ = lab
    submit(lab)
    assert runtime.wake.is_set()
    runtime.wake.clear()
    assert submit(lab)["replayed"]
    assert not runtime.wake.is_set()
    assert len(store.candidates()) == 1 and not auth.requests


def test_calculation_is_recoverable_and_independent_of_the_generated_answer(lab):
    _, auth, _, _ = lab
    auth.lesson_text = "[[e101]]\nI got 19."
    question = "Check `7*3+2`."
    first = run(lab, "calculation", question)
    assert first["answer"].startswith("I got 19.")
    assert first["calculation"] == {"expression": "7*3+2", "value": 23}
    assert command(lab, "GET")["turns"][0]["calculation"] == first["calculation"]
    assert len(auth.requests) == 1
