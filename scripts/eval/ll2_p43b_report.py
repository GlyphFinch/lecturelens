"""Reconcile the second P4.3 trial offline, including the original video frames."""

import json
import subprocess
import sys
from pathlib import Path
from statistics import median

from lecturelens_real_eval.tutor import flash_ledger
from lecturelens_real_eval.tutor.flash_provider import MODEL
from ll2_harness_report import load, require, sha
from ll2_p32_report import assignments
from ll2_p33_report import summary
from ll2_p42_report import journal
from ll2_p43_report import BASE, compare, manifests

CANDIDATE = "a9cad8807f8de18e5b6a38b4a866445c98ac8421"
BASE_BUILD = "adf25ae874db57bb80789e9d1c0949fc75b6ad32a04e49a73da2c4539b14192c"
BUILD = "b16e05630d1bdbab381c1532fcfbb10e51e284b562367aa7cd44c619e4bf7949"
FREEZE = "2ca2fc9dbd90810db02127c5f0d392f176cc4ff4d889164a6e5c1f9538119ae4"
HARNESS = "3da112fa375f6f2a5b323abb391f7aad46ff9d53e31c6d2a7822e0e2cab6dfce"


def decode(folder, course, ms):
    # The reference grids share a directory but have disjoint time offsets.
    grid = ms % 9000 == (3000 if course == "lesson1" else 6000)
    parent = folder if grid else folder / course
    jpeg = parent / "images" / f"{ms}.jpg"
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-threads",
            "2",
            *(["-filter_threads", "1"] if grid else []),
            "-loglevel",
            "error",
            "-ss",
            str(ms / 1000),
            "-i",
            folder / (course + ".mp4"),
            "-frames:v",
            "1",
            "-vf",
            "scale=900:-2",
            "-q:v",
            "2",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "-",
        ]
    )
    require(raw == jpeg.read_bytes(), "video frame")


def distances(refs, original, revised):
    for ref in refs:
        yield (
            min(abs(ms - ref) for ms in original),
            min(abs(ms - ref) for ms in revised),
        )


def timing(changes):
    # A reference is one possible instant. Distance is not a correctness score.
    before, after = zip(*changes, strict=True)
    return {
        "reference_count": len(changes),
        "proposed_median_ms": median(before),
        "observed_median_ms": median(after),
        "closer": sum(a > b for a, b in changes),
        "farther": sum(a < b for a, b in changes),
    }


def verify_observations(root, trial):
    folder = root / "holdout"
    tasks = assignments(folder)
    frames = set()
    changes = {"N": [], "B": []}
    moves = {"N": [], "B": []}
    for name, row in trial["turns"].items():
        item, arm = name.rsplit(".", 1)
        course, task = tasks[item]
        result = load(root / "trial" / (name + ".result"))
        observed = result["observed"]
        frames.update((course, ms) for ms in observed)
        if arm not in ("N", "B"):
            continue
        require(len(set(observed)) == len(observed) <= 3, "distinct frames")
        for scan in result["scans"]:
            frames.update((course, ms) for ms in scan["times"])
            anchors = scan["anchors"]
            row["scan_shift_ms"] = observed[1] - anchors[-1]
            if row["scan_shift_ms"]:
                moves[arm].extend(
                    distances(task["reference"], anchors, [*anchors[:-1], observed[1]])
                )
            if len(anchors) == 3:
                require(len(observed) == 3 and len(result["tools"]) == 2, "refinement")
                proposal = [*observed[:2], scan["anchors"][1]]
                row["replaced_middle"] = observed != proposal
                if row["replaced_middle"]:
                    changes[arm].extend(
                        distances(task["reference"], proposal, observed)
                    )
    for arm in ("N", "B"):
        rows = [r for k, r in trial["turns"].items() if k.endswith("." + arm)]
        trial["scores"][arm].update(
            observed=sum(r["frames"] for r in rows),
            cited=sum(r["cited_frames"] for r in rows),
            scans=sum("scan_shift_ms" in r for r in rows),
            shifted_endpoints=sum(bool(r.get("scan_shift_ms")) for r in rows),
            endpoint_timing=timing(moves[arm]),
            local_refinements=sum("replaced_middle" in r for r in rows),
            local_replacements=sum(r.get("replaced_middle", False) for r in rows),
            replacement_timing=timing(changes[arm]),
        )
    for course, ms in sorted(frames):
        decode(folder, course, ms)
    return len(frames)


def browser(web, calls):
    require(CANDIDATE in (web / "plan").read_text(), "browser revision")
    turns = [
        json.loads(line)
        for line in (web / "observations.jsonl").read_text().splitlines()
    ]
    interaction = load(web / "interaction.json")
    restored, seek = load(web / "restored.json"), load(web / "replay.json")
    require(
        [t["ordinal"] for t in turns] == [1, 2]
        and all(
            t["status"] == "completed" and t["outcome"] == "answered" and not t["error"]
            for t in turns
        )
        and sum(t["calls"] for t in turns) == len(calls)
        and not set(turns[0]["observed"]).intersection(turns[1]["observed"]),
        "browser delivery",
    )
    require(
        interaction == [load(web / f"{name}.json") for name in ("auto", "follow")]
        and all(x["overflow"] == 0 and x["elapsed"] > 0 for x in interaction)
        and restored == {"count": 2, "match": [True, True], "overflow": 0}
        and seek["preview"] == 0
        and seek["t"] * 1000 in turns[1]["observed"],
        "browser interaction",
    )
    return summary(list(calls.values())) | {
        "turns": turns,
        "interaction": interaction,
        "restored": restored,
        "seek": seek,
    }


def main(root):
    require(flash_ledger.build_digest() == BUILD, "tutor build")
    # The private B adapter imports the frozen package alongside the new
    # Tutor. Both use the same authority transport, store and contracts.
    shared = Path(flash_ledger.__file__).resolve().parents[2] / "lecturelens_agent"
    files = sorted((root / "base").glob("*.py")) + [
        shared / "study/authority.py",
        shared / "study/store.py",
        shared / "contracts.py",
    ]
    require(
        sha(b"".join(bytes.fromhex(sha(p.read_bytes())) for p in files)) == BASE_BUILD,
        "baseline build",
    )
    harness = root / "harness.sha256"
    require(sha(harness.read_bytes()) == HARNESS, "adapter manifest")
    for line in harness.read_text().splitlines():
        expected, path = line.split()
        require(sha((root / Path(path).name).read_bytes()) == expected, "adapter")
    hashes = manifests(root / "holdout", freeze=FREEZE)
    seen = set()
    trial = journal(root / "trial", seen)
    web = journal(root / "web", seen)
    require(
        max(r["end"] for r in web.values()) < min(r["started"] for r in trial.values()),
        "batches",
    )
    results = compare(root, trial, candidate=CANDIDATE, build=BUILD, freeze=FREEZE)
    return dict(
        baseline=BASE,
        baseline_build=BASE_BUILD,
        candidate=CANDIDATE,
        build=BUILD,
        model=MODEL,
        manifests=hashes,
        harness=HARNESS,
        unique_attempts=len(seen),
        known=summary([*trial.values(), *web.values()]),
        batches={
            "trial": summary(list(trial.values())),
            "web": browser(root / "web", web),
        },
        unique_decoded_frames=verify_observations(root, results),
        **results,
    )


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), sort_keys=True, indent=2))
