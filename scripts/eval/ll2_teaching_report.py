"""Reconcile the private P2.1 trials offline. Emit only aggregates and categorical outcomes."""

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ll2_adaptive_report import content, load, request, require, sha

TIMELINE = ("adaptive", "follow", "again", "respond")
ARMS = ("current", "paired", "memory")


def reconcile(folder, seen, limit):
    counters = Counter()
    dispatched = {}
    calls = sorted(folder.glob("*.intent"), key=lambda f: load(f)["at"])
    require(
        0
        < len(calls)
        == len(list(folder.glob("*.raw")))
        == len(list(folder.glob("*.receipt")))
        <= limit,
        folder,
    )
    end = 0
    for f in calls:
        req = load(f)
        raw = f.with_suffix(".raw")
        receipt = load(f.with_suffix(".receipt"))
        key = sha(
            json.dumps(req["body"], ensure_ascii=False, separators=(",", ":")).encode()
        )
        require(
            key == req["sha"] and key not in seen and end <= req["at"] <= receipt["at"],
            f,
        )
        seen.add(key)
        end = receipt["at"]
        require(
            receipt["status"] == 200
            and sha(raw.read_bytes()) == receipt["sha"]
            and load(raw)["model"] == req["body"]["model"],
            raw,
        )
        u = receipt["usage"]
        require(
            u == load(raw)["usage"]
            and u["prompt_tokens"]
            == u["prompt_cache_hit_tokens"] + u["prompt_cache_miss_tokens"]
            and u["total_tokens"] == u["prompt_tokens"] + u["completion_tokens"],
            raw,
        )
        counters.update({k: v for k, v in u.items() if type(v) == int})
        if req["body"].get("stream") is False:
            dispatched[key] = receipt
    blocked = []
    for journal in folder.glob("*.calls"):
        for row in load(journal):
            key = row["request_sha256"]
            if not row["received_at"]:
                # One preflight stopped an identical no-history prompt. Match the
                # blocked journal to the single paid request and both view IDs.
                pair = journal.with_name(journal.stem + "-paired.intent")
                memory = journal.with_name(journal.stem + "-memory.intent")
                require(
                    not memory.exists()
                    and not row["status_code"]
                    and not row["response_sha256"]
                    and row["error_code"] == "TUTOR_PROTOCOL_FAILURE"
                    and key == load(pair)["sha"]
                    and row["turn_id"]
                    == load(memory.with_suffix(".view"))["turns"][-1]["turn_id"]
                    and len(
                        [
                            j
                            for j in load(journal)
                            if j["request_sha256"] == key and j["received_at"]
                        ]
                    )
                    == 1,
                    journal,
                )
                blocked.append(journal.stem)
                continue
            receipt = dispatched.pop(key)
            require(
                row["response_sha256"] == receipt["sha"]
                and all(receipt["usage"][k] == v for k, v in row["usage"].items()),
                journal,
            )
    require(not dispatched, folder)
    return {
        "sends": len(calls),
        "usage": dict(counters),
        "duplicate_preflight": blocked,
        "utc": [
            datetime.fromtimestamp(t, timezone.utc).isoformat()
            for t in (load(calls[0])["at"], end)
        ],
    }


def verify_hashes(folder):
    for name in ("batch.sha", "sources.sha", "items.sha", "grading.sha"):
        for row in (folder / name).read_text().splitlines():
            digest, filename = row.split()
            path = folder / filename
            require(sha(path.read_bytes()) == digest, path)


def scores(bits, delivered, path):
    require(len(bits) == 4 and set(bits) <= {0, 1}, path)
    return bits if delivered else [0] * 4


def check_order(before, after):
    require(load(before)["at"] <= load(after)["at"], after)


def audit_path(folder, name, result, prior):
    """Verify attribution from actual delivered interventions, independently of the prompt."""
    history = {}
    last = None
    for stage in TIMELINE:
        view = folder / (name + "-" + stage + ".view")
        row = result[stage]
        if "move" not in row:
            continue
        t = load(view)["turns"][-1]
        obs = t["observation"]
        skill = obs["skill"]
        require(
            skill in {"meaning", "operation", "order", "boundary", "condition"}
            and obs.get("responded_to") == last,
            view,
        )
        current = history.setdefault(skill, {"observations": 0, "responses": {}})
        current["observations"] += 1
        current["latest"] = obs["finding"]
        if last and obs["finding"] != "uncertain":
            current["responses"].setdefault(last, Counter())[obs["finding"]] += 1
        last = obs["move"]
        row["skill"] = skill
    require({p["skill"] for p in prior} == set(history), folder)
    for p in prior:
        require(
            set(p)
            <= {
                "skill",
                "latest",
                "review",
                "observations",
                "responses",
                "last_difficulty",
                "last_reasoned",
                "try_first",
                "change_from",
            },
            folder,
        )
        require(all(p[k] == v for k, v in history[p["skill"]].items()), folder)
        if "try_first" in p:
            require(p["responses"][p["try_first"]].get("reasoned", 0) > 0, folder)
    if "move" in result["again"]:
        prompts = [
            load(folder / (name + "-" + s + ".view"))["turns"][-1]
            for s in ("follow", "again")
        ]
        result["again"]["same_instruction"] = (
            prompts[0]["next_action"]["text"] == prompts[1]["next_action"]["text"]
        )
        result["again"]["changed_hint"] = (
            prompts[0]["observation"]["text"] != prompts[1]["observation"]["text"]
        )
    if "move" in result["memory"]:
        result["memory"]["recommended"] = [
            p["try_first"] for p in prior if "try_first" in p
        ]


def verify(folder, name):
    def file(suffix):
        return folder / (name + suffix)

    def response(suffix, source):
        obj = load(file(suffix))
        require(obj == json.loads(content(file("-" + source + ".raw"))), file(suffix))
        return obj

    task = load(file(".task"))
    author = json.loads(content(file("-author.raw")))
    require(all(task[k] == v for k, v in author.items()), file(".task"))
    course = request(file("-author.intent"))["course"]
    grade = response(".score", "judge")
    labels = load(file(".labels"))
    require(
        set(labels.values()) == set(ARMS) and set(labels) == set("ABC"), file(".labels")
    )
    judge = request(file("-judge.intent"))
    require(
        course == judge["course"] and task["transfer"] == judge["transfer"],
        file(".task"),
    )
    data = {
        arm: request(file("-" + arm + ".intent"))
        for arm in ARMS
        if file("-" + arm + ".intent").exists()
    }
    prior = load(file(".return"))["topic"]["prior_path"]
    require(("memory" in data) == bool(prior), file(".return"))
    if "current" in data:
        current = data["current"]["learner_record"]
        require(
            "prior_note" not in current and "learning_path" not in data["current"],
            file("-current.intent"),
        )
        for arm, r in data.items():
            require(
                current.items() <= r["learner_record"].items()
                and r["learner_question"] == data["current"]["learner_question"]
                and [line[3] for line in r["speech"]] == course,
                file("-" + arm + ".intent"),
            )
    if prior:
        pair = load(file("-paired.intent"))["body"]
        full = load(file("-memory.intent"))["body"]
        require(data["memory"].pop("learning_path") == prior, file(".return"))
        require(data["memory"] == data["paired"], file("-memory.intent"))
        full["messages"][-1]["content"] = pair["messages"][-1]["content"]
        require(full == pair, file("-paired.intent"))
    result = {}
    for label, stage in [*((s, s) for s in TIMELINE), *labels.items()]:
        obj = grade[label]
        shown = judge["options" if label in labels else "timeline"][label]
        view = file("-" + stage + ".view")
        turn = load(view)["turns"][-1] if view.exists() else {}
        delivered = turn.get("outcome") == "answered" and bool(turn["next_action"])
        require(delivered == bool(shown), view)
        row = result[stage] = {
            "scores": scores(obj["scores"], delivered, view),
            "published": delivered,
        }
        if row["scores"] != obj["scores"]:
            row["judge_scores"] = obj["scores"]
        if delivered:
            obs = turn["observation"]
            require(
                shown["hint"] == obs["text"]
                and shown["action"] == turn["next_action"]
                and shown["cited"] == [c["text"] for c in turn["citations"]],
                view,
            )
            row["move"] = obs.get("move", turn["next_action"]["kind"])
            if "finding" in obs:
                row["finding"] = obs["finding"]
        else:
            row["failure"] = turn.get("error_code") or turn.get("outcome") or "blocked"
        if (
            stage in TIMELINE[1:]
            and view.exists()
            and result["adaptive"].get("move") == "practice"
        ):
            require(
                request(file("-" + stage + ".intent"))["learner_record"] == {}, view
            )
        if label in labels or stage == "again":
            student = stage + "-student" if label in labels else "attempt"
            if delivered:
                check_order(
                    file("-" + stage + ".receipt"), file("-" + student + ".intent")
                )
                split = label in labels and not name.startswith("ai")
                if split:
                    actual = load(file("-" + stage + ".student"))
                    recall = json.loads(content(file("-" + student + ".raw")))["reply"]
                    transfer = file("-" + stage + "-transfer.intent")
                    check_order(file("-" + student + ".receipt"), transfer)
                    require(
                        request(transfer)
                        == {
                            "initial": task["old"],
                            "recall": recall,
                            "transfer": task["transfer"],
                        },
                        transfer,
                    )
                    require(
                        actual
                        == {
                            "reply": recall,
                            "transfer": json.loads(
                                content(transfer.with_suffix(".raw"))
                            )["transfer"],
                        },
                        transfer,
                    )
                else:
                    actual = response(
                        "-" + stage + ".student" if label in labels else ".attempt",
                        student,
                    )
                require(shown["student"] == actual, view)
                payload = request(file("-" + student + ".intent"))
                evidence = (
                    payload["shown"] if label in labels else payload["support"][-1]
                )
                require(
                    evidence
                    == {"action": shown["action"]["text"], "hint": shown["hint"]},
                    view,
                )
                if label in labels:
                    expected = {
                        "initial": task["old"],
                        "task": task["question"],
                        "shown": evidence,
                    }
                    if not split:
                        expected["transfer"] = task["transfer"]
                    require(payload == expected, view)
                else:
                    check_order(file("-attempt.receipt"), file("-respond.intent"))
                    require(
                        actual["reply"]
                        == request(file("-respond.intent"))["learner_question"],
                        view,
                    )
            for key in ["reply", "transfer"] if label in labels else ["reply"]:
                row[key] = obj[key] if delivered else 0
                require(row[key] in (0, 1), view)
    audit_path(folder, name, result, prior)
    return result


def practice(folder, name):
    def file(suffix):
        return folder / (name + suffix)

    stages = ("exercise", "first", "second")
    ex = load(file(".exercise"))
    if ex.get("kind") != "practice":
        return dict(
            failure=ex.get("error", ex.get("kind")),
            published=[],
            **{s: [0] * 4 for s in stages},
        )
    grade = load(file(".p1score"))
    require(grade == json.loads(content(file("-p1judge.raw"))), file(".p1score"))
    judge = request(file("-p1judge.intent"))
    require(judge["exercise"] == ex, file(".exercise"))
    require(judge["goal"] == load(file(".task"))["goal"], file(".task"))
    report = {
        "exercise": scores(grade["exercise"], True, file(".exercise")),
        "published": ["exercise"],
    }
    for idx, stage in enumerate(stages[1:], 1):
        if not file("." + stage).exists():
            report[stage] = [0] * 4
            continue
        student = f"-student{idx}"
        attempt = load(file(f".student{idx}"))
        require(
            attempt == json.loads(content(file(student + ".raw"))),
            file(student + ".raw"),
        )
        feedback = load(file("." + stage))
        coaching = file("-" + stage + "-guide_answer.intent")
        body = request(coaching)
        require(
            set(body) == {"question", "answer", "course"}
            and (
                "".join(body["answer"].values())
                if isinstance(body["answer"], dict)
                else body["answer"]
            )
            == attempt["answer"]
            and body["question"] == ex["questions"][0]["question"]
            and judge[stage] == feedback,
            coaching,
        )
        require(judge["attempt" if idx == 1 else "revised"] == attempt, coaching)
        require(
            list(body["course"].values()) == [c["text"] for c in ex["citations"]],
            coaching,
        )
        check_order(file(student + ".receipt"), coaching)
        if feedback.get("kind") == "guidance":
            report["published"].append(stage)
            quote = feedback["observations"][0]["learner_quote"]
            require(quote in attempt["answer"], coaching)
            if isinstance(body["answer"], dict):
                arguments = load(coaching.with_suffix(".raw"))["choices"][0]["message"][
                    "tool_calls"
                ][0]["function"]["arguments"]
                require(
                    quote == body["answer"][json.loads(arguments)["learner_quote"]],
                    coaching,
                )
        else:
            report[stage + "_error"] = feedback.get("error", feedback.get("kind"))
        report[stage] = scores(
            grade[stage], feedback.get("kind") == "guidance", coaching
        )
        if idx == 2:
            check_order(file("-first-guide_answer.receipt"), file(student + ".intent"))
            payload = request(file(student + ".intent"))
            hint = load(file(".first"))["observations"][0]
            require(
                payload
                == {
                    "question": body["question"],
                    "first": load(file(".student1"))["answer"],
                    "feedback": {
                        f: hint[f]
                        for f in ("learner_quote", "observation", "next_step")
                    },
                },
                coaching,
            )
    report.update(
        initial_error=grade["initial_error"],
        corrected=grade["corrected"] if file(".student2").exists() else 0,
    )
    return report


def run(folder, seen):
    verify_hashes(folder)
    _, limit = next(
        (k, v)
        for k, v in (("ai", 108), ("r", 123), ("w", 123))
        if (folder / (k + "1.srt")).exists()
    )
    charges = reconcile(folder, seen, limit)
    usage = charges["usage"]
    charges["peak_usd"] = (
        6 * usage["prompt_cache_hit_tokens"]
        + 300 * usage["prompt_cache_miss_tokens"]
        + 1200 * usage["completion_tokens"]
    ) / 1e9
    names = sorted(f.stem for f in folder.glob("*.task"))
    require(len(list(folder.glob("*.calls"))) == len(names), folder)
    tutor = {name: verify(folder, name) for name in names}
    assigned = sorted(p.stem for p in folder.glob("*.srt"))
    study = {name: practice(folder, name) for name in assigned[:3]}
    matched = [
        n for n in names if load(folder / (n + ".return"))["topic"]["prior_path"]
    ]
    for path in folder.glob("*.srt"):
        if path.stem in names:
            continue
        try:
            json.loads(content(folder / (path.stem + "-author.raw")))
        except json.JSONDecodeError:
            tutor[path.stem] = {
                s: dict(
                    scores=[0] * 4,
                    failure="author_json",
                    **(
                        {"reply": 0}
                        if s == "again"
                        else {"reply": 0, "transfer": 0}
                        if s in ARMS
                        else {}
                    ),
                )
                for s in TIMELINE + ARMS
            }
        else:
            raise ValueError("Unexpected missing material")
    require(len(tutor) == 6, folder)
    require(set(assigned) == set(tutor), folder)
    totals = {}
    for stage in TIMELINE + ARMS:
        items = [r[stage] for r in tutor.values()]
        totals[stage] = dict(
            published=sum(i.get("published", False) for i in items),
            dimensions=[sum(col) for col in zip(*(i["scores"] for i in items))],
            passed=sum(all(i["scores"]) for i in items),
            **{
                key: sum(i[key] for i in items)
                for key in ("reply", "transfer")
                if key in items[0]
            },
        )
    paired = {
        arm: {
            "passed": sum(all(tutor[n][arm]["scores"]) for n in matched),
            "reply": sum(tutor[n][arm]["reply"] for n in matched),
            "transfer": sum(tutor[n][arm]["transfer"] for n in matched),
        }
        for arm in ARMS
    }
    return {
        "paired": paired,
        "candidate": (folder / "candidate").read_text().strip(),
        "batch_sha256": sha((folder / "batch.sha").read_bytes()),
        "source_sha256": sha((folder / "sources.sha").read_bytes()),
        "tasks_sha256": sha((folder / "items.sha").read_bytes()),
        "charges": charges,
        "matched": matched,
        "totals": totals,
        "tutor": tutor,
        "study": study,
    }


if __name__ == "__main__":
    seen = set()
    print(
        json.dumps(
            [run(Path(p), seen) for p in sys.argv[1:]],
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
