"""Visual Tutor protocol: actual PG transactions, simulated byte streams and synthetic course data."""

import base64
import hashlib
import json

import httpx
import pytest
from pydantic import ValidationError
from test_course_tutor import lab as course_lab
from test_course_tutor import line
from test_tutor import command
from test_tutor_flash import envelope

from lecturelens_agent.study.authority import EvidenceAuthority, signature
from lecturelens_agent.study.errors import StudyError
from lecturelens_real_eval.tutor import course
from lecturelens_real_eval.tutor.contracts import MAX_FRAMES, Command
from lecturelens_real_eval.tutor.course_answer import checked_answer
from lecturelens_real_eval.tutor.course_frames import PATH, read_frames, select_frames
from lecturelens_real_eval.tutor.light import LightTutorRuntime

lab = course_lab
SCOPE = dict(owner_id=34, course_id="demo", revision=1)
CAMERA = EvidenceAuthority("http://127.0.0.1:8000", "scope-transport")
JPEG = b"\xff\xd8simulated pixels\xff\xd9"


def screen_reply(text, *refs):
    return json.dumps({"points": [{"refs": refs, "text": text}]})


def capture(ms, jpeg=JPEG):
    digest = hashlib.sha256(jpeg).hexdigest()
    return dict(
        evidence_id=hashlib.sha256(f"tutor-frame-v1\n34\ndemo\n1\n{ms}\n{digest}".encode()).hexdigest(),
        at_ms=ms,
        jpeg=base64.b64encode(jpeg).decode(),
    )


def frames(scope, times, mutation=None, expected_ids=None):
    def serve(request):
        assert request.url.path == PATH and request.method == "POST"
        expected = SCOPE | dict(frame_ms=times)
        if expected_ids:
            expected["frame_ids"] = expected_ids
        assert json.loads(request.content) == expected
        stamp = request.headers["X-LectureLens-Timestamp"]
        assert request.headers["X-LectureLens-Signature"] == signature(
            CAMERA.secret, stamp, request.content, PATH
        )
        data = SCOPE | dict(frames=[capture(t) for t in times])
        if mutation:
            mutation(data)
        return httpx.Response(200, json=dict(data=data))

    return read_frames(CAMERA, scope, times, expected_ids=expected_ids, transport=httpx.MockTransport(serve))


def test_saved_pixels_are_requested_by_ordered_id_and_cannot_be_substituted():
    ids = [capture(t)["evidence_id"] for t in [42, 0]]
    rows, _ = frames(SCOPE, [42, 0], expected_ids=ids)
    assert [row["evidence_id"] for row in rows] == ids
    with pytest.raises(StudyError, match="TUTOR_CITATION_MISMATCH"):
        frames(SCOPE, [42, 0], expected_ids=list(reversed(ids)))


@pytest.mark.parametrize(
    "alter",
    [
        lambda d: d.update(owner_id=12),
        lambda d: d.update(revision=2),
        lambda d: d["frames"].reverse(),
        lambda d: d["frames"].pop(),
        lambda d: d["frames"][0].update(jpeg=capture(0, b"different")["jpeg"]),
        lambda d: d["frames"][0].update(evidence_id="0" * 64),
    ],
)
def test_scope_order_pixels_and_position_are_bound(alter):
    with pytest.raises(StudyError):
        frames(SCOPE, [0, 20], alter)


@pytest.mark.parametrize(
    "bad",
    [
        dict(frame_ms=[42, 42]),
        dict(frame_ms=[-2]),
        dict(frame_ms=[True]),
        dict(frame_ms=[0], anchor_ms=0),
        dict(find_frames=True, passage_only=True, anchor_ms=0),
        dict(frame_ms=list(range(MAX_FRAMES + 1))),
    ],
)
def test_no_silent_scope_widening_or_invalid_frames(bad):
    with pytest.raises(ValidationError):
        Command(**SCOPE, operation="TURN", session_id="session", client_turn_id="client", text="What?", **bad)


def test_search_respects_explicit_times_pins_and_budget(lab):
    store, auth, _, scope = lab
    visual = dict(frame_ms=[7600], find_frames=True)
    found = select_frames(visual, auth.rows, "At 00:32?", [], [], auth, scope)
    assert found == [7600, 32000] and not auth.actions.count("TUTOR_SEARCH")
    assert select_frames(visual, auth.rows, "Where?", [], [], auth, scope) == [7600, 31500]
    assert select_frames(
        dict(frame_ms=[40200, 9000], find_frames=True), auth.rows, "Where?", [], [], auth, scope
    ) == [40200, 9000, 31500]
    with pytest.raises(StudyError, match="TUTOR_FRAME_LIMIT"):
        select_frames(visual, auth.rows, "At 00:32 00:33 00:34?", [], [], auth, scope)
    with pytest.raises(StudyError, match="TUTOR_FRAMES_UNSUPPORTED"):
        LightTutorRuntime(store, auth).command(
            Command(**scope, operation="TURN", client_turn_id="c", text="Why?", **visual)
        )


def test_visual_reply_requires_a_current_image_reference():
    rows, _ = frames(SCOPE, [4200])
    for support in [[{"frame_ms": 4100}], [{"quote": "Step 0"}], [{"frame_ms": 4200, "quote": "Step 0"}]]:
        with pytest.raises(StudyError):
            checked_answer(
                json.dumps(dict(outcome="answered", steps=[dict(text="Green", support=support)])),
                [line(0), *rows],
                dict(ordinal=1, learner_text="What color?"),
            )


@pytest.mark.parametrize("changed", [False, True])
def test_two_images_one_charge_no_pixels_at_rest_and_revalidated_playback(lab, monkeypatch, changed):
    store, auth, runtime, scope = lab
    seen = []

    def read(authority, session, times, *, expected_ids=None):
        assert not expected_ids
        assert authority is auth and times == [4200, 0]
        seen.append(times)

        def mutate(data):
            if changed and len(seen) == 2:
                data["frames"][0] = capture(4200, b"\xff\xd8redrawn\xff\xd9")

        return frames(session, times, mutate)

    monkeypatch.setattr(course, "read_frames", read)
    sends = []

    def wire(request):
        sends.append(hashlib.sha256(request.content).hexdigest())
        assert json.loads(request.content)["thinking"]["type"] == "enabled"
        assert json.loads(request.content)["reasoning_effort"] == "low"
        assert "temperature" not in json.loads(request.content)
        doc, first, image1, second, image2, footer = json.loads(request.content)["messages"][1]["content"]
        assert json.loads(doc["text"])["pinned_ms"] == [4200, 0]
        assert "learner_question" not in json.loads(doc["text"])
        order, question, _ = footer["text"].split("\n", 2)
        assert "Image 2 (f0) → Image 1 (f4200)" in order
        assert json.loads(question) == {"learner_question": "Compare"}
        assert "ref f4200" in first["text"] and "ref f0" in second["text"]
        assert json.loads(request.content)["response_format"]["type"] == "json_object"
        assert '["f4200","f0"]' in footer["text"]
        assert (
            image1
            == image2
            == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + capture(0)["jpeg"]}}
        )
        ref = json.loads(doc["text"])["speech"][4][0]
        content = screen_reply("A visual change", "f0", "f4200", ref)
        return httpx.Response(
            200,
            json=envelope(
                choices=[
                    dict(
                        finish_reason="stop",
                        message=dict(content=content, reasoning_content="private-calculation"),
                    )
                ]
            ),
        )

    store.transport = httpx.MockTransport(wire)
    cmd = dict(client_turn_id="visual", text="Compare", frame_ms=[4200, 0])
    command(lab, "TURN", **cmd)
    assert command(lab, "TURN", **cmd)["replayed"]
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        command(lab, "TURN", **(cmd | dict(frame_ms=[0, 4200])))
    runtime.execute(store.candidates()[0])
    result = command(lab, "GET")["turns"][0]
    assert result["observed_ms"] == [4200, 0] and len(seen) == 2 and len(sends) == 1
    if changed:
        assert not result["answer"] and result["error_code"] == "TUTOR_CITATION_MISMATCH"
        assert "observed_frames" not in result
        assert "aligned_speech" not in result
    else:
        assert result["status"] == "completed" and len(result["citations"]) == 3
        assert [f["start_ms"] for f in result["observed_frames"]] == [4200, 0]
        assert [f["evidence_id"] for f in result["observed_frames"]] == [
            capture(t)["evidence_id"] for t in (4200, 0)
        ]
        assert all(
            set(f) == {"start_ms", "end_ms", "source_type", "evidence_id"} for f in result["observed_frames"]
        )
        assert result["citations"][0]["evidence_id"] == capture(0)["evidence_id"]
        assert result["citations"][0]["source_type"] == "FRAME"
        assert result["aligned_speech"] == [
            dict(evidence_id=auth.rows[0]["evidence_id"], start_ms=0, end_ms=1000, cited=False),
            dict(evidence_id=auth.rows[4]["evidence_id"], start_ms=4000, end_ms=5000, cited=True),
        ]
    with store.connect() as conn:
        cp = conn.execute("SELECT checkpoint FROM tutor_turn").fetchone()["checkpoint"]
        assert sends == [r["request_sha256"] for r in conn.execute("SELECT * FROM tutor_personal_call")]
    assert "private-calculation" not in str(cp) and "private-calculation" not in str(result)
    assert capture(0)["jpeg"] not in str(cp) and "image_url" not in str(cp)
    assert not store.candidates()


def test_visual_followup_uses_the_latest_question_only_with_identical_ordered_images(lab, monkeypatch):
    store, _, runtime, _ = lab
    monkeypatch.setattr(course, "read_frames", lambda a, s, times, **kw: frames(s, times))
    history = []

    def wire(request):
        parts = json.loads(request.content)["messages"][1]["content"]
        previous = json.loads(parts[0]["text"])["dialogue"]
        instructions = parts[-1]["text"]
        (question,) = [text for text in instructions.split("\n") if text.startswith('{"learner_question"')]
        history.append((previous, json.loads(question), instructions))
        return httpx.Response(
            200,
            json=envelope(
                choices=[
                    dict(finish_reason="stop", message=dict(content=screen_reply("Read", "f0", "f4200")))
                ]
            ),
        )

    store.transport = httpx.MockTransport(wire)
    for i, times in enumerate(([0, 4200], [0, 4200], [4200, 0])):
        text = f'Query "{i}"\nDo I know enough?'
        command(lab, "TURN", client_turn_id=f"visual{i}", text=text, frame_ms=times)
        runtime.execute(store.candidates()[0])
        result = command(lab, "GET")["turns"][i]
        assert result["status"] == "completed"
        previous, task, instructions = history[i]
        assert len(previous) == i
        if i:
            assert previous[0]["previous_images_in_order"] == ["f0", "f4200"]
            assert previous[0]["answer"][0]["sources"] == ["f0", "f4200"]
        assert task == {"learner_question": text}
        assert ("same images for a follow-up" in instructions) == (i == 1)


def test_missing_image_fails_before_model_reservation(lab, monkeypatch):
    store, auth, runtime, _ = lab

    def missing(*args, **kwargs):
        raise StudyError("TUTOR_FRAME_UNAVAILABLE")

    monkeypatch.setattr(course, "read_frames", missing)
    command(lab, "TURN", client_turn_id="blind", text="What?", frame_ms=[42])
    runtime.execute(store.candidates()[0])
    result = command(lab, "GET")["turns"][0]
    assert result["error_code"] == "TUTOR_FRAME_UNAVAILABLE" and result["model_calls"] == 0
    assert not auth.requests
    with store.connect() as conn:
        assert not conn.execute("SELECT * FROM tutor_personal_call").fetchall()


def test_preview_is_only_scoped_positions_without_model_or_history(lab):
    store, auth, runtime, _ = lab
    listing = command(lab, "LIST")
    assert listing["supports_frame_search"] and listing["supports_frames_only"]
    auth.actions.clear()
    query = Command(**SCOPE, operation="LOCATE", text="Where?", frame_ms=[113], find_frames=True)
    assert runtime.command(query) == {**SCOPE, "frame_ms": [113, 31500]}
    assert auth.actions[0] == auth.actions[-1] == "CHECK"
    assert "TUTOR_TIMELINE" in auth.actions
    assert command(lab, "GET")["turns"] == []
    with store.connect() as conn:
        assert not conn.execute("SELECT 1 FROM tutor_personal_call").fetchone()
    with pytest.raises(StudyError, match="COURSE_UNAVAILABLE_OR_CHANGED"):
        runtime.command(query.model_copy(update={"revision": 2}))
    for change in (
        dict(session_id="already-existing"),
        dict(frames_only=True),
        dict(text="  "),
        dict(find_frames=False),
    ):
        with pytest.raises(ValidationError):
            Command.model_validate(query.model_dump() | change)


@pytest.mark.parametrize("find", [False, True])
def test_frames_only_send_excludes_past_questions_and_every_transcript_even_after_local_search(
    lab, monkeypatch, find
):
    store, auth, runtime, _ = lab
    monkeypatch.setattr(course, "read_frames", lambda a, s, times, **kw: frames(s, times))
    command(lab, "TURN", client_turn_id="previous", text="OLDER_DISCUSSION")
    runtime.execute(store.candidates()[0])
    assert command(lab, "GET")["turns"][0]["status"] == "completed"
    auth.actions.clear()
    delivered = []

    def wire(request):
        content = json.loads(request.content)["messages"][1]["content"]
        data = json.loads(content[0]["text"])
        assert data["dialogue"] == data["speech"] == data["derived"] == []
        assert data["coverage"] == "frames"
        assert not any(data["overlapping_speech"].values())
        assert "OLDER_DISCUSSION" not in str(content) and "Step 1 now" not in str(content)
        ms = data["observed_ms"][0]
        delivered.append(ms)
        message = {"content": screen_reply("A red square.", f"f{ms}")}
        return httpx.Response(200, json=envelope(choices=[dict(finish_reason="stop", message=message)]))

    store.transport = httpx.MockTransport(wire)
    cmd = dict(
        client_turn_id="vis", text="What is visible?", find_frames=find, frame_ms=[] if find else [4500]
    )
    command(lab, "TURN", **cmd, frames_only=True)
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        command(lab, "TURN", **cmd)
    runtime.execute(store.candidates()[0])
    reply = command(lab, "GET")["turns"][-1]
    assert reply["status"] == "completed" and reply["frames_only"]
    assert reply["aligned_speech"] == []
    assert "transcript" not in reply
    assert [c["source_type"] for c in reply["citations"]] == ["FRAME"]
    assert delivered == ([31500] if find else [4500])
    assert ("TUTOR_TIMELINE" in auth.actions) == find
    with pytest.raises(ValidationError):
        Command(**SCOPE, operation="TURN", session_id="s", text="?", client_turn_id="t", frames_only=True)
