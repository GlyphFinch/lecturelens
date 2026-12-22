"""Measure line spacing in the actual authorized screen. No OCR or inferred characters."""

from colorsys import rgb_to_hsv
from io import BytesIO
from statistics import median

import numpy as np
from PIL import Image

from lecturelens_agent.study.errors import StudyError

from .contracts import FrameRegion
from .course_context import FRAME_WINDOW_BYTES, encode

# Leave most of a localized context for the source and the learner. Dense
# texture without a compact projection is a poor hint, so omit it entirely.
LAYOUT_BYTES = FRAME_WINDOW_BYTES // 8
# Bound the decoded and temporary array working set (~16 bytes per pixel)
# to 64 MiB even for an unexpectedly large JPEG from the sampler.
MAX_PIXELS = 64 * 1024 * 1024 // 16
# Stay within Flash's native processing area (~1300²). Use one image
# per source time even for small screencasts, never extra tiles or frames.
VISION_AREA = 1300**2


def region_pixels(jpeg, region: FrameRegion):
    """Discard the exterior before any measurement, enlargement or provider encoding."""
    try:
        with Image.open(BytesIO(jpeg), formats=["JPEG"]) as source:
            w, h = source.size
            if source.size != (region.width, region.height) or w * h > MAX_PIXELS or source.mode != "RGB":
                raise StudyError("TUTOR_CITATION_MISMATCH")
            box = region.left, region.top, region.right, region.bottom
            selected = source.crop(box)
            # Recreate the raster to discard EXIF, thumbnails and encoder state.
            rgb = Image.frombytes("RGB", selected.size, selected.tobytes())
            if 4 * rgb.width * rgb.height <= VISION_AREA:
                rgb = rgb.resize((rgb.width * 2, rgb.height * 2), Image.Resampling.NEAREST)
            dest = BytesIO()
            rgb.save(dest, format="PNG")
            return dest.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        # A broken crop must never fall back to an uncropped image.
        raise StudyError("TUTOR_FRAME_UNAVAILABLE") from exc


def double_pixels(jpeg):
    """A reversible 2× view for low-resolution text. Never synthesize missing detail."""
    try:
        with Image.open(BytesIO(jpeg), formats=["JPEG"]) as source:
            w, h = source.size
            if source.mode != "RGB" or 4 * w * h > VISION_AREA or max(w, h) ** 2 > MAX_PIXELS:
                return None
            # Copy only the pixel raster. No private file or encoder
            # metadata, no interpolation and no lossy second JPEG pass.
            rgb = Image.frombytes("RGB", source.size, source.tobytes())
            dest = BytesIO()
            rgb.resize((w * 2, h * 2), Image.Resampling.NEAREST).save(dest, format="PNG")
            return dest.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


# At 8-bit brightness ignore low-contrast JPEG ringing. Require at least
# two ink strokes (two edges each), repeated on more than one scanline.
CONTRAST = 256 // 8
MIN_EDGES = 4


def _bands(indices, bridge=0):
    if len(indices):
        for part in np.split(indices, np.flatnonzero(np.diff(indices) > bridge + 1) + 1):
            yield int(part[0]), int(part[-1])


def _repeated_marks(panel, start, stop):
    # A row of separated, equally spaced ink groups is particularly
    # useful for repeated output or placeholders. Groups are not glyphs.
    scan = panel[max(0, start - 1) : stop + 2]
    bands = list(_bands(np.flatnonzero(np.ptp(scan, axis=0) >= CONTRAST)))
    if len(bands) < 3:
        return None
    widths = [right - left + 1 for left, right in bands]
    pitches = np.diff([left for left, _ in bands])
    # Permit a single-pixel shift caused by font rasterization.
    if min(widths) > 1 and max(widths) - min(widths) <= 1 and np.ptp(pitches) <= 1:
        return len(bands)
    return None


def _grids(panel):
    edges = np.abs(np.diff(panel, axis=1)) >= CONTRAST
    counts = np.count_nonzero(edges, axis=1)
    lines = np.flatnonzero(counts >= MIN_EDGES)
    # Bridge a one-pixel dropout inside a line, as in a dotted letter.
    spans = [(a, b) for a, b in _bands(lines, bridge=1) if b > a]
    centers = [(a + b) // 2 for a, b in spans]
    i = 0
    while i + 2 < len(centers):
        step = (centers[i + 2] - centers[i]) / 2
        # Two equal intervals establish a baseline. Beyond a quarter
        # pitch the distinction between one and two rows is too weak.
        if abs(centers[i + 1] - centers[i] - step) > step / 4:
            i += 1
            continue
        gaps, regular = [], []
        j = i + 1
        while j < len(centers):
            dy = centers[j] - centers[j - 1]
            if abs(dy - step) <= step / 4:
                regular.append(dy)
            elif abs(dy - 2 * step) <= step / 4:
                gaps.append(centers[j - 1 : j + 1])
            else:
                break
            j += 1
        # A tall silhouette or a couple of isolated contours can also
        # intersect regular baselines. Require normal line height and a
        # typical row with more than the minimum outline of two strokes.
        pitch = median(regular)
        heights = [b - a + 1 for a, b in spans[i:j]]
        peaks = [int(counts[a : b + 1].max()) for a, b in spans[i:j]]
        if max(heights) > pitch * 1.25 or median(peaks) < 2 * MIN_EDGES:
            i = j
            continue
        marks = {str(centers[k]): count for k in range(i, j) if (count := _repeated_marks(panel, *spans[k]))}
        grid = {"row_centers_y": centers[i:j], "pitch_px": pitch}
        if gaps:
            grid["double_spaced_pairs"] = gaps
        if marks:
            grid["separate_marks_by_y"] = marks
        yield grid
        i = j


def _raster(jpeg):
    try:
        with Image.open(BytesIO(jpeg), formats=["JPEG"]) as image:
            w, h = image.size
            if image.mode != "RGB" or max(w, h) ** 2 > MAX_PIXELS:
                return None
            return np.asarray(image)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _luminance(jpeg):
    rgb = _raster(jpeg)
    if rgb is None:
        return None
    # On a common split-screen recording, motion on one side must not
    # conceal a stationary editor on the other. No altered image is sent.
    return (rgb[:, :, 0].astype(np.int16) + 2 * rgb[:, :, 1].astype(np.int16) + rgb[:, :, 2]) // 4


def measure(jpeg):
    """Advisory geometry for previously prepared turns."""
    y = _luminance(jpeg)
    if y is None:
        return None
    h, w = y.shape
    grids = {}
    for side, panel in (("left", y[:, : w // 2]), ("right", y[:, w // 2 :])):
        if blocks := list(_grids(panel)):
            grids[side] = blocks
    if not grids or len(encode(grids)) > LAYOUT_BYTES:
        return None
    return {"size_px": [w, h], "edge_rows": grids}


def _trace(panel, grid):
    pitch = grid["pitch_px"]
    centers = grid["row_centers_y"]
    # Exclude neighboring ink even if round-off shifts a baseline by a pixel.
    half = max(1, int(pitch / 2) - 1)
    lefts, widths = [], []
    for y in centers:
        line = panel[max(0, y - half) : y + half + 1]
        edges = np.flatnonzero(np.any(np.abs(np.diff(line, axis=1)) >= CONTRAST, axis=0))
        if len(edges) < MIN_EDGES:
            return
        left, right = int(edges[0]), int(edges[-1])
        # Edge groups cut by the panel boundary often belong to a diagram
        # spanning both halves. Require a clear margin and a stable left edge.
        # A stroke starting at the first pixel has no leading horizontal
        # edge. Also inspect the two outer columns in the vertical direction.
        if (
            min(left, panel.shape[1] - 1 - right) < pitch / 4
            or np.ptp(line[:, [0, -1]], axis=0).max() >= CONTRAST
        ):
            return
        lefts.append(left)
        widths.append(right - left)
    if max(lefts) - min(lefts) > pitch / 2:
        return
    marks = grid.get("separate_marks_by_y", {})
    gaps = {b for _, b in grid.get("double_spaced_pairs", [])}
    tokens = []
    for y, width in zip(centers, widths, strict=True):
        if y in gaps:
            tokens.append("BLANK")
        group = marks.get(str(y))
        tokens.append(f"{width} ({group} marks on ONE row)" if group else str(width))
    location = f"{round(100 * centers[0] / len(panel))}–{round(100 * centers[-1] / len(panel))}% down"
    trace = f"{location}: {len(centers)} ink rows. Top to bottom, one slot per line: " + " | ".join(tokens)
    if centers[-1] in gaps:
        trace += ". A full blank line separates the last two ink rows"
    elif not gaps:
        trace += ". Consecutive, no blank line between these rows"
    return trace


# Require persistent edges across two JPEG blocks. Allow for the lateral
# uncertainty of one chroma sample around a rasterized boundary.
_BLOCK = 8
_JITTER = 2


def _color_strip(jpeg):
    """Locate one dominant horizontal strip of equally spaced, mostly flat color patches."""
    rgb = _raster(jpeg)
    if rgb is None:
        return None
    # At least four cells, each spanning two JPEG blocks. Compare over a
    # chroma sample so a softened boundary can still register as an edge.
    minimum = 2 * _BLOCK
    channel = rgb.min(axis=2).astype(np.int16)
    edges = np.abs(channel[_JITTER:] - channel[:-_JITTER]) >= CONTRAST
    candidates = []
    for y in np.flatnonzero(edges.sum(axis=1) >= 4 * minimum):
        xs = np.flatnonzero(edges[y])
        # Ignore short runs before iterating: busy photographs may have
        # hundreds of isolated edges on every scanline.
        breaks = np.flatnonzero(np.diff(xs) > _JITTER + 1)
        starts, ends = xs[np.r_[0, breaks + 1]], xs[np.r_[breaks, -1]]
        valid = (ends - starts >= 4 * minimum) & (starts >= _JITTER) & (ends < rgb.shape[1] - _JITTER)
        for a, b in zip(starts[valid], ends[valid], strict=True):
            candidates.append((b - a, a, b, y + 1))
    if not candidates:
        return None
    width, left, right, _ = max(candidates)
    hits = []
    for size, a, b, y in candidates:
        if max(abs(left - a), abs(right - b)) <= _JITTER:
            hits.append(y)
        elif size >= width - _JITTER:
            return None
    borders = list(_bands(np.asarray(hits), bridge=_JITTER))
    if len(borders) != 2:
        return None
    top, bottom = borders[0][1], borders[1][0]
    if bottom - top < minimum or width < 4 * (bottom - top):
        return None
    strip = rgb[top:bottom, left : right + 1].astype(np.int16)
    # Require persistent vertical separators, allowing a quarter of the
    # height for anti-aliasing or occlusion. Reject missing/extra cells.
    edges = np.abs(np.diff(strip, axis=1)).max(axis=2) >= CONTRAST // 2
    runs = _bands(np.flatnonzero(edges.mean(axis=0) >= 0.75), bridge=_JITTER)
    lines = [(a + b) // 2 + 1 for a, b in runs]
    cuts = [0, *(x for x in lines if _JITTER < x < width - _JITTER), width + 1]
    pitch = np.diff(cuts)
    if len(pitch) < 4 or min(pitch) < minimum or np.ptp(pitch) > 2 * _JITTER:
        return None
    colors = []
    for a, b in zip(cuts[:-1], cuts[1:], strict=True):
        pixels = strip[:, a + _JITTER : b - _JITTER]
        color = np.median(pixels, axis=(0, 1)).astype(np.int16)
        if np.ptp(color) < CONTRAST or (np.abs(pixels - color).max(axis=2) < CONTRAST).mean() <= 0.5:
            return None
        colors.append(color)
    return rgb.shape[:2], np.array(cuts) + left, np.array([top, bottom]), np.array(colors)


_WHEEL = "red orange yellow lime green green cyan blue blue violet magenta rose".split()


def _hue(rgb):
    hue, _, _ = rgb_to_hsv(*(int(v) / 255 for v in rgb))
    return round(hue * len(_WHEEL)) % len(_WHEEL)


def _color_reading(rgb):
    # Name only approximate hue families. RGB keeps brightness and low
    # saturation explicit without guessing a slide's palette or legend.
    _, saturation, value = rgb_to_hsv(*(int(v) / 255 for v in rgb))
    family = _WHEEL[_hue(rgb)]
    shade = "dark " if value < 0.5 else "pale " if saturation < 0.4 else ""
    return f"{shade}{family} #{bytes(map(int, rgb)).hex()}"


def _paired_fills(first, second):
    # Split if either frame changes hue. Two adjacent changed positions
    # need not have the same starting color or the same final color.
    start = 0
    for stop in range(1, len(first) + 1):
        if stop < len(first) and all(
            np.max(np.abs(row[start] - row[stop])) <= CONTRAST // 2 for row in (first, second)
        ):
            continue
        label = str(start) if stop == start + 1 else f"{start}–{stop - 1}"
        left = _color_reading(first[start])
        right = _color_reading(second[start])
        if np.max(np.abs(first[start] - second[start])) <= CONTRAST // 2:
            yield f"{label}: same fill in both ({left})"
        else:
            yield f"{label}: Image 1 {left}, Image 2 {right}"
        start = stop


def single_fills(jpeg, hues=None):
    """Measure fill independently of numbers and of any suggested highlight."""
    strip = _color_strip(jpeg)
    if strip is None:
        return None
    (height, width), x, y, colors = strip
    # A near match to the first cell alone can hide distinct extremes.
    variation = np.ptp(colors, axis=0).max()
    if variation <= CONTRAST // 2:
        reading = f"all {len(colors)} backgrounds similar ({_color_reading(colors[0])}). No distinct fill."
    elif variation >= 2 * CONTRAST:
        reading = "Left to right: " + ", ".join(_color_reading(c) for c in colors)
    else:
        return None
    text = (
        f"Color strip {x[0] / width:.0%}–{x[-1] / width:.0%} across, {y[0] / height:.0%} down: {reading} "
        "Check other marks separately. Never infer a selected item from tiny JPEG differences."
    )
    if len(text.encode()) > LAYOUT_BYTES:
        return None
    if hues is not None:
        hues.append([_hue(c) for c in colors])
    return text


def compare_fills(first, second, *, palette=False, hues=None):
    """Only compare aligned measured fills. A different numeral or gesture may leave the fill unchanged."""
    a, b = _color_strip(first), _color_strip(second)
    if a is None or b is None or a[0] != b[0] or a[1].shape != b[1].shape:
        return None
    if any(np.max(np.abs(a[i] - b[i])) > _JITTER for i in (1, 2)):
        return None
    delta = np.max(np.abs(a[3] - b[3]), axis=1)
    # Withhold the whole comparison if even one difference falls in the
    # uncertainty band between JPEG noise and a clear change in fill.
    if np.any((delta > CONTRAST // 2) & (delta < 2 * CONTRAST)):
        return None
    h, w = a[0]
    runs = []
    for start, end in _bands(np.flatnonzero(delta >= 2 * CONTRAST)):
        runs.append(str(start) if start == end else f"{start}–{end}")
    readings = ""
    if palette:
        readings = "; ".join(_paired_fills(a[3], b[3])) + ". "
    text = (
        f"Color strip {a[1][0] / w:.0%}–{a[1][-1] / w:.0%} across, {a[2][0] / h:.0%} down. "
        f"Left-to-right offsets 0–{len(delta) - 1} (check actual labels). Image 1 vs Image 2: "
        f"clear background fill change at offsets {', '.join(runs) or 'none'}; all other fills similar. "
        f"{readings}"
        "Verify on screen. Compare each range once; do not infer value, status or operation from color."
    )
    if len(text.encode()) > LAYOUT_BYTES:
        return None
    if palette and hues is not None:
        # Recovery needs just the hue bins of the authorized strip, never
        # image bytes. Keep them in selection order, not chronological order.
        hues.extend([[_hue(rgb) for rgb in row[3]] for row in (a, b)])
    return text


def contradicts_fill(hues, name):
    # Allow either adjacent bin for compression and naming uncertainty.
    # Green and blue each span two bins. Brightness is not a hue change.
    return any(name not in (_WHEEL[h - 1], _WHEEL[h], _WHEEL[(h + 1) % len(_WHEEL)]) for h in hues)


def _repeated_lines(row):
    runs = _bands(np.flatnonzero(row), bridge=_JITTER)
    xs = np.array([(a + b) // 2 for a, b in runs])
    # Endpoints and at least three inner dividers. A pair of isolated
    # glyph strokes is not enough evidence to suggest a regular grid.
    if len(xs) < 5:
        return
    widths = np.diff(xs)
    same = (np.abs(np.diff(widths)) <= _JITTER) & (widths[:-1] >= _BLOCK)
    for a, b in _bands(np.flatnonzero(same)):
        if b - a >= 2 and np.ptp(widths[a : b + 2]) <= 2 * _JITTER:
            yield xs[a : b + 3]


def divided_band(image):
    """Locate dividers that end inside a continuing outline."""
    edges = np.abs(np.diff(image, axis=1)) >= CONTRAST
    h, w = edges.shape
    span = 2 * _BLOCK
    lines = None
    for top in range(0, h - span + 1, _BLOCK):
        window = edges[top : top + span].all(axis=0)
        for candidate in _repeated_lines(window):
            if lines is None:
                lines = candidate
            elif len(lines) != len(candidate) or np.any(np.abs(lines - candidate) > _JITTER):
                # Multiple plausible grids cannot be disambiguated by position alone.
                return None
    if lines is None or lines[0] < _JITTER or lines[-1] + _JITTER >= w:
        return None
    columns = lines[:, None] + np.arange(-_JITTER, _JITTER + 1)
    present = edges[:, columns].any(axis=2)
    outer = present[:, 0] & present[:, -1]
    interior = present[:, 1:-1].sum(axis=1)
    count = len(lines) - 2
    groups = list(_bands(np.flatnonzero(outer & (interior == count)), bridge=1))
    if len(groups) != 1:
        return None
    a, b = groups[0]
    # Both ends must continue past the repeated dividers. A single mark
    # (e.g. a digit) in the adjacent band cannot establish the same pattern.
    for side, start in (("below", b + 1 + _JITTER), ("above", a - span - _JITTER)):
        if start < 0 or start + span > h:
            continue
        band = slice(start, start + span)
        if outer[band].all() and interior[band].max() <= 1:
            return (
                f"Across {lines[0] / (w + 1):.0%}–{lines[-1] / (w + 1):.0%} from the left, {count} regular "
                f"interior vertical edges at {a / h:.0%}–{b / h:.0%} from the top. "
                f"Outer edges continue {side}, where the same internal pattern was not detected. "
                "Check each row separately. Never extend a count into an unruled area."
            )
    return None


def row_layout(jpeg, *, diagrams=False):
    """Map ink to relative line positions. No recognition or invented text."""
    image = _luminance(jpeg)
    if image is None:
        return None
    mid = image.shape[1] // 2
    traces = []
    if diagrams and (boundaries := divided_band(image)):
        traces.append(boundaries)
    for side, panel in (("left", image[:, :mid]), ("right", image[:, mid:])):
        for grid in _grids(panel):
            if trace := _trace(panel, grid):
                traces.append(f"{side} {trace}")
    if traces and len(encode(traces).encode()) <= LAYOUT_BYTES:
        return "\n".join(traces)
