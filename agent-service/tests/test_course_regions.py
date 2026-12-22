"""An area is a restriction on the original, including when a saved question resurfaces."""

import base64
import json
from io import BytesIO

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError
from test_course_frames import SCOPE, capture, frames, screen_reply
from test_course_tutor import lab as course_lab
from test_learning_plan import detail, guided, remember
from test_tutor import command
from test_tutor_flash import envelope

from lecturelens_agent.study.errors import StudyError
from lecturelens_real_eval.tutor import course
from lecturelens_real_eval.tutor.contracts import Command, FrameRegion
from lecturelens_real_eval.tutor.course_layout import region_pixels

lab = course_lab
REGION = dict(width=32, height=24, left=3, top=12, right=22, bottom=24)


def colored():
    rgb = Image.new("RGB", (32, 24), "blue")
    rgb.paste("green", (3, 12, 22, 24))
    out = BytesIO()
    rgb.save(out, "JPEG", quality=95, comment=b"hidden thumbnail")
    return out.getvalue()


JPEG = colored()


def selection():
    return dict(
        client_turn_id="panel",
        text="What color is the marked area?",
        frame_ms=[500, 0],
        frames_only=True,
        frame_crop=dict(region=REGION, frame_ids=[capture(ms, JPEG)["evidence_id"] for ms in [500, 0]]),
    )


def install(monkeypatch):
    def sample(authority, scope, times, **params):
        def original(data):
            data.update(frames=[capture(ms, JPEG) for ms in times])

        return frames(scope, times, original, **params)

    monkeypatch.setattr(course, "read_frames", sample)


@pytest.mark.parametrize(
    "bad", [dict(left=-1), dict(top=12.5), dict(top=True), dict(right=33), dict(bottom=12), dict(left=22)]
)
def test_never_round_or_clip_an_invalid_edge(bad):
    with pytest.raises(ValidationError):
        FrameRegion(**(REGION | bad))


@pytest.mark.parametrize("bad", [dict(find_frames=True), dict(frames_only=False), dict(frame_ms=[500])])
def test_a_crop_requires_an_explicit_one_to_one_selection(bad):
    with pytest.raises(ValidationError):
        Command(**SCOPE, session_id="s", operation="TURN", **(selection() | bad))


def test_unreadable_regions_cannot_revert_to_the_original():
    with pytest.raises(StudyError, match="TUTOR_FRAME_UNAVAILABLE"):
        region_pixels(b"invalid", FrameRegion(**REGION))


def test_the_same_restricted_pixels_reach_a_question_and_delayed_coaching(lab, monkeypatch):
    store, _, runtime, _ = lab
    install(monkeypatch)
    assert command(lab, "LIST")["supports_frame_crop"]
    sent = []

    def wire(request):
        messages = json.loads(request.content)["messages"]
        body = messages[1]["content"]
        urls = [item["image_url"]["url"] for item in body if item["type"] == "image_url"]
        sent.append(urls)
        assert all(url.startswith("data:image/png;base64,") for url in urls)
        assert "selected rectangle" in messages[0]["content"]
        assert "Measured screen layout" not in str(body)
        if len(sent) == 1:
            data = json.loads(body[0]["text"])
            assert data["speech"] == data["dialogue"] == data["derived"] == []
            content = screen_reply("Green.", "f500")
        else:
            data = json.loads(body[-1]["text"])
            assert data["method_links"] == [500]
            content = "[[question 500]]\nconfuse directions\nWhat do you notice?\nCompare the edges."
        return httpx.Response(
            200, json=envelope(choices=[dict(finish_reason="stop", message=dict(content=content))])
        )

    store.transport = httpx.MockTransport(wire)
    params = selection()
    command(lab, "TURN", **params)
    changed = {**params["frame_crop"], "region": {**REGION, "top": 13}}
    with pytest.raises(StudyError, match="REQUEST_KEY_CONFLICT"):
        command(lab, "TURN", **(params | dict(frame_crop=changed)))
    runtime.execute(store.candidates()[0])
    turn = command(lab, "GET")["turns"][0]
    assert turn["status"] == "completed" and turn["region"] == REGION
    assert turn["citations"][0]["region"] == REGION and "image_url" not in str(turn)
    assert turn["observed_ms"] == [500, 0] and turn["frame_crop"] == params["frame_crop"]
    topic = remember(lab, turn_id=turn["turn_id"])
    assert detail(lab, topic)["topic"]["origin"]["sources"][0]["region"] == REGION
    guided(lab, topic)
    runtime.execute(store.candidates()[0])
    reply = command(lab, "GET")["turns"][-1]
    assert reply["status"] == "completed" and reply["citations"][0]["region"] == REGION
    assert reply["region"] == REGION and reply["observed_ms"] == [500]
    continuation = command(
        lab, "CREATE", session_id=None, prior_turn_id=turn["turn_id"], request_key="branch"
    )
    assert continuation["continuation"]["frame_crop"] == params["frame_crop"]
    assert continuation["continuation"]["frames_only"]
    assert [len(parts) for parts in sent] == [2, 1]
    expected = Image.open(BytesIO(JPEG)).crop((3, 12, 22, 24)).resize((38, 24), Image.Resampling.NEAREST)
    for url in sent[0] + sent[1]:
        image = Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1])))
        assert image.size == expected.size and image.tobytes() == expected.tobytes()
        assert not image.info
    with store.connect() as conn:
        assert all(
            "image_url" not in str(row) and sent[0][0] not in str(row)
            for row in conn.execute("SELECT checkpoint FROM tutor_turn")
        )


@pytest.mark.parametrize("swap", [False, True])
def test_digest_order_or_dimension_mismatch_prevents_any_provider_request(lab, monkeypatch, swap):
    store, auth, runtime, _ = lab
    install(monkeypatch)
    params = selection()
    if swap:
        params["frame_crop"]["frame_ids"].reverse()
    else:
        params["frame_crop"]["region"] = {**REGION, "width": 33}
    command(lab, "TURN", **params)
    runtime.execute(store.candidates()[0])
    assert command(lab, "GET")["turns"][0]["status"] == "failed"
    with store.connect() as conn:
        assert not conn.execute("SELECT 1 FROM tutor_personal_call").fetchone()
    assert not auth.requests
