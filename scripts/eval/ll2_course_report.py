"""Offline reconciliation of private LL2-C/D trials. Stdout contains aggregates only."""

import argparse
import json
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median

KINDS = ("direct", "cross", "here", "follow", "absent")
RATES = {
    "prompt_cache_hit_tokens": 6,
    "prompt_cache_miss_tokens": 300,
    "completion_tokens": 1200,
}


def check(ok):
    if not ok:
        raise ValueError(
            "Inconsistent or incomplete evidence. Inspect the private journal."
        )


def read(path):
    return json.loads(path.read_bytes())


def price(usage):
    check(
        usage["prompt_tokens"]
        == usage["prompt_cache_hit_tokens"] + usage["prompt_cache_miss_tokens"]
    )
    check(usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"])
    return sum(usage[key] * rate for key, rate in RATES.items())


def aggregate(usages):
    return {
        "sends": len(usages),
        "estimate_nano_usd": sum(map(price, usages)),
        **{key: sum(row[key] for row in usages) for key in [*RATES, "total_tokens"]},
    }


def review(data, journal, arms):
    courses = read(data / "courses.json")
    rubric = read(data / "rubric.json")
    blinded = read(data / "blind.json")
    grades = read(data / "grades.json")
    labels = read(journal / "labels.json")
    check(labels.keys() == blinded.keys() == grades.keys())
    fingerprints = {}
    for line in (data / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        check(name in {"courses.json", "rubric.json", "rules.md"})
        check(sha256((data / name).read_bytes()).hexdigest() == digest)
        fingerprints[name] = digest
    check(len(fingerprints) == 3)
    totals = defaultdict(list)
    tokens = defaultdict(list)
    expected = {
        f"{arm}-{i}-{j}"
        for arm in arms
        for i in range(len(courses))
        for j in range(len(KINDS))
    }
    check(not (journal / "STOP").exists())
    sends = list(journal.glob("*.send"))
    check(len(sends) == len(expected))
    for send in sends:
        wire = read(send.with_suffix(".result"))
        check(wire["complete"] and wire["status"] == 200)
        expected.remove(read(send)["index"])
    check(not expected)
    for i, course in enumerate(courses):
        mapping = {arm: name for name, arm in labels.items() if name.startswith(str(i))}
        check(set(mapping) == set(arms))
        check([q["type"] for q in course["questions"]] == list(KINDS))
        for arm in arms:
            name = mapping[arm]
            check(len(grades[name]) == len(blinded[name]) == len(KINDS))
            for j, kind in enumerate(KINDS):
                path = journal / f"{arm}-{i}-{j}"
                result = read(path.with_suffix(".item"))
                usage = read(path.with_suffix(".usage"))
                check(not usage["issue"])
                tokens[arm].append(usage["usage"])
                check(
                    blinded[name][j]
                    == {key: result[key] for key in ("outcome", "answer", "cited")}
                )
                grade = grades[name][j]
                check(
                    grade["category"]
                    in {
                        "pass",
                        "product",
                        "factual",
                        "grounding",
                        "coverage",
                        "refusal",
                        "other",
                    }
                )
                check(grade["pass"] == (grade["category"] == "pass"))
                required = rubric[course["id"]][j]["required"]
                check(bool(required) == (kind != "absent"))
                context = all(
                    set(options).intersection(result["context"]) for options in required
                )
                cited = all(
                    set(options).intersection(result["cited"]) for options in required
                )
                refused = result["outcome"] == "insufficient_evidence"
                failed = bool(result["error"])
                if grade["pass"]:
                    check(
                        not failed
                        and refused == (kind == "absent")
                        and cited
                        and context
                    )
                totals[arm].append(
                    {
                        "kind": kind,
                        "grade": grade["category"],
                        "delivered": not failed,
                        "refused": refused,
                        "context": context,
                        "cited": cited,
                        "seconds": result["elapsed"],
                    }
                )
    report = {}
    for arm, rows in totals.items():
        supported = [row for row in rows if row["kind"] != "absent"]
        report[arm] = {
            "grades": dict(Counter(row["grade"] for row in rows)),
            "pass_by_task": {
                k: sum(row["grade"] == "pass" for row in rows if row["kind"] == k)
                for k in KINDS
            },
            "delivered": sum(row["delivered"] for row in rows),
            "refusals": sum(row["refused"] for row in rows),
            "answerable": len(supported),
            "required_in_context": sum(row["context"] for row in supported),
            "required_in_citations": sum(row["cited"] for row in supported),
            "all_turns_median_seconds": round(
                median(row["seconds"] for row in rows), 4
            ),
            "usage": aggregate(tokens[arm]),
        }
    return {"sha256": fingerprints, "arms": report}, [
        item for group in tokens.values() for item in group
    ]


def reconcile(root):
    report = {"price_id": "deepseek-flash-peak-usd-2026-11-09"}
    report["paired"], paired = review(root / "holdout", root / "pair", "AB")
    report["fresh"], fresh = review(root / "holdout-d", root / "d", "D")
    browser = []
    for _, observed, charge, usage, error, published in read(root / "browser.json"):
        check(observed and published and not error and charge == price(usage))
        browser.append(usage)
    check(len(paired) == 20 and len(fresh) == 5 and len(browser) == 2)
    report["browser"] = aggregate(browser)
    study = []
    for name, count in (("study", 5), ("study2", 9)):
        path = root / name
        calls = [read(send.with_suffix(".usage")) for send in path.glob("*.send")]
        view = read(path / "view")
        run = view["run"]
        check(len(calls) == run["model_calls"] == count)
        check(run["status"] == "failed" and not view.get("artifact"))
        check(run["error_code"] in {"MODEL_TOOL_CONTRACT", "QUALITY_REPAIR_EXHAUSTED"})
        events = read(path / "events")
        report[name] = {
            "error": run["error_code"],
            "tool_calls": run["tool_calls"],
            "protocol_corrections": sum(
                event["event_type"] == "protocol_retry_scheduled" for event in events
            ),
            "usage": aggregate(calls),
        }
        study.extend(calls)
    report["total"] = aggregate(paired + fresh + browser + study)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(
        json.dumps(reconcile(parser.parse_args().directory), indent=2, sort_keys=True)
    )
