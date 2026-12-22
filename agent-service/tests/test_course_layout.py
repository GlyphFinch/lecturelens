"""Pixel observations from synthetic scan lines, without a model or course media."""

import base64
import json
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from lecturelens_real_eval.tutor import course_frames, screen_detail
from lecturelens_real_eval.tutor.course_layout import _grids, _trace, divided_band, measure, row_layout


def strip(changed=(), shift=0, shade=(25, 80, 220), duplicate=False):
    frame = Image.new("RGB", (240, 128), "white")
    for y in [24, 80] if duplicate else [24]:
        for i in range(6):
            x = 24 + shift + 32 * i
            frame.paste(shade if i in changed else (200, 10, 20), (x, y, x + 31, y + 24))
    data = BytesIO()
    frame.save(data, "JPEG", quality=96, subsampling=0)
    return data.getvalue()


def test_only_aligned_unambiguous_color_strips_contribute_to_a_comparison():
    before, after = strip(), strip([0, 1, 5])
    for pair in ((before, after), (after, before)):
        assert "change at offsets 0–1, 5;" in course_frames.compare_fills(*pair)
    hues = []
    colors = course_frames.compare_fills(before, after, palette=True, hues=hues)
    assert hues == [[0] * 6, [7, 7, 0, 0, 0, 7]]
    assert "0–1: Image 1 red" in colors and "Image 2 blue" in colors and "2–4: same fill" in colors
    assert "0–1: Image 1 blue" in course_frames.compare_fills(after, before, palette=True)
    for other in (b"bad", strip(shift=8), strip(duplicate=True), strip([0], shade=(170, 10, 20))):
        assert course_frames.compare_fills(before, other) is None


def test_no_color_observations_on_crops_or_earlier_checkpoints(monkeypatch):
    document = dict(observed_ms=[90, 20], reply_instructions="Compare", learner_question="Changes?")
    messages = [{"role": "system", "content": "Read"}, {"role": "user", "content": json.dumps(document)}]
    images = []
    for data in (strip(), strip([1])):
        url = "data:image/jpeg;base64," + base64.b64encode(data).decode()
        images.extend([{"type": "text", "text": "source"}, {"type": "image_url", "image_url": {"url": url}}])

    hues = []

    def wire(layout, region=None):
        return course_frames.model_input(
            messages,
            images,
            mark_images=True,
            layout=layout,
            question_after_images=True,
            region=region,
            fill_hues=hues,
            compare_detail=region is not None,
        )[0]

    assert b"change at offsets 1;" in wire("fills")
    assert not hues
    wire("palette")
    assert hues == [[0] * 6, [0, 7, 0, 0, 0, 0]]
    hues.clear()
    monkeypatch.setattr(course_frames, "compare_fills", lambda *_: pytest.fail("unexpected measurement"))
    monkeypatch.setattr(course_frames, "paired_detail", lambda *_: pytest.fail("unexpected detail"))
    wire("diagram")
    wire("fills", dict(width=240, height=128, left=2, top=68, right=98, bottom=120))
    wire("palette", dict(width=240, height=128, left=2, top=68, right=98, bottom=120))
    assert not hues


def test_partial_grid_needs_continuing_sides_and_unambiguous_interior_divisions():
    y = np.full((144, 240), 210, dtype=np.int16)
    for x in (24, 184):
        y[20:100, x : x + 2] = 20
    for x in range(56, 184, 32):
        y[20:60, x : x + 2] = 20
    hint = divided_band(y)
    assert "4 regular interior" in hint and "below" in hint
    assert "above" in divided_band(y[::-1])
    assert not divided_band(y[:60])
    assert not divided_band(np.concatenate([y, y], axis=1))
    assert not divided_band(np.tile(y[:60], (2, 1)))
    assert not divided_band(y * 0)
    data = BytesIO()
    Image.fromarray(y.astype("uint8")).convert("RGB").save(data, "JPEG")
    assert "regular interior" in row_layout(data.getvalue(), diagrams=True)
    assert "regular interior" not in (row_layout(data.getvalue()) or "")


def signals(ys, high, low, marks=4):
    panel = np.full((160, 160), low, dtype=np.int16)
    for y in ys:
        for x in range(0, 12 * marks, 12):
            panel[y - 3 : y + 4, x + 4 : x + 9] = high
    return panel


@pytest.mark.parametrize("high,low", [(210, 10), (10, 210)])
def test_regular_spacing_and_separated_marks_survive_low_contrast_noise(high, low):
    before = signals([20, 34, 48, 76], high, low)
    after = signals([20, 34, 48, 62], high, low)
    noise = np.random.default_rng(1).integers(-6, 7, before.shape, dtype=np.int16)
    [prior] = list(_grids(before + noise))
    [now] = list(_grids(after + noise))
    assert prior["double_spaced_pairs"] == [[48, 76]]
    assert prior["pitch_px"] == now["pitch_px"] == 14
    assert "double_spaced_pairs" not in now
    assert now["row_centers_y"] == [20, 34, 48, 62]
    assert now["separate_marks_by_y"]["62"] == 4


def test_no_geometry_from_an_isolated_mark_or_an_irregular_pattern():
    assert not list(_grids(signals([20, 40], 0, 200)))
    assert not list(_grids(signals([20, 31, 100], 200, 0)))
    assert not list(_grids(signals([20, 32, 44], 200, 0, marks=2)))
    assert not list(_grids(signals([20, 32, 44], 209, 200)))
    assert measure(b"not an image") is None
    assert row_layout(b"not an image") is None


def test_trace_distinguishes_number_of_rows_from_number_of_marks_and_excludes_cropped_diagrams():
    panel = np.roll(signals([20, 34, 48, 76], 230, 20), 4, axis=1)
    (grid,) = _grids(panel)
    trace = _trace(panel, grid)
    assert "4 ink rows" in trace and trace.count("4 marks on ONE row") == 4
    assert "BLANK" in trace and "separates the last two" in trace
    shifted = np.roll(panel, -8, axis=1)
    assert _trace(shifted, grid) is None
    broken = panel.copy()
    broken[30:40] = np.roll(broken[30:40], 15, axis=1)
    assert _trace(broken, grid) is None


def test_line_observation_is_bound_to_image_order_and_keeps_the_current_learner_request_last(monkeypatch):
    traces = {b"early": "earlier rows", b"late": "later rows"}
    monkeypatch.setattr(course_frames, "row_layout", traces.__getitem__)
    document = {"observed_ms": [900, 10], "reply_instructions": "Check", "learner_question": "Did it move?"}
    messages = [{"role": "system", "content": "Read"}, {"role": "user", "content": json.dumps(document)}]
    images = []
    for data in (b"late", b"early"):
        url = "data:image/jpeg;base64," + base64.b64encode(data).decode()
        images.extend([{"type": "text", "text": "link"}, {"type": "image_url", "image_url": {"url": url}}])
    body, length = course_frames.model_input(
        messages, images, mark_images=True, layout="rows", question_after_images=True
    )
    parts = json.loads(body)["messages"][1]["content"]
    assert parts[2] == images[1] and parts[4] == images[3]
    assert length == sum(len(p["image_url"]["url"]) for p in (images[1], images[3]))
    footer = parts[-1]["text"]
    assert "Image 1 (f900):\nlater rows" in footer
    assert "Image 2 (f10):\nearlier rows" in footer
    assert footer.index("earlier rows") < footer.index('{"learner_question":"Did it move?"}')
    assert footer.count("Did it move?") == 1


def test_only_new_camera_requests_get_an_advisory_measurement_bound_to_the_right_jpeg(monkeypatch):
    measured = []

    def geometry(frame):
        measured.append(frame)
        return {"height": 20} if frame == b"first" else None

    monkeypatch.setattr(course_frames, "measure", geometry)
    messages = [
        {"role": "system", "content": "Check"},
        {"role": "user", "content": json.dumps({"observed_ms": [700, 0], "reply_instructions": "Read"})},
    ]
    images = []
    for data in (b"first", b"second"):
        url = "data:image/jpeg;base64," + base64.b64encode(data).decode()
        images.extend([{"type": "text", "text": "source"}, {"type": "image_url", "image_url": {"url": url}}])
    previous, size = course_frames.model_input(messages, images, mark_images=True)
    assert not measured and b"height" not in previous
    body, current_size = course_frames.model_input(messages, images, mark_images=True, layout=True)
    assert current_size == size
    assert measured == [b"first", b"second"]
    request = json.loads(body)["messages"][1]["content"]
    assert "[[f700]]" in request[1]["text"] and "height" in request[1]["text"]
    assert "[[f0]]" in request[3]["text"] and "height" not in request[3]["text"]
    assert request[2] == images[1] and request[4] == images[3]
    assert course_frames.model_input(messages, images, mark_images=True) == (previous, size)


def test_low_resolution_detail_view_preserves_every_source_pixel_and_counts_the_actual_urls():
    def jpeg(w, h):
        image = Image.new("RGB", (w, h), "#def128")
        image.paste((40, 10, 0), (2, 2, 10, 6))
        output = BytesIO()
        image.save(output, format="JPEG")
        return output.getvalue()

    a, b = jpeg(320, 180), jpeg(1280, 720)
    document = {"observed_ms": [9900, 990], "reply_instructions": "Check", "learner_question": "Compare"}
    messages = [{"role": "system", "content": "Read"}, {"role": "user", "content": json.dumps(document)}]
    images = []
    for data in (a, b):
        url = "data:image/jpeg;base64," + base64.b64encode(data).decode()
        images.extend([{"type": "text", "text": "source"}, {"type": "image_url", "image_url": {"url": url}}])
    body, length = course_frames.model_input(
        messages, images, mark_images=True, layout="detail", question_after_images=True
    )
    parts = json.loads(body)["messages"][1]["content"]
    urls = [p["image_url"]["url"] for p in parts if p["type"] == "image_url"]
    assert len(urls) == 2 and length == sum(map(len, urls))
    assert urls[1] == images[3]["image_url"]["url"]
    assert urls[0].startswith("data:image/png;base64,")
    assert images[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    native = np.asarray(Image.open(BytesIO(a)))
    zoom = np.asarray(Image.open(BytesIO(base64.b64decode(urls[0].split(",")[1]))))
    np.testing.assert_array_equal(zoom, native.repeat(2, axis=0).repeat(2, axis=1))
    assert "Image 2 (f990) → Image 1 (f9900)" in parts[-1]["text"]


def test_single_frame_reports_similarity_without_presuming_selection():
    hues = []
    assert "No distinct fill" in course_frames.single_fills(strip(), hues)
    assert hues == [[0] * 6]
    assert "blue" in course_frames.single_fills(strip([2]))
    for other in (b"bad", strip(duplicate=True), strip([0], shade=(170, 10, 20))):
        assert course_frames.single_fills(other) is None


def test_same_detail_keeps_pixels_and_pin_order_without_choosing_between_equal_changes():
    def raster(x_values):
        source = Image.new("RGB", (512, 256), "white")
        for x in x_values:
            source.paste("red", (x, 120, x + 16, 136))
        data = BytesIO()
        source.save(data, "JPEG", quality=96)
        return data.getvalue()

    first, second = raster([]), raster([256])
    detail = screen_detail.paired_detail(first, second)
    assert detail and detail[::-1] == screen_detail.paired_detail(second, first)
    for enlarged, original in zip(detail, (first, second), strict=True):
        view = Image.open(BytesIO(enlarged))
        assert view.format == "PNG" and view.height > 256 and view.width == 512
        assert view.crop((0, 0, 512, 256)).tobytes() == Image.open(BytesIO(original)).tobytes()
        assert view.width * view.height <= screen_detail.VISION_AREA
    for other in (first, strip(), raster([128, 384]), b"bad"):
        assert screen_detail.paired_detail(first, other) is None
