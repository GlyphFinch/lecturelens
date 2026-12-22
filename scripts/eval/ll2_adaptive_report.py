"""Offline reconciliation of the LL-P2-1222 local trial. Never print student text."""

import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

# All assigned products, including tasks blocked before any model call.
COURSES = {
    "A": "loops conditional_statements file_pointers dynamic_memory_allocation",
    "B": "javascript sql data_types defining_custom_types css html",
    "C": "http ip dom tcp flask ajax",
    "D": "",
    "E": "python internet_primer",
    "F": "lecture0 lecture1 lecture2 lecture3",
}
EXERCISES = {"A": 3, "B": 2, "C": 2, "D": 0, "F": 0}
LIMITS = {"A": 34, "B": 46, "C": 58, "D": 3, "E": 10, "F": 24}


def load(path):
    return json.loads(path.read_bytes())


def require(test, path):
    if not test:
        raise ValueError(f"Missing or inconsistent evidence at {path.name}")


def sha(body):
    return hashlib.sha256(body).hexdigest()


def content(path):
    return load(path)["choices"][0]["message"]["content"]


def request(path):
    return json.loads(load(path)["body"]["messages"][-1]["content"])


def ledger(folder, batch, seen):
    counts = Counter()
    calls = {}
    start, end = float("inf"), 0
    intents = list(folder.glob("*.intent"))
    require(
        0
        < len(intents)
        == len(list(folder.glob("*.receipt")))
        == len(list(folder.glob("*.raw")))
        <= LIMITS[batch],
        folder,
    )
    for path in intents:
        intent = load(path)
        raw = path.with_suffix(".raw")
        receipt = load(path.with_suffix(".receipt"))
        fingerprint = sha(
            json.dumps(
                intent["body"], ensure_ascii=False, separators=(",", ":")
            ).encode()
        )
        require(fingerprint == intent["sha"] and fingerprint not in seen, path)
        seen.add(fingerprint)
        require(
            receipt["status"] == 200 and sha(raw.read_bytes()) == receipt["sha"], raw
        )
        usage = receipt["usage"]
        require(
            usage == load(raw)["usage"]
            and load(raw)["model"] == intent["body"]["model"],
            raw,
        )
        require(
            usage["prompt_tokens"]
            == usage["prompt_cache_hit_tokens"] + usage["prompt_cache_miss_tokens"],
            raw,
        )
        require(
            usage["total_tokens"]
            == usage["prompt_tokens"] + usage["completion_tokens"],
            raw,
        )
        start = min(start, intent["at"])
        end = max(end, receipt["at"])
        counts.update({k: v for k, v in usage.items() if type(v) is int})
        if intent["body"].get("stream") is False:
            calls[fingerprint] = receipt
    for journal in folder.glob("*.calls"):
        for row in load(journal):
            receipt = calls.pop(row["request_sha256"])
            require(
                row["received_at"] and row["response_sha256"] == receipt["sha"], journal
            )
            require(
                all(receipt["usage"][k] == v for k, v in row["usage"].items()), journal
            )
    require(not calls, folder)
    return {
        "sends": len(intents),
        "utc": [
            datetime.fromtimestamp(t, timezone.utc).isoformat() for t in (start, end)
        ],
        "usage": dict(counts),
    }


def verify_item(folder, course, stages, exercise):
    def file(suffix):
        return folder / (course + suffix)

    task = load(file(".task"))
    require(
        all(
            task[k] == v
            for k, v in json.loads(content(file("-author.raw"))).items()
            if k != "end"
        ),
        file(".task"),
    )
    grade = load(file(".score"))
    require(grade == json.loads(content(file("-judge.raw"))), file(".score"))
    labels = load(file(".labels"))
    require(set(labels.values()) == {"control", "adaptive"}, file(".labels"))
    judge = request(file("-judge.intent"))
    control = request(file("-control.intent"))
    adaptive = request(file("-adaptive.intent"))
    require(
        control["speech"] == adaptive["speech"]
        and control["learner_question"] == adaptive["learner_question"],
        file(".task"),
    )
    require([r[3] for r in adaptive["speech"]] == judge["course"], file(".task"))
    for data in (control, adaptive):
        require(
            data["learner_record"]["student_reflection"] == task["current"],
            file(".task"),
        )
    require(
        "prior_note" not in control["learner_record"]
        and "prior_coaching" not in control["learner_record"],
        file(".task"),
    )
    require(
        adaptive["learner_record"]["prior_note"]["reflection"] == task["old"],
        file(".task"),
    )
    previous = load(file(".detail"))["topic"].get("prior_coaching")
    if previous:
        require(
            adaptive["learner_record"]["prior_coaching"]
            == {k: v for k, v in previous.items() if k != "turn_id"},
            file(".detail"),
        )
    scores = {}
    for stage in stages:
        key = next(
            (k for k, v in labels.items() if v == stage),
            "original" if stage == "prior" else stage,
        )
        path = file("-" + stage + ".view")
        turn = load(path)["turns"][-1] if path.exists() else {}
        delivered = turn.get("outcome") == "answered"
        presented = judge["options"][key] if key in labels else judge[key]
        require(delivered == bool(presented), path)
        if delivered:
            require(
                presented["action"] == turn["next_action"]["kind"]
                and presented["step"] == turn["next_action"]["text"],
                path,
            )
            require(
                presented["reason"] == turn["observation"]["text"]
                and presented["excerpt"] == turn["observation"]["quote"],
                path,
            )
            require(
                presented["support"] == [c["text"] for c in turn["citations"]], path
            )
        if (
            folder.name == "F"
            and stage == "follow"
            and path.exists()
            and scores["adaptive"].get("action") == "practice"
        ):
            follow = request(file("-follow.intent"))
            require(
                follow["learner_record"] == {}
                and follow["dialogue"][0]["activity"] == "practice"
                and follow["dialogue"][0]["question"] is None,
                path,
            )
        scores[stage] = result(grade.get(key), delivered)
        if delivered:
            scores[stage]["action"] = presented["action"]
    if exercise:
        for stage in ("exercise", "first", "second"):
            path = file("." + stage)
            obj = load(path) if path.exists() else {}
            delivered = obj.get("kind") in ("practice", "guidance")
            require(obj == judge["study"].get(stage, {}), path)
            if stage != "exercise" and path.exists():
                body = request(file("-" + stage + "-guide_answer.intent"))
                require(
                    set(body) == {"answer", "course", "question"}
                    and body["answer"] == load(file(".answers"))[stage],
                    path,
                )
            scores[stage] = result(grade.get(stage), delivered)
    return scores


def result(grade, delivered):
    # Preserve the judge's raw digits. Only the runtime establishes delivery.
    digits = "".join(map(str, grade["scores"])) if grade else None
    if delivered and not digits:
        raise ValueError("Missing judgment")
    return {
        "raw": digits,
        "score": digits[:3] + "1" if delivered else "0000",
        "personal": grade.get("personal") if delivered else 0,
    }


def contrast(folder, course):
    def file(suffix):
        return folder / (course + suffix)

    task = load(file(".task"))
    require(task == json.loads(content(file("-author.raw"))), file(".task"))
    judge = request(file("-judge.intent"))
    grades = load(file(".score"))
    require(
        grades == json.loads(content(file("-judge.raw"))) and judge["task"] == task,
        file(".score"),
    )
    reference = request(file("-control.intent"))
    labels = load(file(".labels"))
    require(set(labels.values()) == {"control", "one", "two"}, file(".labels"))
    scores = {}
    paired = []
    for key, stage in labels.items():
        data = request(file("-" + stage + ".intent"))
        require(
            data["speech"] == reference["speech"]
            and data["learner_question"] == reference["learner_question"],
            file(".labels"),
        )
        if stage != "control":
            note = data["learner_record"].pop("prior_note")
            require(note["reflection"] == task[stage], file(".task"))
            data.pop("earlier_passages")
            data.pop("response_schema")
            paired.append(data)
        require(data["learner_record"] == reference["learner_record"], file(".labels"))
        turn = load(file("-" + stage + ".view"))["turns"][-1]
        presented = judge["options"][key]
        require(
            turn["outcome"] == "answered"
            and presented
            == {
                "action": turn["next_action"]["kind"],
                "step": turn["next_action"]["text"],
                "links": [r["text"] for r in turn["citations"]],
            },
            file(".labels"),
        )
        scores[stage] = {
            history: result({"scores": grades[key][history]}, True)
            for history in ("one", "two")
        }
        scores[stage]["action"] = presented["action"]
    require(paired[0] == paired[1], file(".labels"))
    return scores


def reconcile(root):
    batches = {}
    seen = set()
    for batch, courses in COURSES.items():
        folder = root if batch == "A" else root / batch
        for name in ["sources.sha"] + ([] if batch == "D" else ["items.sha"]):
            for line in (folder / name).read_text().splitlines():
                expected, target = line.split()
                require(
                    sha((folder / target).read_bytes()) == expected, folder / target
                )
        stages = (
            ["prior"]
            + (["early"] if batch == "C" else [])
            + ["control", "adaptive", "follow"]
        )
        items = {
            c: contrast(folder, c)
            if batch == "E"
            else verify_item(folder, c, stages, i < EXERCISES[batch])
            for i, c in enumerate(courses.split())
        }
        if batch == "D":
            for stage in ["prior", "adaptive", "follow"]:
                path = folder / (stage + ".view")
                turn = load(path)["turns"][-1]
                require(turn["outcome"] == "answered", path)
                items[stage] = turn["next_action"]["kind"]
        batches[batch] = dict(
            candidate=(folder / "candidate").read_text().strip(),
            identity=(folder / "identity").read_text().splitlines(),
            **ledger(folder, batch, seen),
            items=items,
        )
    require(sum(b["sends"] for b in batches.values()) <= 152, root)
    return batches


if __name__ == "__main__":
    print(json.dumps(reconcile(Path(sys.argv[1])), indent=2))
