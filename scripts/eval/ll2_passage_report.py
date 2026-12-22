"""Offline reconciliation of LL-P1N-1222. Do not print student or provider text."""

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ll2_adaptive_report import (
    content,
    load,
    request,
    require,
    result,
    sha,
    verify_item,
)


def item(folder, course, *, with_gap=True):
    def path(ext):
        return folder / (course + ext)

    def get(ext):
        return load(path(ext))

    task = get(".task")
    source = request(path("-author.intent"))
    require(
        all(
            task[key] == value
            for key, value in json.loads(content(path("-author.raw"))).items()
        ),
        path(".task"),
    )
    if with_gap:
        require(get(".gap")["kind"] == "insufficient_evidence", path(".gap"))
    else:
        require(any("一" <= ch <= "龥" for ch in task["goal"]), path(".task"))
    for stage in ("gap", "old", "new") if with_gap else ("old", "new"):
        setter = path("-" + stage + "-set_problem.intent")
        data = request(setter)
        require(data["goal"] == task["goal"], setter)
        if stage != "gap":
            cues = data["course"]
            labels_in_order = [f"s{i + 1}" for i in range(len(cues))]
            require(
                [cues[label] for label in labels_in_order] == source["course"], setter
            )
            require(
                list(cues)
                == (labels_in_order if stage == "new" else sorted(labels_in_order)),
                setter,
            )
        solver = path("-" + stage + "-solve_problem.intent")
        if solver.exists():
            check = request(solver)
            require(
                check["goal"] == data["goal"] and check["course"] == data["course"],
                solver,
            )
            require(list(check["course"]) == list(data["course"]), solver)
    interrupted = not path(".new").exists()
    if interrupted:
        require(
            not path("-new-solve_problem.receipt").exists()
            and path("-new-solve_problem.intent").exists()
            and not path(".answers").exists()
            and get(".old").get("error"),
            path(".task"),
        )
        return {
            "gap": get(".gap")["kind"],
            "old": "0000",
            "old_stop": get(".old")["error"],
            "new": "0000",
            "new_stop": "UNKNOWN",
            "first": "0000",
            "second": "0000",
        }
    judge = request(path("-score.intent"))
    scores = get(".grade")
    labels = get(".key")
    require(set(labels.values()) == {"new", "old"}, path(".key"))
    require(scores == json.loads(content(path("-score.raw"))), path(".grade"))
    require(
        source["course"] == judge["course"] and judge["goal"] == task["goal"],
        path(".task"),
    )
    out = {"gap": get(".gap")["kind"]} if with_gap else {}
    for key, stage in labels.items():
        article = get("." + stage)
        delivered = article.get("kind") == "practice"
        presented = judge[key]
        require(delivered == bool(presented), path(".key"))
        if delivered:
            question = dict(article["questions"][0])
            question.pop("guidance_version")
            require(
                presented == {"task": question, "citations": article["citations"]},
                path("." + stage),
            )
        record = result(scores[key], delivered)
        out[stage] = record["score"]
        if record["raw"] != record["score"]:
            out[stage + "_raw"] = record["raw"]
        if not delivered:
            out[stage + "_stop"] = article.get("error") or article["kind"]
    for stage in ("first", "second"):
        file = path("." + stage)
        feedback = load(file) if file.exists() else {}
        if file.exists():
            require(labels[judge["feedbackFor"]] == "new", file)
            data = request(path("-" + stage + "-guide_answer.intent"))
            require(
                set(data) == {"answer", "course", "question"}
                and data["answer"] == get(".answers")[stage] == judge["answers"][stage]
                and data["question"] == get(".new")["questions"][0]["question"],
                file,
            )
        delivered = feedback.get("kind") == "guidance"
        require(judge.get(stage) == (feedback if delivered else None), file)
        record = result(scores[stage], delivered)
        out[stage] = record["score"]
        if record["raw"] != record["score"]:
            out[stage + "_raw"] = record["raw"]
        if feedback.get("error"):
            out[stage + "_stop"] = feedback["error"]
    if course in ("lecture4", "lecture5", "lecture6"):
        out["coaching"] = verify_item(
            folder, course, ["prior", "control", "adaptive", "follow"], False
        )
        if (
            out["coaching"]["adaptive"].get("action") == "practice"
            and path("-follow.intent").exists()
        ):
            follow = request(path("-follow.intent"))
            require(
                follow["learner_record"] == {}
                and follow["dialogue"][0]["activity"] == "practice"
                and follow["dialogue"][0]["question"] is None,
                path("-follow.intent"),
            )
    return out


def charges_for(folder, live, zh):
    stopped = {
        line.split()[1] for line in (folder / "stopped.sha").read_text().splitlines()
    }
    seen, unknown, tutor = set(), [], {}
    totals = {b: Counter() for b in "ABCD"}
    times = {b: [] for b in "ABCD"}
    intents = [p for root in (folder, live, zh) for p in root.glob("*.intent")]
    for file in intents:
        if file.parent == folder:
            batch = "A" if file.name in stopped else "B"
        else:
            batch = "C" if file.parent == live else "D"
        row = load(file)
        digest = sha(
            json.dumps(row["body"], ensure_ascii=False, separators=(",", ":")).encode()
        )
        require(row["sha"] == digest and digest not in seen, file)
        seen.add(digest)
        times[batch].append(row["at"])
        raw = file.with_suffix(".raw")
        receipt = file.with_suffix(".receipt")
        if not receipt.exists():
            require(not raw.exists() and batch == "A", file)
            unknown.append(file.stem)
            continue
        data = load(receipt)
        usage = data["usage"]
        require(data["status"] == 200 and data["sha"] == sha(raw.read_bytes()), receipt)
        require(
            load(raw)["usage"] == usage and load(raw)["model"] == row["body"]["model"],
            raw,
        )
        require(
            usage["total_tokens"]
            == usage["completion_tokens"] + usage["prompt_tokens"],
            raw,
        )
        require(
            usage["prompt_tokens"]
            == usage["prompt_cache_hit_tokens"] + usage["prompt_cache_miss_tokens"],
            raw,
        )
        times[batch].append(data["at"])
        totals[batch].update({k: v for k, v in usage.items() if type(v) is int})
        if row["body"].get("stream") is False:
            tutor[digest] = data
    for journal in folder.glob("*.calls"):
        for row in load(journal):
            data = tutor.pop(row["request_sha256"])
            require(
                row["received_at"] and row["response_sha256"] == data["sha"], journal
            )
            require(
                all(data["usage"][k] == v for k, v in row["usage"].items()), journal
            )
    require(not tutor, folder)
    a = load(folder / "settlement.json")
    require(unknown == a["unknown"] == ["lecture8-new-solve_problem"], folder)
    require(
        len(times["A"]) == 2 * a["confirmed"] + 1 and a["usage"] == totals["A"], folder
    )
    require(max(times["A"]) < a["at"] < min(times["B"]), folder)
    require(len(times["B"]) <= 2 * 29 and len(intents) <= 105, folder)
    require(max(times["C"]) < min(times["D"]) and len(times["D"]) <= 2 * 20, zh)
    require(max(times["B"]) < min(times["C"]) and len(times["C"]) <= 2 * 9, live)
    require(
        len(seen) - 1
        == sum(len(list(root.glob("*.receipt"))) for root in (folder, live, zh))
        == sum(len(list(root.glob("*.raw"))) for root in (folder, live, zh)),
        folder,
    )
    return {
        "intents": len(seen),
        "confirmed": len(seen) - len(unknown),
        "unknown": unknown,
        "usage": dict(sum(totals.values(), Counter())),
        "batches": {
            b: {
                "utc": [
                    datetime.fromtimestamp(t, timezone.utc).isoformat()
                    for t in (min(timestamps), max(timestamps))
                ],
                "confirmed": len(timestamps) // 2,
                "usage": dict(totals[b]),
            }
            for b, timestamps in times.items()
        },
    }


def verify_lists(folder, *extra):
    for name in ("batch.sha", "sources.sha", "items.sha", *extra):
        for line in (folder / name).read_text().splitlines():
            digest, filename = line.split()
            file = folder / filename
            require(file.parent == folder and sha(file.read_bytes()) == digest, file)


def live_report(folder):
    submitted = load(folder / "viewing.answers")
    history = load(folder / "history")
    require(
        [a["answer_text"] for a in history]
        == [submitted["second"], submitted["first"]],
        folder,
    )
    task = load(folder / "viewing.task")
    require(
        load(folder / "viewing-author.receipt")["at"]
        < load(folder / "viewing-gap-set_problem.intent")["at"],
        folder,
    )
    runs = {}
    for stage in ("gap", "new", "first", "second"):
        page = load(folder / ("viewing." + stage))
        run = page["run"]
        require(
            run["model_calls"]
            == len(list(folder.glob("viewing-" + stage + "-*.receipt"))),
            folder,
        )
        if stage in ("gap", "new"):
            body = request(folder / ("viewing-" + stage + "-set_problem.intent"))
            require(body["goal"] == task["goal"] == run["goal"], folder)
            if stage == "new":
                require(
                    list(body["course"].values())
                    == request(folder / "viewing-author.intent")["course"],
                    folder,
                )
            article = page["artifact"]
            require(
                all(
                    set(q) == {"question", "evidence_ids"} for q in article["questions"]
                ),
                folder,
            )
            outcome = article["kind"]
        else:
            body = request(folder / ("viewing-" + stage + "-guide_answer.intent"))
            require(
                set(body) == {"course", "question", "answer"}
                and body["answer"] == submitted[stage],
                folder,
            )
            require(
                body["question"]
                == load(folder / "viewing.new")["artifact"]["questions"][0]["question"],
                folder,
            )
            outcome = (
                page["feedback"]["content"]["kind"]
                if page.get("feedback")
                else run["error_code"]
            )
        runs[stage] = {
            "status": run["status"],
            "calls": run["model_calls"],
            "outcome": outcome,
        }
    return {
        "candidate": (folder / "candidate").read_text().strip(),
        "sources_sha256": sha((folder / "sources.sha").read_bytes()),
        "items_sha256": sha((folder / "items.sha").read_bytes()),
        "runs": runs,
    }


def report(folder, live, zh):
    verify_lists(folder, "batch-b.sha", "stopped.sha")
    verify_lists(live)
    verify_lists(zh)
    charges = charges_for(folder, live, zh)
    # The author and product are independent calls. Confirm all tasks
    # existed before exercise generation, including the interrupted item.
    for root, size in ((folder, 6), (zh, 2)):
        authored = [load(path)["at"] for path in root.glob("*-author.receipt")]
        first = min(load(path)["at"] for path in root.glob("*-set_problem.intent"))
        require(len(authored) == size and max(authored) < first, root)
    usage = charges["usage"]
    charges["estimated_nano_usd"] = (
        6 * usage["prompt_cache_hit_tokens"]
        + 300 * usage["prompt_cache_miss_tokens"]
        + 1200 * usage["completion_tokens"]
    )
    return {
        "candidate": (folder / "candidate").read_text().strip(),
        "sources_sha256": sha((folder / "sources.sha").read_bytes()),
        "items_sha256": sha((folder / "items.sha").read_bytes()),
        "batch": "LL-P1N-1222",
        "live": live_report(live),
        "chinese": {
            "candidate": (zh / "candidate").read_text().strip(),
            "sources_sha256": sha((zh / "sources.sha").read_bytes()),
            "items_sha256": sha((zh / "items.sha").read_bytes()),
            "results": {k: item(zh, k, with_gap=False) for k in ("sql1", "sql2")},
        },
        "charges": charges,
        "results": {f"lecture{i}": item(folder, f"lecture{i}") for i in range(4, 10)},
    }


if __name__ == "__main__":
    print(
        json.dumps(
            report(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])),
            indent=2,
            sort_keys=True,
        )
    )
