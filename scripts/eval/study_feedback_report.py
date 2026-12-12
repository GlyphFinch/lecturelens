"""Verify a frozen feedback review offline. Never print course material or answers."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from statistics import median

from study_exercise_report import check, read, verify_inputs


def presentation(course, run, answer):
    feedback = run["feedback"]
    if not feedback:
        check(run["status"] != "succeeded")
        return {"status": "UNDELIVERED"}
    check(
        run["status"] == "succeeded"
        and run["answer"] == answer == feedback["answer_text"]
    )
    content = feedback["content"]
    lookup = {}
    # Each frozen subtitle cue in this experiment spans exactly eight seconds.
    for row in run["evidence"]:
        index, offset = divmod(row["start_ms"], 8000)
        check(offset == 0 and 0 <= index < len(course["segments"]))
        check(row["text"].lower().split() == course["segments"][index].lower().split())
        lookup[row["evidence_id"]] = index + 1
    check(sorted(lookup.values()) == sorted(course["evidence"]))
    citations = {row["evidence_id"]: row["text"] for row in content["citations"]}
    check(len(citations) == len(content["citations"]))
    check(all(row in run["evidence"] for row in content["citations"]))
    for item in content["observations"]:
        check(item["learner_quote"].strip() and item["learner_quote"] in answer)
        check(
            item["evidence_quote"]
            == "\n\n".join(citations[k] for k in item["evidence_ids"])
        )
        for key in ("anchor_evidence_ids", "evidence_ids"):
            item[key] = [lookup[k] for k in item[key]]
        item["evidence_id"] = lookup[item["evidence_id"]]
    return {
        "status": "DELIVERED",
        "content": {
            "kind": content["kind"],
            "reason": content.get("reason"),
            "observations": content["observations"],
            "citations": {str(lookup[k]): text for k, text in citations.items()},
        },
    }


def reconcile(data, journals):
    manifest = verify_inputs(data, feedback=True)
    courses, grades, blind, rubric = (
        read(data / name)
        for name in ("courses.json", "grades.json", "blind.json", "rubric.json")
    )
    check(len(courses) == len(grades))
    check({c["id"] for c in courses} == grades.keys() == blind.keys() == rubric.keys())
    candidates = {read(j / "identity")["identity"] for j in journals}
    check(len(candidates) == 1)
    identity = candidates.pop()
    check(re.fullmatch(r"study-content-[a-f0-9]{16}", identity))
    durations, seen, files, counts = [], set(), {}, {}
    for journal in journals:
        sends = {p.stem for p in journal.glob("*.send")}
        receipts = {p.stem for p in journal.glob("*.usage")}
        check(receipts <= sends and not seen.intersection(sends))
        check(len(sends) <= read(journal / "plan.json")["count"])
        seen.update(sends)
        interrupted = calls = 0
        for path in journal.glob("c*-*.json"):
            check(path.stem not in files)
            entry = read(path)
            check(entry["calls"] == 1)
            calls += entry["calls"]
            if entry.get("interrupted"):
                check(entry["feedback"] is None and entry["elapsed"] is None)
                interrupted += 1
            files[path.stem] = entry
        check(calls == len(sends) and len(sends - receipts) == interrupted)
    for course in courses:
        name = course["id"]
        check(re.fullmatch(r"c[0-9]+", name))
        count = Counter()
        for i, (answer, shown, grade) in enumerate(
            zip(course["answers"], blind[name], grades[name], strict=True)
        ):
            run = files.pop(f"{name}-{i}")
            check(presentation(course, run, answer) == shown)
            status = grade["status"]
            check(status in {"PASS", "FAIL", "UNDELIVERED"} and grade["reason"].strip())
            check((status == "UNDELIVERED") == (run["feedback"] is None))
            if run["feedback"]:
                durations.append(run["elapsed"])
            if status == "PASS":
                check(
                    shown["content"]["kind"] == "guidance"
                    and shown["content"]["observations"]
                )
            count["assigned"] += 1
            count[status] += 1
        counts[name] = count
    check(not files)
    return {
        "candidate": identity,
        "inputs": manifest,
        "sends": len(seen),
        "courses": counts,
        "delivered": len(durations),
        "delivered_median_seconds": median(durations) if durations else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("journals", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        print(
            json.dumps(reconcile(args.review, args.journals), indent=2, sort_keys=True)
        )
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        parser.error("Inconsistent records. Inspect private inputs locally.")
