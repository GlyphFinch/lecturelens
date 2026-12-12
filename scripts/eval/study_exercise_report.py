"""Reconcile a frozen exercise review against original Runs. Offline, aggregates only."""

import argparse
import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median


def check(condition):
    if not condition:
        raise ValueError("Incomplete or inconsistent private exercise records")


def read(path):
    return json.loads(path.read_bytes())


def blind_item(run, segments):
    """Rebuild exactly what the reviewer saw, without provider or database identity."""
    artifact = run["artifact"]
    answers = run["answers"]
    if not artifact:
        check(run["status"] != "succeeded" and answers is None)
    else:
        check(run["status"] == "succeeded" and artifact["kind"] == run["kind"])
        check(
            len(answers) == len(artifact["questions"]) == int(run["kind"] == "practice")
        )
        for field in ("artifact_id", "mode", "revision"):
            artifact.pop(field)
        lookup = {}
        for row in artifact.pop("citations"):
            # The independent courses use consecutive eight-second subtitle cues.
            index, offset = divmod(row["start_ms"], 8000)
            check(offset == 0 and 0 <= index < len(segments))
            check(row["text"].lower().split() == segments[index].lower().split())
            lookup[row["evidence_id"]] = index + 1
        if "source_labels" in artifact:
            labels = artifact["source_labels"]
            check(
                set(labels) == lookup.keys()
                and len(set(labels.values())) == len(labels)
            )
            artifact["source_labels"] = {
                label: lookup[key] for key, label in labels.items()
            }
        for item in [artifact, *artifact["questions"], *answers]:
            for field in ("evidence_ids", "solution_evidence_ids"):
                if field in item:
                    item[field] = [lookup[key] for key in item[field]]
    return {"status": run["status"], "artifact": artifact, "answers": answers}


def verify_inputs(data, *, feedback=False):
    expected = {"rules.md", "rubric.json", "courses.json"}
    if feedback:
        expected.update({"grades.json", "blind.json"})
    manifest = {}
    for line in (data / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        check(name in expected and name not in manifest)
        check(sha256((data / name).read_bytes()).hexdigest() == digest)
        manifest[name] = digest
    check(manifest.keys() == expected)
    return manifest


def reconcile(data, journal):
    manifest = verify_inputs(data)
    courses = read(data / "courses.json")
    grades, blind = read(data / "grades.json"), read(data / "blind.json")
    check(
        len(courses) == len(grades)
        and grades.keys() == blind.keys() == read(data / "rubric.json").keys()
    )
    check({c["id"] for c in courses} == grades.keys())
    counts = {key: Counter() for key in ("supported", "unsupported")}
    durations, calls = [], 0
    for course in courses:
        name = course["id"]
        check(re.fullmatch(r"c[0-9]+", name) and len(course["goals"]) == 3)
        for i, (goal, presented, grade) in enumerate(
            zip(course["goals"], blind[name], grades[name], strict=True)
        ):
            run = read(journal / f"{name}-{i}.json")
            # Some blind exports include the empty alias map on an abstention.
            if (
                run["kind"] == "insufficient_evidence"
                and presented["artifact"].get("source_labels") == {}
            ):
                run["artifact"].setdefault("source_labels", {})
            check(
                run["goal"] == goal and blind_item(run, course["segments"]) == presented
            )
            status = grade["status"]
            check(status in {"PASS", "FAIL", "UNDELIVERED"})
            check((status == "UNDELIVERED") == (not presented["artifact"]))
            if status == "PASS":
                check(
                    run["kind"] == ("insufficient_evidence" if i == 2 else "practice")
                )
            bucket = counts["unsupported" if i == 2 else "supported"]
            bucket["assigned"] += 1
            bucket[status] += 1
            bucket["exercises"] += int(run["kind"] == "practice")
            durations.append(run["elapsed"])
            calls += run["calls"]
    sends = {p.stem for p in journal.glob("*.send")}
    check(sends == {p.stem for p in journal.glob("*.usage")})
    check(len(sends) == calls <= read(journal / "plan.json")["count"])
    identity = read(journal / "candidate")["identity"]
    check(re.fullmatch(r"study-content-[a-f0-9]{16}", identity))
    return dict(
        candidate=identity,
        inputs=manifest,
        sends=calls,
        median_seconds=round(median(durations), 4),
        **counts,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args()
    try:
        print(
            json.dumps(reconcile(args.review, args.journal), indent=2, sort_keys=True)
        )
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        parser.error("Inconsistent records. Inspect private inputs locally.")
