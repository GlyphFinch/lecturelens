"""Compare the same coordinates in two authorized stills without guessing the object."""

from io import BytesIO

import numpy as np
from PIL import Image

from .course_layout import CONTRAST, VISION_AREA, _bands, _raster

# Bridge a JPEG block of noise. Isolated marks smaller than a block
# are poor anchors. A large moving foreground is not a detail view.
_BLOCK = 8


def _change_box(a, b):
    h, w = a.shape[:2]
    changed = (np.maximum(a, b) - np.minimum(a, b)).max(axis=2) >= 2 * CONTRAST
    candidates = []
    for left, right in _bands(np.flatnonzero(changed.any(axis=0)), bridge=_BLOCK):
        strip = changed[:, left : right + 1]
        for top, bottom in _bands(np.flatnonzero(strip.any(axis=1)), bridge=_BLOCK):
            block = strip[top : bottom + 1]
            count = int(block.sum())
            if count < _BLOCK**2:
                continue
            xs = np.flatnonzero(block.any(axis=0))
            x0, x1 = left + int(xs[0]), left + int(xs[-1]) + 1
            if x1 - x0 <= w // 2 and bottom + 1 - top <= h // 2:
                candidates.append((count, x0, top, x1, bottom + 1))
    candidates.sort(reverse=True)
    # Require a dominant patch. With several competing regions a single
    # enlarged view could imply that only one part of the state changed.
    if not candidates or (len(candidates) > 1 and candidates[0][0] < 2 * candidates[1][0]):
        return None
    _, left, top, right, bottom = candidates[0]
    # Include neighboring labels on each side, and enough stable context
    # to locate a small change in the full image.
    dx, dy = max(right - left, w // 8), max(bottom - top, h // 8)
    return max(0, left - dx), max(0, top - dy), min(w, right + dx), min(h, bottom + dy)


def paired_detail(first, second):
    """One image per pin. Append the same lossless inset below each full raster."""
    a, b = _raster(first), _raster(second)
    if a is None or b is None or a.shape != b.shape:
        return None
    h, w = a.shape[:2]
    if w * h >= VISION_AREA or not (box := _change_box(a, b)):
        return None
    left, top, right, bottom = box
    # Stay inside the existing image-token reservation. Do not sacrifice
    # original resolution to fit a detail or imply extra precision.
    space = min(h, VISION_AREA // w - h) - _BLOCK
    scale = min(w // (right - left), space // (bottom - top))
    if scale < 2:
        return None
    size = (right - left) * scale, (bottom - top) * scale

    def render(pixels):
        original = Image.fromarray(pixels)
        detail = original.crop(box).resize(size, Image.Resampling.NEAREST)
        view = Image.new("RGB", (w, h + _BLOCK + size[1]), "gray")
        view.paste(original)
        view.paste(detail, ((w - size[0]) // 2, h + _BLOCK))
        buffer = BytesIO()
        view.save(buffer, format="PNG")
        return buffer.getvalue()

    return render(a), render(b)
