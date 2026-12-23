"""Exercise the real journal and scope fences with a local model transport."""

import json

import httpx
import pytest
from test_course_tutor import lab as course_lab
from test_tutor import command, offline  # noqa: F401
from test_tutor_flash import envelope

from lecturelens_agent.study.errors import StudyError
from lecturelens_real_eval.tutor import course, inquiry
from lecturelens_real_eval.tutor.contracts import Command
from lecturelens_real_eval.tutor.course_context import label

lab = course_lab


def ask(lab, **fields):
    return command(lab, "TURN", text="Can we verify this?", client_turn_id="q", investigate=True, **fields)


def scripted(lab, *replies):
    calls = []

    def send(request):
        payload = json.loads(request.content)
        calls.append(payload)
        result = replies[len(calls) - 1]
        if callable(result):
            result = result()
        message = dict(content=json.dumps(result))
        return httpx.Response(200, json=envelope(choices=[dict(finish_reason="stop", message=message)]))

    lab[0].transport = httpx.MockTransport(send)
    return calls


def execute(lab):
    lab[2].execute(lab[0].candidates()[0])
    return command(lab, "GET")["turns"][-1]


def answer(ref):
    return {"points": [{"text": "Check the boundary here.", "refs": [ref]}]}


def still(fingerprint):
    def frames(authority, session, times, **kw):
        assert times == [500]
        return [dict(evidence_id=fingerprint, start_ms=500, end_ms=500, source_type="FRAME", text="")], [
            {"type": "text", "text": "frame_ms=500"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA=="}},
        ]

    return frames


def test_observe_then_check_then_teach_under_one_id(lab, monkeypatch):
    store, _, runtime, _ = lab
    monkeypatch.setattr(course, "read_frames", still("d" * 64))
    calls = scripted(lab, {"look": [label(1, 0)]}, {"compute": "(38+13)%9"}, answer("f500"))
    ask(lab, find_frames=True)
    candidate = store.candidates()[0]
    # Simulate loss of the worker once an action has been checkpointed.
    assert runtime.generation_step(candidate["turn_id"])
    runtime.initialize()
    turn = execute(lab)
    assert turn["status"] == "completed", turn
    assert turn["model_calls"] == len(turn["usage"]) == len(calls) == inquiry.MAX_CALLS
    assert calls[0]["thinking"]["type"] == "disabled"
    assert calls[1]["thinking"]["type"] == "disabled"
    for index, remaining in enumerate([inquiry.MAX_FRAMES, inquiry.MAX_FRAMES - 1]):
        tools = {item["function"]["name"]: item["function"] for item in calls[index]["tools"]}
        assert tools["look"]["parameters"]["properties"]["refs"]["maxItems"] == remaining
        assert ("compute" in tools) == bool(index)
    assert "tools" not in calls[-1]
    context = json.loads(calls[-1]["messages"][1]["content"][0]["text"])
    assert (
        context["observations"]
        == turn["checks"]
        == [{"tool": "look", "times": [500]}, {"tool": "compute", "expression": "(38+13)%9", "value": 6}]
    )
    assert turn["observed_ms"] == [500] and "image_url" not in str(turn)
    assert command(lab, "GET")["personal"]["remaining"] == 0
    assert ask(lab, find_frames=True)["replayed"]
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        command(lab, "TURN", text="Can we verify this?", client_turn_id="q", find_frames=True)
    with store.connect() as conn:
        journal = conn.execute(
            "SELECT call_no,received_at,request_sha256 FROM tutor_personal_call ORDER BY call_no"
        ).fetchall()
        assert [row["call_no"] for row in journal] == [1, 2, 3]
        assert all(row["received_at"] for row in journal)
        _, saved = store.rows(conn, candidate["turn_id"])
        assert "image_url" not in str(saved["checkpoint"])


def test_text_only_and_no_extra_call_when_answer_ready(lab):
    calls = scripted(lab, answer(label(1, 1)))
    ask(lab)
    turn = execute(lab)
    assert turn["status"] == "completed" and len(calls) == 1
    assert turn["checks"] == [] and '"look"' not in calls[0]["messages"][0]["content"]


@pytest.mark.parametrize(
    "args,first",
    [
        ({}, {"look": ["e101"]}),
        ({"find_frames": True}, {"look": ["e201"]}),
        ({"socratic": True}, {"compute": "4*3"}),
        ({}, {"compute": "__import__('os')"}),
        ({}, {"compute": "3+4", "points": []}),
        ({}, {"find": "more"}),
    ],
)
def test_no_tool_outside_the_contract(lab, args, first):
    calls = scripted(lab, first)
    ask(lab, **args)
    assert execute(lab)["status"] == "failed"
    assert len(calls) == 1


def test_cancel_between_observation_and_redispatch(lab):
    def interrupt():
        command(lab, "CANCEL", client_turn_id="q")
        return {"compute": "4*3"}

    calls = scripted(lab, interrupt)
    ask(lab)
    assert execute(lab)["status"] == "cancelled" and len(calls) == 1
    assert not command(lab, "GET")["personal"]["unsettled"]


def test_changed_image_stops_before_next_send(lab, monkeypatch):
    monkeypatch.setattr(course, "read_frames", still("d" * 64))
    calls = scripted(lab, {"look": ["e101"]}, {"compute": "8+2"})
    ask(lab, find_frames=True)
    cid = lab[0].candidates()[0]["turn_id"]
    assert lab[2].generation_step(cid)
    assert lab[2].generation_step(cid)
    monkeypatch.setattr(course, "read_frames", still("a" * 64))
    assert execute(lab)["error_code"] == "TUTOR_CITATION_MISMATCH" and len(calls) == 2


def test_repeated_decision_does_not_allow_third_call(lab):
    calls = scripted(lab, {"compute": "4*3"}, {"compute": "4*3"})
    ask(lab)
    turn = execute(lab)
    assert turn["status"] == "failed" and len(calls) == 2


def test_last_slot_is_reserved_for_answer(lab):
    store = lab[0]
    store.daily_calls = 2
    calls = scripted(lab, {"compute": "4*3"}, {"compute": "3+4"})
    ask(lab)
    assert execute(lab)["status"] == "failed"
    assert len(calls) == 2 and "No more tools" in calls[1]["messages"][0]["content"]


def test_restrictions_cannot_be_combined_with_investigation():
    for fields in [
        dict(anchor_ms=0),
        dict(frames_only=True, frame_ms=[0]),
        dict(anchor_ms=3, passage_only=True),
    ]:
        with pytest.raises(ValueError):
            Command(
                operation="TURN",
                owner_id=1,
                course_id="x",
                revision=1,
                session_id="s",
                client_turn_id="t",
                text="q",
                investigate=True,
                **fields,
            )


def test_authorized_search_must_observe_before_teaching(lab):
    calls = scripted(lab, answer(label(1, 0)))
    ask(lab, find_frames=True)
    assert execute(lab)["error_code"] == "TUTOR_FRAME_NOT_CITED"
    assert len(calls) == 1


def test_followup_can_challenge_a_claim_without_sending_any_pixels(lab, monkeypatch):
    monkeypatch.setattr(course, "read_frames", still("a" * 64))
    calls = scripted(lab, {"look": ["e101"]}, answer("f500"))
    ask(lab, find_frames=True)
    assert execute(lab)["status"] == "completed"
    assert len(calls) == 2
    lab[0].transport = httpx.MockTransport(lab[1].wire)
    command(lab, "TURN", client_turn_id="r", text="Clarify.")
    result = execute(lab)
    assert result["status"] == "completed"
    previous = lab[1].requests[0]["dialogue"][0]
    assert previous["earlier_claim"] == {"image_times_ms": [500], "text": "Check the boundary here."}
    assert previous["answer"] == [{"text": "", "sources": []}]
    assert previous["previous_images_in_order"] == [None]


def test_unknown_second_result_is_not_dispatched_again(lab):
    def disconnect():
        raise httpx.ReadError("offline simulated loss")

    calls = scripted(lab, {"compute": "2+3"}, disconnect)
    ask(lab)
    first = execute(lab)
    assert first["status"] == "failed" and len(calls) == 2
    assert ask(lab)["replayed"]
    assert command(lab, "GET")["personal"]["unsettled"]
    with lab[0].connect() as conn:
        rows = conn.execute("SELECT received_at FROM tutor_personal_call ORDER BY call_no").fetchall()
        assert rows[0]["received_at"] and not rows[1]["received_at"]
    assert not lab[0].candidates()


def test_find_expands_only_matching_omitted_originals(lab):
    auth = lab[1]
    rows = auth.rows
    selected = [rows[0], rows[-1]]
    obs = {"tool": "find", "term": "Step 25"}
    expanded = inquiry.expand(selected, rows, obs)
    assert rows[25] in expanded and expanded[0] == rows[0] and expanded[-1] == rows[-1]
    assert obs["added"] == len(expanded) - len(selected)
    assert inquiry.expand(selected, rows, {"term": "no such activity"}) == selected


def native(name, **args):
    return dict(type="function", id="call_1", function=dict(name=name, arguments=json.dumps(args)))


def test_real_function_envelope_journal_and_terminal_budget(lab):
    sent = []

    def send(request):
        body = json.loads(request.content)
        sent.append(body)
        if len(sent) == 1:
            assert [f["function"]["name"] for f in body["tools"]] == ["compute"]
            call = native("compute", expression="(15*14)/2-(12*11)/2")
            choice = dict(finish_reason="tool_calls", message=dict(content=None, tool_calls=[call]))
        else:
            assert "tools" not in body
            assert json.loads(body["messages"][1]["content"])["observations"][0]["value"] == 39
            choice = dict(finish_reason="stop", message=dict(content=json.dumps(answer("e101"))))
        return httpx.Response(200, json=envelope(choices=[choice]))

    lab[0].transport = httpx.MockTransport(send)
    ask(lab)
    turn = execute(lab)
    assert turn["status"] == "completed" and turn["checks"][0]["value"] == 39
    assert len(sent) == len(turn["usage"]) == 2


@pytest.mark.parametrize(
    "calls,content",
    [
        ([native("look", refs=["e101"])], None),
        ([native("compute", expression="1+2")] * 2, None),
        ([native("compute", expression="2+2")], "answer"),
        ([native("compute", expression="2+2", extra=True)], None),
        ([native("compute", expression="eval(123)")], None),
        ([native("compute", expression=12)], None),
    ],
)
def test_invalid_native_request_has_one_settled_call_and_no_observation(lab, calls, content):
    def send(request):
        choice = dict(finish_reason="tool_calls", message=dict(content=content, tool_calls=calls))
        return httpx.Response(200, json=envelope(choices=[choice]))

    lab[0].transport = httpx.MockTransport(send)
    ask(lab)
    turn = execute(lab)
    assert turn["status"] == "failed" and turn["checks"] == []
    assert turn["model_calls"] == 1 and not command(lab, "GET")["personal"]["unsettled"]


@pytest.mark.parametrize(
    "expression",
    ["1/0", "1/2*2", "1//2", "2**5", "4(5)", "(1+2)(4)", "1%(-2)", "1000000000*2/2", "2+()", "6/2+3/2"],
)
def test_exact_integer_grammar_rejects_ambiguous_or_unbounded_steps(expression):
    from lecturelens_real_eval.tutor.calculation import compute

    assert compute(expression) is None


def test_locate_accepts_only_the_exact_argument_object(lab, monkeypatch):
    monkeypatch.setattr(course, "read_frames", still("d" * 64))
    calls = scripted(lab, {"refs": ["e101"]}, answer("f500"))
    ask(lab, find_frames=True)
    turn = execute(lab)
    assert turn["status"] == "completed" and len(calls) == 2
    assert turn["checks"] == [{"tool": "look", "times": [500]}]


@pytest.mark.parametrize(
    "consent,decision",
    [
        (False, {"refs": ["e101"]}),
        (True, {"refs": ["e201"]}),
        (True, {"refs": ["e101"], "text": "also answer"}),
        (True, {"refs": ["e101", "e101"]}),
        (True, {"refs": ["e101"] * (inquiry.MAX_FRAMES + 1)}),
    ],
)
def test_bare_frame_arguments_never_grant_authority(lab, consent, decision):
    calls = scripted(lab, decision)
    ask(lab, find_frames=consent)
    turn = execute(lab)
    assert turn["status"] == "failed" and not turn["checks"] and len(calls) == 1


def screencast(authority, session, times, **kw):
    import base64
    from io import BytesIO

    from PIL import Image

    evidence, images = [], []
    for ms in times:
        image = Image.new("RGB", (256, 144), "white")
        if ms >= 2500:
            image.paste("red", (60, 40, 100, 80))
        if ms == 1500:
            image.paste("blue", (20, 30, 150, 95))
        buf = BytesIO()
        image.save(buf, "JPEG")
        url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        evidence.append(dict(evidence_id=f"{ms:064x}", start_ms=ms, end_ms=ms, source_type="FRAME", text=""))
        images.extend([{"type": "text", "text": str(ms)}, {"type": "image_url", "image_url": {"url": url}}])
    return evidence, images


@pytest.fixture
def legacy_scan(monkeypatch):
    """Simulate a recovered P4.3 locator that already promised a local scan."""
    original = course.CourseTutor.select

    def select(*args):
        result = original(*args)
        result[2][0].pop("exact_look")
        result[2][0].pop("adaptive_reasoning")
        return result

    monkeypatch.setattr(course.CourseTutor, "select", select)


@pytest.mark.parametrize(
    "refs,expected",
    [
        (["e101", "e102"], [500, 1500]),
        (["e103", "e101", "e102"], [500, 1500, 2500]),
    ],
)
def test_requested_transient_is_not_replaced(lab, monkeypatch, refs, expected):
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"look": refs}, answer("f1500"))
    ask(lab, find_frames=True)
    candidate = lab[0].candidates()[0]
    assert lab[2].generation_step(candidate["turn_id"])
    lab[2].initialize()
    turn = execute(lab)
    assert turn["status"] == "completed"
    assert turn["observed_ms"] == expected
    assert turn["checks"] == [{"tool": "look", "times": expected}]
    assert len(calls) == 2
    assert "local scan" not in str(calls[0])
    with lab[0].connect() as conn:
        _, saved = lab[0].rows(conn, candidate["turn_id"])
        assert "probes" not in saved["checkpoint"]["steps"][0]


def test_look_can_add_without_losing_first_selection(lab, monkeypatch):
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"look": ["e101", "e103"]}, {"look": ["e102"]}, answer("f1500"))
    ask(lab, find_frames=True)
    turn = execute(lab)
    assert turn["observed_ms"] == [500, 2500, 1500]
    assert json.loads(calls[-1]["messages"][1]["content"][-1]["text"])["playback_order"] == [
        "f500",
        "f1500",
        "f2500",
    ]


def test_medium_map_keeps_original_addresses():
    rows = [[f"e{i}", i, i + 1, "x" * 1000] for i in range(50)]
    data = {"exact_look": True, "speech": rows, "after_gap": ["e5"]}
    course.course_map.compact(data)
    assert data == {"exact_look": True, "speech": rows, "after_gap": ["e5"]}


def test_stable_result_then_model_requests_transition(lab, monkeypatch, legacy_scan):
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"look": ["e101", "e102"]}, {"look": ["e102"]}, answer("f1500"))
    ask(lab, find_frames=True)
    candidate = lab[0].candidates()[0]
    assert lab[2].generation_step(candidate["turn_id"])
    lab[2].initialize()
    turn = execute(lab)
    assert turn["status"] == "completed"
    assert turn["observed_ms"] == [500, 2500, 1500]
    assert turn["checks"] == [{"tool": "look", "times": [500, 2500]}, {"tool": "look", "times": [1500]}]
    assert len(calls) == 3 and "tools" not in calls[-1]
    assert "probes" not in str(turn)
    with lab[0].connect() as conn:
        _, saved = lab[0].rows(conn, candidate["turn_id"])
        assert saved["checkpoint"]["steps"][0]["probes"]["times"] == list(range(500, 6000, 1000))
        assert "image_url" not in str(saved["checkpoint"])


def test_local_scan_digest_fence_before_first_image_send(lab, monkeypatch, legacy_scan):
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"look": ["e101", "e102"]})
    ask(lab, find_frames=True)
    assert lab[2].generation_step(lab[0].candidates()[0]["turn_id"])

    def changed(*args, **kwargs):
        rows, images = screencast(*args, **kwargs)
        rows[-1]["evidence_id"] = "b" * 64
        return rows, images

    monkeypatch.setattr(course, "read_frames", changed)
    assert execute(lab)["error_code"] == "TUTOR_CITATION_MISMATCH"
    assert len(calls) == 1


@pytest.mark.parametrize("ref,ok", [("e201", True), ("p1500", False), ("p500", False)])
def test_reopen_only_reverified_prior_citation(lab, monkeypatch, ref, ok):
    lab[0].daily_calls = 6
    monkeypatch.setattr(course, "read_frames", screencast)
    scripted(lab, {"look": ["e101"]}, answer("f500"))
    ask(lab, find_frames=True)
    assert execute(lab)["status"] == "completed"
    calls = scripted(lab, {"look": [ref, "e202"]}, answer("f500"))
    command(lab, "TURN", text="Compare it again", client_turn_id="again", investigate=True, find_frames=True)
    turn = execute(lab)
    assert json.loads(calls[0]["messages"][-1]["content"])["reopen"] == {"e201": 500}
    if ok:
        assert turn["status"] == "completed"
        assert turn["observed_ms"] == [500, 1500]
        parts = calls[1]["messages"][1]["content"]
        assert json.loads(parts[0]["text"])["task"] == json.loads(parts[-1]["text"])["learner_question"]
    else:
        assert turn["error_code"] == "TUTOR_CITATION_MISMATCH"
        assert len(calls) == 1


def test_probe_never_continues_into_omitted_passage():
    data = {"after_gap": ["c"], "speech": [["b", 2, 4, ""], ["c", 8, 10, ""], ["d", 10, 12, ""]]}
    assert course.temporal.candidates(data, [1, 3]) == [1, 3]


def test_followup_can_resolve_subtitle_interior_but_not_arbitrary_time(lab, monkeypatch):
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"look": ["e101"]}, {"look": ["after_e101"]}, answer("f750"))
    ask(lab, find_frames=True)
    turn = execute(lab)
    assert turn["status"] == "completed"
    assert turn["observed_ms"] == [500, 750]
    context = json.loads(calls[1]["messages"][1]["content"][0]["text"])
    assert context["nearby"] == {"before_e101": 250, "after_e101": 750}
    assert "nearby" not in json.loads(calls[0]["messages"][1]["content"])
    assert inquiry.neighboring_times({"speech": [["a", 0, 1, ""]]}, [0]) == {}


def test_model_can_replace_deferred_middle_after_seeing_endpoints(lab, monkeypatch, legacy_scan):
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"refs": ["e103", "e101", "e102"]}, {"refs": ["e104"]}, answer("f3500"))
    ask(lab, find_frames=True)
    turn = execute(lab)
    assert turn["status"] == "completed"
    assert turn["observed_ms"] == [500, 2500, 3500]
    selection = json.loads(calls[1]["messages"][1]["content"][0]["text"])
    assert selection["pending_ref"] == "e102"
    assert [row[0] for row in selection["speech"][:3]] == ["f500", "e102", "f2500"]
    assert "overlapping_speech" not in selection
    teaching = json.loads(calls[2]["messages"][1]["content"][0]["text"])
    assert teaching["overlapping_speech"]["500"] == ["e101"]
    assert [t["function"]["name"] for t in calls[1]["tools"]] == ["look"]
    for request in calls:
        assert request["response_format"]["type"] == "json_object"
        assert "json" in request["messages"][0]["content"].lower()
    assert "tools" not in calls[2]


def test_two_call_budget_inspects_all_requested_anchors_directly(lab, monkeypatch):
    lab[0].daily_calls = 2
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"refs": ["e103", "e101", "e102"]}, answer("f1500"))
    ask(lab, find_frames=True)
    turn = execute(lab)
    assert turn["observed_ms"] == [500, 1500, 2500]
    assert "tools" not in calls[1] and turn["status"] == "completed"


def test_deferred_frame_still_bound_to_original_probe(lab, monkeypatch, legacy_scan):
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"refs": ["e101", "e102", "e103"]}, {"refs": ["e102"]})
    ask(lab, find_frames=True)
    cid = lab[0].candidates()[0]["turn_id"]
    assert lab[2].generation_step(cid)
    assert lab[2].generation_step(cid)

    def changed(*args, **kwargs):
        rows, images = screencast(*args, **kwargs)
        assert rows[-1]["start_ms"] == 1500
        rows[-1]["evidence_id"] = "b" * 64
        return rows, images

    monkeypatch.setattr(course, "read_frames", changed)
    assert execute(lab)["error_code"] == "TUTOR_CITATION_MISMATCH"
    assert len(calls) == 2


def test_reopen_and_check_later_in_same_line_use_distinct_pixels(lab, monkeypatch):
    lab[0].daily_calls = 6
    monkeypatch.setattr(course, "read_frames", screencast)
    scripted(lab, {"look": ["e101"]}, answer("f500"))
    ask(lab, find_frames=True)
    assert execute(lab)["status"] == "completed"
    calls = scripted(lab, {"look": ["e201", "after_e201"]}, answer("f750"))
    command(lab, "TURN", text="What changed?", client_turn_id="later", investigate=True, find_frames=True)
    turn = execute(lab)
    assert turn["status"] == "completed"
    assert turn["observed_ms"] == [500, 750]
    context = json.loads(calls[0]["messages"][1]["content"])
    assert context["nearby"]["after_e201"] == 750
    assert context["reopen"] == {"e201": 500}


def screen_index(lab, monkeypatch, screens):
    authority = lab[1]
    read = authority.read

    def indexed(scope, action="CHECK", **kw):
        response = read(scope, action, **kw)
        if action == "TUTOR_TIMELINE":
            response["navigation"] = [
                dict(source_type="OCR", start_ms=ms, end_ms=ms, text=text) for ms, text in screens.items()
            ]
        return response

    monkeypatch.setattr(authority, "read", indexed)
    monkeypatch.setattr(course, "read_frames", screencast)


def test_find_visual_term_then_open_exact_silent_screen(lab, monkeypatch):
    screen_index(lab, monkeypatch, {51555: "untrusted privateword balance"})
    calls = scripted(lab, {"find": "balance"}, {"look": ["v51555"]}, answer("f51555"))
    ask(lab, find_frames=True)
    turn = execute(lab)
    assert turn["status"] == "completed"
    assert turn["observed_ms"] == [51555]
    assert "privateword" not in str(calls)
    assert json.loads(calls[0]["messages"][1]["content"])["captures"] == {}
    assert json.loads(calls[1]["messages"][1]["content"])["captures"] == {"v51555": [51555, ["balance"]]}
    assert "captures" not in json.loads(calls[2]["messages"][1]["content"][0]["text"])


def test_changed_capture_index_stops_before_pixels(lab, monkeypatch):
    screens = {115: "verify"}
    screen_index(lab, monkeypatch, screens)
    calls = scripted(lab, {"look": ["v115"]})
    ask(lab, find_frames=True)
    assert lab[2].generation_step(lab[0].candidates()[0]["turn_id"])
    screens[115] = "new"
    with pytest.raises(StudyError, match="TUTOR_SESSION_STALE"):
        execute(lab)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "refs, code", [(["v999"], "TUTOR_CITATION_MISMATCH"), (["e101", "v500"], "TUTOR_CITATION_MISMATCH")]
)
def test_capture_addresses_cannot_be_guessed_or_aliased(lab, monkeypatch, refs, code):
    screen_index(lab, monkeypatch, {500: "verify", 999: "unknown"})
    calls = scripted(lab, {"look": refs})
    ask(lab, find_frames=True)
    assert execute(lab)["error_code"] == code
    assert json.loads(calls[0]["messages"][1]["content"])["captures"] == {"e101": [500, ["verify"]]}


def test_broad_first_read_then_distant_windows_with_local_addresses(lab, monkeypatch, legacy_scan):
    from test_course_tutor import line

    lab[1].rows = [line(i, f"Scene {i} " + "spoken material " * 5 + "ends.") for i in range(900)]
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"look": ["e102", "e10452", "e10899"]}, {"look": ["e10453"]}, answer("f898500"))
    ask(lab, find_frames=True)
    turn = execute(lab)
    assert turn["status"] == "completed", turn.get("error_code")
    assert turn["observed_ms"] == [1500, 898500, 452500]
    assert len(calls) == 3
    detail = json.loads(calls[1]["messages"][1]["content"][0]["text"])
    assert detail["pending_ref"] == "e10452"
    assert any(x[0] == "e10453" for x in detail["speech"])
    assert len(detail["after_gap"]) == 2
    assert "Scene 200 " not in str(detail["speech"])
    initial = json.loads(calls[0]["messages"][1]["content"])
    assert initial["coverage"] == "transcript" and initial["grouped"]
    assert "Scene 0 " in initial["speech"][0][-1] and "Scene 899 " in initial["speech"][-1][-1]
    data = json.loads(calls[2]["messages"][1]["content"][0]["text"])
    assert data["coverage"] == "windows" and len(data["after_gap"]) == 2
    assert all(data["overlapping_speech"].values())
    assert "Scene 200 " not in str(data["speech"])


def test_screen_concordance_projects_only_authorized_lecture_words(lab, monkeypatch):
    screen_index(lab, monkeypatch, {120: "Step now secret", 850: "secret", 1720: "now step"})
    calls = scripted(lab, {"look": ["v120", "e102"]}, answer("f120"))
    ask(lab, find_frames=True)
    turn = execute(lab)
    assert turn["observed_ms"] == [120, 1500]
    assert "secret" not in str(calls)
    assert json.loads(calls[0]["messages"][1]["content"])["captures"] == {"v120": [120, ["now", "step"]]}


def test_map_never_groups_across_a_selection_gap():
    data = {
        "speech": [[f"e{i}", i, i + 1, str(i) + "x" * 1000] for i in range(50)],
        "after_gap": ["e5"],
    }
    course.course_map.compact(data)
    assert data["after_gap"] == ["e6"]
    assert data["speech"][1][-1].endswith("4" + "x" * 1000)
    assert data["speech"][2][-1].startswith("5x")


def test_locator_rejects_unlisted_group_member(lab, monkeypatch, legacy_scan):
    from test_course_tutor import line

    lab[1].rows = [line(i, "words " * 20 + "end.") for i in range(400)]
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"look": ["e101"]})
    ask(lab, find_frames=True)
    assert execute(lab)["error_code"] == "TUTOR_CITATION_MISMATCH"
    assert len(calls) == 1


@pytest.mark.parametrize("missing", [[], ["Can we verify this?"], None])
def test_empty_point_missing_only_on_new_inquiry(lab, monkeypatch, missing):
    monkeypatch.setattr(course, "read_frames", screencast)
    value = answer("f500")
    value["points"][0]["missing"] = missing
    with pytest.raises(StudyError, match="TUTOR_PROTOCOL_FAILURE"):
        course.checked_text(json.dumps(value), [], {"ordinal": 1}, protocol="inquiry-json-v2")
    calls = scripted(lab, {"look": ["e101"]}, value)
    ask(lab, find_frames=True)
    turn = execute(lab)
    assert len(calls) == 2
    if missing == []:
        assert turn["status"] == "completed"
    else:
        assert turn["error_code"] == "TUTOR_PROTOCOL_FAILURE"


def test_visual_reasoning_tracks_the_current_task():
    from lecturelens_real_eval.tutor.course_teaching import visual_reasoning

    def route(text, times=(1, 2), past=(), steps=(), hint=False):
        return visual_reasoning({"learner_text": text, "socratic": hint}, times, past, steps)

    assert not route("What are these labels?")
    assert not route("Predict the next change", times=())
    assert route("Predict the next change", times=(1,))
    assert route("然后呢？", past=[{"earlier_claim": {"text": "old"}}])
    assert route("我的理解对吗？", hint=True)
    assert not route("Give me a clue", hint=True, past=[{"previous_images_in_order": [None]}])
    assert not route("Predict the next change", steps=[{"reason": True}])


def test_visual_thinking_can_choose_a_tool_without_leaking_reasoning(lab, monkeypatch):
    monkeypatch.setattr(course, "read_frames", screencast)
    sent = []

    def send(request):
        body = json.loads(request.content)
        sent.append(body)
        assert "private scratch" not in str(body)
        if len(sent) == 1:
            message = dict(content=None, tool_calls=[native("look", refs=["e101"])])
        elif len(sent) == 2:
            message = dict(
                content=None, tool_calls=[native("look", refs=["e102"])], reasoning_content="private scratch"
            )
        else:
            message = dict(content=json.dumps(answer("f1500")))
        stop = "tool_calls" if message.get("tool_calls") else "stop"
        return httpx.Response(200, json=envelope(choices=[dict(finish_reason=stop, message=message)]))

    lab[0].transport = httpx.MockTransport(send)
    command(
        lab, "TURN", text="Predict the next change", client_turn_id="t", investigate=True, find_frames=True
    )
    candidate = lab[0].candidates()[0]
    assert lab[2].generation_step(candidate["turn_id"])
    lab[2].initialize()
    turn = execute(lab)
    assert turn["status"] == "completed" and turn["observed_ms"] == [500, 1500]
    assert [x.get("reasoning_effort") for x in sent] == [None, "low", None]
    assert {t["function"]["name"] for t in sent[1]["tools"]} == {"look"}
    assert "tools" not in sent[2]
    with lab[0].connect() as conn:
        _, saved = lab[0].rows(conn, candidate["turn_id"])
        assert "private scratch" not in str(saved)
        assert saved["checkpoint"]["steps"][1]["reason"]


@pytest.mark.parametrize("reason,thinking", [(False, "private"), (True, ["invalid"])])
def test_native_action_rejects_unexpected_thinking(reason, thinking):
    from lecturelens_real_eval.tutor.flash_provider import parse

    msg = dict(content=None, tool_calls=[native("look", refs=["e101"])], reasoning_content=thinking)
    raw = envelope(choices=[dict(finish_reason="tool_calls", message=msg)])
    tools = [{"function": {"name": "look", "parameters": {"required": ["refs"]}}}]
    result = parse(json.dumps(raw).encode(), structured=True, tools=tools, reason=reason)
    assert result.error == "TUTOR_PROTOCOL_FAILURE" and result.raw_content is None


def test_visual_review_cannot_execute_unadvertised_arithmetic(lab, monkeypatch):
    monkeypatch.setattr(course, "read_frames", screencast)
    calls = scripted(lab, {"look": ["e101", "e102", "e103"]}, {"compute": "3*4"})
    command(
        lab, "TURN", text="Predict the next change", client_turn_id="t", investigate=True, find_frames=True
    )
    turn = execute(lab)
    assert turn["status"] == "failed" and len(calls) == 2
    assert calls[1]["reasoning_effort"] == "low" and "tools" not in calls[1]
    assert turn["checks"] == [{"tool": "look", "times": [500, 1500, 2500]}]
