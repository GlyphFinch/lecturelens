"""Local navigation over authorized frames. Only re-read originals are citable."""

import base64
from io import BytesIO
from itertools import batched

import numpy as np
from PIL import Image

from lecturelens_agent.study.errors import StudyError

from .contracts import MAX_FRAMES
from .course_layout import MAX_PIXELS

# Two decoder batches leave room for the two authority reads of the final
# selection. Compare small tiles so a screen edit survives downsampling.
PROBE_LIMIT = 2 * MAX_FRAMES
TILE = 16


def candidates(data, anchors):
    """Look through the next spoken beats. Never jump over an omitted section."""
    times = list(anchors)
    gaps = set(data.get("after_gap", []))
    for ref, start, end, _ in data["speech"]:
        mid = (start + end) // 2
        if mid <= anchors[-1]:
            continue
        if ref in gaps or len(times) >= PROBE_LIMIT:
            break
        if mid not in times:
            times.append(mid)
    return times


def thumbnail(part):
    raw = base64.b64decode(part["image_url"]["url"].split(",", 1)[1], validate=True)
    try:
        with Image.open(BytesIO(raw), formats=["JPEG"]) as src:
            if src.width * src.height > MAX_PIXELS:
                raise StudyError("TUTOR_FRAME_UNAVAILABLE")
            # Normalize all screens to the same 16:9 tile grid for comparison only.
            return np.asarray(src.convert("RGB").resize((16 * TILE, 9 * TILE)), dtype=np.int16)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise StudyError("TUTOR_FRAME_UNAVAILABLE") from exc


def distance(left, right):
    # Discount isolated cursor motion and large camera cuts. Count the
    # typical change within affected tiles relative to the screen background.
    delta = np.abs(left - right).reshape(9, TILE, 16, TILE, 3).mean(axis=(1, 3, 4))
    return float(np.maximum(delta - np.median(delta), 0).mean())


def choose_end(views, start):
    """Prefer change that persists into the next sample over a transient overlay."""
    if start + 1 >= len(views):
        return start

    def score(i):
        here, following = views[i : i + 2]
        change = min(distance(views[0], here), distance(views[0], following))
        return change - distance(here, following)

    # A tie goes to the speaker-selected endpoint. The last probe can
    # corroborate a state but has no later sample to corroborate it.
    return max(range(start, len(views) - 1), key=score)


def scan(data, anchors, read):
    times = candidates(data, anchors)
    views, ids = [], []
    for group in batched(times, MAX_FRAMES):
        frames, images = read(list(group))
        views.extend(thumbnail(part) for part in images[1::2])
        ids.extend(row["evidence_id"] for row in frames)
    end = choose_end(views, len(anchors) - 1)
    return [times[0], times[end]], [ids[0], ids[end]], dict(anchors=anchors, times=times, ids=ids)
