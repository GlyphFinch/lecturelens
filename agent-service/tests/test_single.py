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
    for public in (view, read(setup, "EVENTS")):
        for field in (
            "answer_points",
            "step_evidence_ids",
            "principle_evidence_ids",
            "method_excerpt",
            "step_excerpts",
            "guidance_version",
        ):
            assert field not in json.dumps(public, default=str)
    practice = (
        store,
        dict(**scope, run_id=run["run_id"], artifact_id=view["artifact"]["artifact_id"], question_index=0),
    )
    save(practice)
    solution = read(setup, "ANSWERS")["questions"][0]
    assert solution["answer_points"]
    assert solution["step_evidence_ids"] == [solution["principle_evidence_ids"], []]
    assert solution["method_excerpt"]["quote"] == solution["answer_points"][0]
    assert solution["step_excerpts"] == [[solution["method_excerpt"]], []]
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
            assert seen[-1]["course"] == seen[0]["course"]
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
                        "givens": "An algorithm.",
                        "decision": "What condition?",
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


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14])
def test_strict_selection_and_recovery_replay(setup, monkeypatch, version):
    from lecturelens_agent.study import single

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
    current = single.SOLUTION_VERSION
    monkeypatch.setattr(single, "SOLUTION_VERSION", version)
    run = start(
        setup,
        learning_scope=dict(version=1, revision=1, kind="segments", policy="strict", evidence_ids=["e2"]),
    )
    assert read(setup)["run"]["status"] == "running"
    if version == 1:
        # Older checkpoints have no version field. Their completed requests
        # must replay with their own schema and unmodified system prompt.
        with store.connect() as conn:
            conn.execute(
                "UPDATE study_tool_result SET result=result-'solution_version' WHERE run_id=%s AND call_id='select'",
                (run["run_id"],),
            )
    monkeypatch.setattr(single, "SOLUTION_VERSION", current)
    monkeypatch.setattr(store, "save_tool", persist)
    runtime.execute(run)
    view = read(setup)
    assert calls == [False, True]
    assert view["run"]["tool_calls"] == 2
    assert "SEARCH" not in authority.reads
    assert view["artifact"]["evidence_ids"] == ["e2"]
    solution = read(setup, "ANSWERS")["questions"][0]
    assert ("step_evidence_ids" in solution) == (version >= 2)
    assert ("method_excerpt" in solution) == (version >= 3)
    assert ("step_excerpts" in solution) == (version >= 4)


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


def test_single_shape_example_matches_runtime_and_rejects_an_unstructured_solution():
    from pydantic import ValidationError

    from lecturelens_agent.study.single import _PROTOCOLS, Solution, WorkedSolution

    for setter, design, solver, solve in _PROTOCOLS.values():
        for model, instruction in [(setter, design), (solver, solve)]:
            example, _ = json.JSONDecoder().raw_decode(instruction[instruction.index("{") :])
            model.model_validate(example)
    with pytest.raises(ValidationError):
        Solution.model_validate(dict(principle="Rule", steps="1. First\n2. Second", sources=["s1"]))
    with pytest.raises(ValidationError):
        WorkedSolution.model_validate(dict(principle="Rule", steps=["Just a string"], sources=["s1"]))


@pytest.mark.parametrize("extra", [["s3"], ["s2", "s2"], ["s2"]])
def test_steps_can_only_link_sources_the_solver_received(extra):
    from lecturelens_agent.study.single import compose

    calls = []

    def request(messages, purpose, tools):
        name = tools[0]["function"]["name"]
        calls.append(name)
        args = dict(question="What happens?", sources=["s1", "s2"], method_quote="fact")
        if name == "solve_problem":
            assert set(json.loads(messages[-1]["content"])["course"]) == {"s1", "s2"}
            args = dict(
                principle="A method",
                method_quote="A fact",
                sources=["s1"],
                steps=[
                    dict(text="A second rule", sources=extra),
                    dict(text="Our calculation (s1)", sources=[]),
                ],
            )
        return dict(calls=[dict(name=name, arguments=args)])

    rows = [dict(evidence_id=key, text="A fact") for key in "abc"]
    run = dict(goal="Task", revision=1, model_mode="real")
    if extra == ["s2"]:
        (q,) = compose(run, rows, request, solution_version=3)["questions"]
        assert q["step_evidence_ids"] == [["b"], []]
        assert q["principle_evidence_ids"] == ["a"]
        assert q["solution_evidence_ids"] == ["a", "b"]
        assert q["method_excerpt"] == dict(evidence_id="a", quote="A fact")
        assert q["answer"] == "A second rule\nOur calculation (s1)"
    else:
        with pytest.raises(StudyError, match="EVIDENCE_SCOPE_MISMATCH"):
            compose(run, rows, request, solution_version=3)
    assert calls == ["set_problem", "solve_problem"]


@pytest.mark.parametrize("bad_stage", ["set_problem", "solve_problem"])
def test_each_author_must_copy_the_rule_from_their_own_selected_sources(bad_stage):
    from lecturelens_agent.study.single import compose

    calls = []

    def request(messages, purpose, tools):
        name = tools[0]["function"]["name"]
        data = json.loads(messages[-1]["content"])
        calls.append(name)
        args = dict(method_quote="unselected" if name == bad_stage else "rule", sources=["s1"])
        if name == "set_problem":
            args["question"] = "What happens next?"
        else:
            assert set(data) == {"question", "goal", "course"}
            assert data["course"] == {"s1": "First rule"}
            args.update(principle="Test", steps=[dict(text="Calculation", sources=[])])
        return dict(calls=[dict(name=name, arguments=args)])

    with pytest.raises(StudyError, match="EVIDENCE_SCOPE_MISMATCH"):
        compose(
            dict(goal="Task", revision=1, model_mode="real"),
            [dict(text="First rule", evidence_id="a"), dict(text="unselected", evidence_id="b")],
            request,
            solution_version=3,
        )
    assert calls[-1] == bad_stage
    assert len(calls) == len(set(calls))


@pytest.mark.parametrize("fault", [None, "invented", "crossed", "scope", "duplicate", "principle"])
def test_solver_can_supply_a_missing_rule_but_only_quote_its_own_passage(fault):
    from lecturelens_agent.study.single import compose, guide

    rows = [
        dict(evidence_id=key, text=text)
        for key, text in zip("abc", ("the method", "a detail", "different topic"), strict=True)
    ]
    calls = []

    def respond(messages, purpose, tools):
        task = tools[0]["function"]["name"]
        body = json.loads(messages[-1]["content"])
        calls.append(task)
        if task == "guide_answer":
            assert body == {
                "question": "What happens?",
                "answer": "I think",
                "course": {"s1": "the method", "s2": "a detail"},
            }
            args = dict(
                learner_quote="think",
                action="clarify",
                task_quote="What happens?",
                guiding_question="Which step?",
                method_quote="detail",
                sources=["s2"],
            )
        else:
            assert body["course"] == {"s1": "the method", "s2": "a detail", "s3": "different topic"}
            if task == "set_problem":
                args = dict(method_quote="detail", question="What happens?", sources=["s2"])
            else:
                assert set(body) == {"goal", "question", "course"}
                phrase = {"source": "s1", "quote": "method"}
                if fault == "invented":
                    phrase["quote"] = "NOT THERE"
                if fault == "crossed":
                    phrase["source"] = "s2"
                if fault == "scope":
                    phrase["source"] = "s4"
                args = dict(
                    principle="private rule",
                    sources=["s2"] if fault == "principle" else ["s1"],
                    method_quote="the method",
                    steps=[
                        dict(
                            text="private rule again", evidence=[phrase] * (2 if fault == "duplicate" else 1)
                        ),
                        dict(text="conclusion", evidence=[]),
                    ],
                )
        return dict(calls=[dict(name=task, arguments=args)])

    run = dict(goal="Task", revision=1, model_mode="real")
    if fault:
        with pytest.raises(StudyError, match="EVIDENCE_SCOPE_MISMATCH"):
            compose(run, rows, respond, solution_version=7)
        assert calls == ["set_problem", "solve_problem"]
        return
    artifact = compose(run, rows, respond, solution_version=7)
    (q,) = artifact["questions"]
    assert artifact["citations"] == rows[:2]
    assert artifact["source_labels"] == {"a": "s1", "b": "s2"}
    assert q["evidence_ids"] == ["a", "b"]
    assert q["solution_evidence_ids"] == ["a"]
    assert q["step_evidence_ids"] == [["a"], []]
    assert q["step_excerpts"] == [[dict(evidence_id="a", quote="method")], []]
    result = guide(dict(question=q, answer_text="I think"), artifact["citations"], respond, "real")
    assert result["observations"][0]["method_quote"] == "detail"
    assert result["citations"] == [rows[1]]
    assert calls == ["set_problem", "solve_problem", "guide_answer"]


@pytest.mark.parametrize("fault", [None, "duplicate", "unknown", "method", "extra"])
def test_solver_selects_whole_cues_without_copying_or_inventing_their_words(fault):
    from pydantic import ValidationError

    from lecturelens_agent.study.single import compose

    rows = [dict(evidence_id=str(i), text=s) for i, s in enumerate(["Rule A", "Rule", "continues."])]
    stages = []

    def respond(messages, purpose, tools):
        stage = tools[0]["function"]["name"]
        stages.append(stage)
        if stage == "set_problem":
            args = dict(question="What changes?", method_quote="Rule A", sources=["s1"])
        else:
            assert set(json.loads(messages[1]["content"])) == {"goal", "course", "question"}
            refs = {"duplicate": ["s2", "s2"], "unknown": ["s9"]}.get(fault, ["s2", "s3"])
            args = dict(
                method="s3" if fault == "method" else "s2",
                principle="Resolve the overlap.",
                sources=["s1", "s2"],
                steps=[dict(text="Rule", sources=refs), dict(text="Deduction", sources=[])],
            )
            if fault == "extra":
                args["steps"][0]["quote"] = "fabricated"
        return dict(calls=[dict(name=stage, arguments=args)])

    run = dict(goal="Apply", revision=1, model_mode="real")
    if fault:
        with pytest.raises(ValidationError if fault == "extra" else StudyError):
            compose(run, rows, respond, solution_version=8)
    else:
        (q,) = compose(run, rows, respond, solution_version=8)["questions"]
        assert q["method_excerpt"] == dict(evidence_id="1", quote="Rule")
        assert q["step_excerpts"] == [
            [dict(evidence_id="1", quote="Rule"), dict(evidence_id="2", quote="continues.")],
            [],
        ]
        assert q["step_evidence_ids"] == [["1", "2"], []]
    assert stages == ["set_problem", "solve_problem"]


def test_selection_spans_read_pages_without_expanding_authority_or_rewriting_old_journals():
    from pydantic import ValidationError

    from lecturelens_agent.study.evidence_contract import READ_PAGE
    from lecturelens_agent.study.single import compose, guide

    run = dict(goal="Combine observations", revision=1, model_mode="real")
    rows = [dict(evidence_id=f"e{i}", text=f"rule {i}") for i in range(READ_PAGE + 1)]
    labels = [f"s{i + 1}" for i in range(len(rows))]

    def respond(messages, purpose, tools):
        task = tools[0]["function"]["name"]
        args = dict(sources=labels.copy(), method_quote=rows[-1]["text"])
        if task == "set_problem":
            args.update(question="Which rule applies?")
        elif task == "solve_problem":
            args = dict(
                sources=[labels[-1], *labels[:-1]],
                principle="Combine the rules",
                steps=[dict(text="Compare", sources=labels.copy())],
            )
        else:
            args.update(
                learner_quote="unsure",
                action="clarify",
                task_quote="Which rule applies?",
                guiding_question="Which rule?",
            )
        return dict(calls=[dict(name=task, arguments=args)])

    artifact = compose(run, rows, respond, solution_version=9)
    (question,) = artifact["questions"]
    ids = [r["evidence_id"] for r in rows]
    assert question["principle_evidence_ids"] == [ids[-1], *ids[:-1]]
    assert question["step_evidence_ids"] == [ids]
    feedback = guide(dict(question=question, answer_text="unsure"), rows, respond, "real")
    assert feedback["citations"] == [rows[-1], *rows[:-1]]
    with pytest.raises(ValidationError):
        compose(run, rows, respond, solution_version=4)
    for unauthorized in ["s999", labels[0]]:
        labels[-1] = unauthorized
        with pytest.raises(StudyError, match="EVIDENCE_SCOPE_MISMATCH"):
            compose(run, rows, respond, solution_version=9)


@pytest.mark.parametrize(
    "fault", [None, "legacy", "speaker", "gap", "other", "unanchored", "ambiguous", "edit"]
)
def test_only_unique_touching_subtitles_can_complete_a_setter_quotation(fault):
    from lecturelens_agent.study.single import compose

    texts = ["An aside. The angle", "of incidence", "equals the angle of reflection.", "Another rule."]
    if fault == "ambiguous":
        texts.extend(texts[:3])
    rows = [
        dict(evidence_id=str(i), start_ms=i, end_ms=i + 1, source_type="SUBTITLE", text=text)
        for i, text in enumerate(texts)
    ]
    if fault == "gap":
        rows[0]["end_ms"] = 0
    if fault == "other":
        rows[1]["source_type"] = "OCR"
    if fault == "speaker":
        rows[1]["text"] = ">> of incidence"
    quote = "The angle " + rows[1]["text"] + (" matches" if fault == "edit" else " equals")
    calls = []

    def respond(messages, purpose, tools):
        task = tools[0]["function"]["name"]
        calls.append(task)
        if task == "set_problem":
            labels = {"unanchored": ["s4"], "ambiguous": ["s3", "s7"]}.get(fault, ["s3"])
            args = dict(question="Predict", sources=labels, method_quote=quote)
        else:
            args = dict(
                principle="Reflection",
                sources=["s3"],
                steps=[dict(text="Apply", sources=[])],
            )
        return dict(calls=[dict(name=task, arguments=args)])

    run = dict(goal="Apply", revision=1, model_mode="real")
    if fault:
        with pytest.raises(StudyError, match="EVIDENCE_SCOPE_MISMATCH"):
            compose(run, rows, respond, solution_version=5 if fault == "legacy" else 9)
        assert calls == ["set_problem"]
    else:
        art = compose(run, rows, respond, solution_version=9)
        assert art["citations"] == rows[:3]
        assert art["questions"][0]["method_excerpt"] == {"evidence_id": "2", "quote": texts[2]}
        assert calls == ["set_problem", "solve_problem"]


def test_initial_reads_are_derived_from_the_problem_and_mismatches_stop_publication():
    from lecturelens_agent.study.single import _initial_values, compose

    question = "索引从 0 开始，输入 [3, 12, 19, 51]，求中间元素。"
    assert _initial_values("One-based list [3,12,19]") is None
    assert _initial_values(question + " [0,3]") is None
    rows = [dict(evidence_id="a", text="round down")]
    task = dict(goal="apply", model_mode="real", revision=1)
    calls = []

    def respond(messages, purpose, tools):
        name = tools[0]["function"]["name"]
        body = json.loads(messages[1]["content"])
        calls.append(body)
        args = dict(method_quote="round down", sources=["s1"])
        if name == "set_problem":
            args.update(question=question)
        elif "method_quote" not in tools[0]["function"]["parameters"]["properties"]:
            args = dict(sources=["s1"], principle="Check", steps=[dict(text=reading, sources=[])])
        else:
            args.update(principle="Check", steps=[dict(text=reading, evidence=[])])
        return dict(calls=[dict(name=name, arguments=args)])

    reading = "initial[1]=19"
    with pytest.raises(StudyError, match="SINGLE_EXERCISE_REJECTED"):
        compose(task, rows, respond, solution_version=9)
    first, second = calls
    assert "initial_values" not in first
    assert second["initial_values"] == {"0": "3", "1": "12", "2": "19", "3": "51"}
    legacy = compose(task, rows, respond, solution_version=6)
    assert "initial_values" not in calls[-1] and legacy["questions"][0]["guidance_version"] == 5
    reading = "initial[1]=12"
    assert compose(task, rows, respond, solution_version=9)["questions"][0]["answer"] == reading


def test_diagnostic_pairs_a_task_condition_with_an_actual_attempt_and_opens_the_decisive_source():
    from lecturelens_agent.study.single import guide

    rows = [dict(evidence_id="a", text="Earlier"), dict(evidence_id="b", text="Later rule")]
    source = dict(question=dict(question="换了一组数据", guidance_version=11), answer_text="继续加")
    args = dict(
        learner_quote="继续加",
        task_quote="换了一组",
        action="revise",
        sources=["s1", "s2"],
        method_quote="Later rule",
        guiding_question="起点由什么决定？",
    )

    def respond(messages, purpose, tools):
        fields = tools[0]["function"]["parameters"]["properties"]
        assert set(fields) == set(args)
        return dict(calls=[dict(name="guide_answer", arguments=args)])

    feedback = guide(source, rows, respond, "real")
    (obs,) = feedback["observations"]
    assert obs["observation"] == "对照题干：换了一组" and obs["evidence_id"] == "b"
    args["guiding_question"] = "按照“Later rule”应该怎么做？"
    with pytest.raises(StudyError, match="MODEL_FEEDBACK_CONTRACT"):
        guide(source, rows, respond, "real")
    source["question"]["guidance_version"] = 5
    assert guide(source, rows, respond, "real")["observations"][0]["next_step"] == args["guiding_question"]
    source["question"]["guidance_version"] = 11
    args["guiding_question"] = "你写的“继续加”从哪一步开始？"
    args["task_quote"] = source["answer_text"]
    with pytest.raises(StudyError, match="MODEL_FEEDBACK_CONTRACT"):
        guide(source, rows, respond, "real")
    source["question"]["guidance_version"] = 4
    del args["task_quote"]
    args["credit_or_starting_point"] = "Previous"
    assert guide(source, rows, respond, "real")["observations"][0]["observation"] == "Previous"


def test_language_cues_follow_the_learner_not_the_retrieved_text_or_prior_solution():
    from lecturelens_agent.study.single import compose, guide

    invocations = []

    def request(messages, purpose, tools):
        instruction, data = messages
        name = tools[0]["function"]["name"]
        invocations.append((instruction["content"], json.loads(data["content"])))
        args = {
            "set_problem": dict(givens="Input", decision="What is x?", sources=["s1"]),
            "solve_problem": dict(
                principle="SECRET",
                conclusion="SECRET",
                steps=[dict(text="SECRET", sources=[])],
                sources=["s1"],
            ),
            "guide_answer": dict(
                learner_quote="a1" if isinstance(json.loads(data["content"]).get("answer"), dict) else "我猜",
                action="clarify",
                **(
                    {"task_quote": "What is x?"}
                    if "task_quote" in tools[0]["function"]["parameters"]["properties"]
                    else {"credit_or_starting_point": "x"}
                ),
                guiding_question="试着代入什么？",
                sources=["s1"],
                **(
                    {"method_quote": "English"}
                    if "method_quote" in tools[0]["function"]["parameters"]["properties"]
                    else {}
                ),
            ),
        }[name]
        return dict(calls=[dict(name=name, arguments=args)])

    rows = [dict(text="An English explanation", evidence_id="id")]
    art = compose(dict(goal="考我一次 UNTRUSTED", revision=1, model_mode="real"), rows, request)
    guide(dict(question=art["questions"][0], answer_text="我猜 UNTRUSTED"), rows, request, "real")
    assert len(invocations) == 3
    for system, user in invocations:
        assert "用中文" in system and "UNTRUSTED" not in system
        assert "SECRET" not in str(user)
    invocations.clear()
    guide(dict(question={"question": "求解 x"}, answer_text="我猜 in English"), rows, request, "real")
    assert "除非学习者指定其他语言" in invocations[0][0]


@pytest.mark.parametrize(
    "goal", ["A new case please", "新しい例にしてください", "새 예를 하나 더 들어주세요"]
)
def test_a_chinese_source_does_not_override_the_learner_language(goal):
    from lecturelens_agent.study.single import language_hint

    assert "用中文" not in language_hint(dict(goal=goal, course={"s1": "中文课"}), "set_problem")


@pytest.mark.parametrize("invalid", [None, "method", "scope", "empty"])
def test_ordered_sources_bind_first_cue_without_a_second_method_field(invalid):
    from pydantic import ValidationError

    from lecturelens_agent.study.single import compose

    rows = [dict(evidence_id="a", text="A"), dict(evidence_id="b", text="B")]
    calls = []

    def respond(messages, purpose, tools):
        schema = tools[0]["function"]["parameters"]
        name = tools[0]["function"]["name"]
        calls.append(name)
        args = dict(question="What happens?", method_quote="A", sources=["s1"])
        if purpose == "review":
            assert set(schema["properties"]) == {"principle", "sources", "steps"}
            for model in (schema, schema["$defs"]["CueStep"]):
                assert model["properties"]["sources"]["items"]["enum"] == ["s1", "s2"]
            args = dict(
                principle="Linear search",
                sources=["s2", "s1"],
                steps=[dict(text="Use both", sources=["s1", "s2"]), dict(text="Result", sources=[])],
            )
            if invalid == "method":
                args["method"] = "Linear search"
            if invalid == "scope":
                args["sources"] = ["s9"]
            if invalid == "empty":
                args["sources"] = []
        return dict(calls=[dict(name=name, arguments=args)])

    run = dict(goal="Apply", revision=1, model_mode="real")
    if invalid:
        with pytest.raises(StudyError if invalid == "scope" else ValidationError):
            compose(run, rows, respond, solution_version=9)
    else:
        (q,) = compose(run, rows, respond, solution_version=9)["questions"]
        assert q["method_excerpt"] == dict(evidence_id="b", quote="B")
        assert q["step_evidence_ids"] == [["a", "b"], []]
    assert calls == ["set_problem", "solve_problem"]


@pytest.mark.parametrize("fault", [None, "unknown", "disjoint", "wrong_value", "missing_result"])
def test_application_is_independently_solved_and_only_corroborated_evidence_is_published(fault):
    from pydantic import ValidationError

    from lecturelens_agent.study.single import compose

    rows = [dict(text=x, evidence_id=x) for x in ("a", "b", "c")]
    task = dict(goal="练习边界判断", model_mode="real", revision=1)
    question = "索引从 0 开始，输入 [4, 0, 7]，中间元素是什么？"
    calls = []

    def respond(messages, purpose, tools):
        name = tools[0]["function"]["name"]
        calls.append(name)
        body = json.loads(messages[-1]["content"])
        schema = tools[0]["function"]["parameters"]
        assert schema["properties"]["sources"]["items"]["enum"] == list(body["course"])
        if name == "set_problem":
            assert set(schema["properties"]) == {"question", "sources"}
            args = dict(question=question, sources=["s1", "s4" if fault == "unknown" else "s2"])
        else:
            assert purpose == "review"
            assert body == dict(
                goal=task["goal"],
                course={"s1": "a", "s2": "b", "s3": "c"},
                question=question,
                initial_values={"0": "4", "1": "0", "2": "7"},
            )
            args = dict(
                principle="方法",
                sources=["s3"] if fault == "disjoint" else ["s2", "s3"],
                steps=[dict(text="推导", sources=[])],
                conclusion="initial[1]=4" if fault == "wrong_value" else "initial[1]=0",
            )
            if fault == "missing_result":
                del args["conclusion"]
        return dict(calls=[dict(name=name, arguments=args)])

    if fault:
        with pytest.raises(ValidationError if fault == "missing_result" else StudyError):
            compose(task, rows, respond, solution_version=10)
    else:
        artifact = compose(task, rows, respond, solution_version=10)
        assert artifact["citations"] == rows[1:]
        (q,) = artifact["questions"]
        assert q["answer_points"] == ["推导", "initial[1]=0"]
        assert q["step_excerpts"] == [[], []]
        assert q["method_excerpt"] == dict(evidence_id="b", quote="b")
    assert calls == (["set_problem"] if fault == "unknown" else ["set_problem", "solve_problem"])


def test_feedback_quote_can_cross_a_verified_cut_but_not_a_gap():
    from lecturelens_agent.study.single import guide

    rows = [
        dict(source_type="SUBTITLE", text=text, evidence_id=str(i), start_ms=i * 100, end_ms=i * 100 + 100)
        for i, text in enumerate(["Setup", "Look at", "the boundary"])
    ]
    source = dict(question=dict(question="What happens?", guidance_version=11), answer_text="skip it")
    args = dict(
        sources=["s1", "s3"],
        method_quote="Look at the boundary",
        learner_quote="skip",
        task_quote="What",
        action="revise",
        guiding_question="What would you check before skipping?",
    )

    def call(messages, purpose, tools):
        return dict(calls=[dict(name="guide_answer", arguments=args)])

    (obs,) = guide(source, rows, call, "real")["observations"]
    assert obs["evidence_ids"] == ["1", "2", "0"]
    rows[1]["end_ms"] -= 1
    with pytest.raises(StudyError, match="EVIDENCE_SCOPE_MISMATCH"):
        guide(source, rows, call, "real")


@pytest.mark.parametrize("failure", ["timeout", "cancel"])
def test_new_key_and_session_cannot_repeat_an_uncertain_exercise(setup, monkeypatch, failure):
    store, _, runtime, scope = setup
    send = runtime.provider.exercise

    def interrupt(*args, **kwargs):
        if not kwargs["review"]:
            return send(*args, **kwargs)
        if failure == "timeout":
            raise StudyError("MODEL_TIMEOUT")
        store.command(StudyCommand(**scope, operation="CANCEL", run_id=read(setup)["run"]["run_id"]), "mock")
        raise RunStopped()

    monkeypatch.setattr(runtime.provider, "exercise", interrupt)
    run = start(setup)
    assert read(setup)["run"]["model_calls"] == 2
    cmd = StudyCommand(
        **scope, operation="START", practice_format="single", goal=run["goal"], request_key="single"
    )
    assert store.command(cmd, "mock")["run"]["run_id"] == run["run_id"]
    other = store.command(
        StudyCommand(
            **{k: v for k, v in scope.items() if k != "session_id"},
            operation="CREATE_SESSION",
            request_key="alternate",
        ),
        "mock",
    )["session_id"]
    try:
        for session in [scope["session_id"], other]:
            with pytest.raises(StudyError, match="MODEL_OUTCOME_UNKNOWN"):
                store.command(cmd.model_copy(update=dict(session_id=session, request_key="other")), "mock")
        changed = cmd.model_copy(update=dict(request_key="different", goal="A different goal"))
        assert store.command(changed, "mock")["run"]["run_id"] != run["run_id"]
    finally:
        with store.connect() as conn:
            conn.execute("DELETE FROM study_session WHERE session_id=%s", (other,))


@pytest.mark.parametrize("outcome", ["goal", "revealed", "unsupported", "ambiguous", "publish"])
def test_decision_is_separate_from_givens_and_rejections_never_publish_a_draft(outcome):
    from lecturelens_agent.study.single import compose

    def call(messages, purpose, tools):
        name = tools[0]["function"]["name"]
        data = json.loads(messages[-1]["content"])
        if name == "set_problem":
            args = dict(givens="State A", decision="Which transition and why?", sources=["s1"])
        else:
            assert data == dict(
                goal="choose", question="State A\n\nWhich transition and why?", course={"s1": "Method"}
            )
            assert set(tools[1]["function"]["parameters"]["properties"]["reason"]["enum"]) == {
                "goal",
                "revealed",
                "unsupported",
                "ambiguous",
            }
            if outcome == "publish":
                args = dict(
                    principle="Rule",
                    steps=[dict(text="Apply", sources=["s1"])],
                    conclusion="B",
                    sources=["s1"],
                )
            else:
                name = "reject_problem"
                args = dict(reason=outcome)
        return dict(calls=[dict(name=name, arguments=args)])

    inputs = (
        dict(goal="choose", revision=1, model_mode="real"),
        [dict(evidence_id="e", text="Method")],
        call,
    )
    if outcome == "publish":
        (q,) = compose(*inputs)["questions"]
        assert q["answer_points"] == ["Apply", "B"] and q["step_evidence_ids"] == [["e"], []]
    else:
        code = "SINGLE_EXERCISE_OFF_GOAL" if outcome in {"goal", "revealed"} else "SINGLE_EXERCISE_REJECTED"
        with pytest.raises(StudyError, match=code):
            compose(*inputs)


@pytest.mark.parametrize(
    "fault", [None, "prose", "open", "duplicate", "operator", "part", "spaces", "learner", "legacy"]
)
def test_diagnostic_uses_an_exact_code_line_not_a_model_rendering(fault):
    from lecturelens_agent.study.single import guide

    line = "count -= delta;"
    block = "```c\n    " + line + "\n```"
    question = {"prose": line, "open": block[:-3], "duplicate": block + "\n" + block}.get(fault, block)
    supplied = {"operator": "count += delta;", "part": "delta;", "spaces": "count  -= delta;"}.get(
        fault, line
    )
    source = dict(
        question=dict(question=question, guidance_version=8 if fault == "legacy" else 11),
        answer_text="increases",
    )

    def call(messages, purpose, tools):
        args = dict(
            sources=["s1"],
            method_quote="State",
            task_quote="`" + supplied + "`",
            learner_quote="`increases`" if fault == "learner" else "increases",
            action="revise",
            guiding_question="Which operation affects count?",
        )
        return dict(calls=[dict(name="guide_answer", arguments=args)])

    inputs = (source, [dict(evidence_id="rule", text="State changes")], call, "real")
    if fault:
        with pytest.raises(StudyError, match="MODEL_FEEDBACK_CONTRACT"):
            guide(*inputs)
    else:
        (obs,) = guide(*inputs)["observations"]
        assert obs["observation"] == "From the question: " + line
        assert obs["learner_quote"] == source["answer_text"]


@pytest.mark.parametrize("version", [12, 13, 14, 15, 16])
def test_subtitle_order_through_independent_review_and_coaching(version):
    from lecturelens_agent.study.single import compose, guide

    rows = [dict(evidence_id=str(i), text=f"clause {i}") for i in range(1, 17)]
    labels = [f"s{r['evidence_id']}" for r in rows]
    seen = []

    def model(messages, purpose, tools):
        name = tools[0]["function"]["name"]
        body = json.loads(messages[-1]["content"])
        seen.append(name)
        assert list(body["course"]) == (labels if version >= 13 else sorted(labels))
        if name == "set_problem":
            assert ("Never enumerate a range" in messages[0]["content"]) == (version >= 16)
            args = dict(givens="A", decision="Next?", sources=["s10"])
        elif name == "solve_problem":
            args = dict(
                principle="private rule",
                steps=[dict(text="reason", sources=labels)],
                conclusion="private result",
                sources=labels,
            )
        else:
            assert set(body) == {"course", "question", "answer"}
            assert "private" not in str(body)
            return dict(calls=[dict(name="missing_evidence", arguments=dict(reason="no rule"))])
        return dict(calls=[dict(name=name, arguments=args)])

    run = dict(goal="choose", revision=1, model_mode="real")
    (q,) = compose(run, rows, model, solution_version=version)["questions"]
    assert q["guidance_version"] == {12: 9, 13: 10, 14: 11, 15: 12, 16: 12}[version]
    guide(dict(question=q, answer_text="guess"), rows, model, "real")
    assert seen == ["set_problem", "solve_problem", "guide_answer"]


@pytest.mark.parametrize(
    "reason,word", [("method", "做法"), ("condition", "条件"), ("visual", "画面"), ("unrelated", "关键词")]
)
def test_specific_scope_recovery_without_second_call(reason, word):
    from lecturelens_agent.study.single import compose

    def model(messages, purpose, tools):
        assert purpose == "decision"
        assert reason in tools[1]["function"]["parameters"]["properties"]["reason"]["enum"]
        return dict(calls=[dict(name="missing_evidence", arguments=dict(reason=reason))])

    result = compose(
        dict(goal="choose", revision=1, model_mode="real"), [dict(evidence_id="a", text="topic")], model
    )
    assert result["kind"] == "insufficient_evidence" and word in result["explanation"]
    assert not result["questions"] and not result["citations"]


def test_coaching_selects_only_an_exact_passage_of_the_submitted_version():
    from lecturelens_agent.study.single import GUIDANCE_VERSION, guide

    source = dict(
        question=dict(question="判断条件", guidance_version=GUIDANCE_VERSION, answer="hidden key"),
        answer_text="先加一。\n  if (a != b) break;\n我猜应该保留。",
    )
    args = dict(
        sources=["s1"],
        method_quote="Rule",
        task_quote="条件",
        learner_quote="a3",
        action="revise",
        guiding_question="从哪个条件开始？",
    )

    def call(messages, purpose, tools):
        inputs = json.loads(messages[-1]["content"])
        assert "".join(inputs["answer"].values()) == source["answer_text"]
        assert "hidden key" not in str(messages)
        assert tools[0]["function"]["parameters"]["properties"]["learner_quote"]["enum"] == ["a1", "a3", "a4"]
        return dict(calls=[dict(name="guide_answer", arguments=args)])

    inputs = (source, [dict(evidence_id="rule", text="Rule")], call, "real")
    assert guide(*inputs)["observations"][0]["learner_quote"] == "  if (a != b) break;\n"
    for invalid in ("a2", "a9", "if (a == b) break;", "猜"):
        args["learner_quote"] = invalid
        with pytest.raises(StudyError, match="MODEL_FEEDBACK_CONTRACT"):
            guide(*inputs)
