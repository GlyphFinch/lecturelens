"""Reconcile P4.2's private, frozen four-arm trials. No network or inference."""

import base64
import itertools
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

from lecturelens_real_eval.tutor import temporal
from lecturelens_real_eval.tutor.flash_ledger import build_digest
from lecturelens_real_eval.tutor.flash_provider import MODEL, parse
from ll2_harness_report import load, require, sha, subtitles
from ll2_p32_report import assignments, verify_manifest
from ll2_p33_report import check_sources, summary

BASE = "3db1707376fc3870ff844f1615019341a7c85a13"
FIRST = "79d314440f12ee7e23c3ae389d1aa6009a72c95a"
ABORTED = "488bb1b90ab6e721110dc194a57c274e8edb0a59"
PREVIOUS_BUILD = "96f5566add75cd66cd49a2ba5298bc95d8a2b983dbe9d6f5a379e8ae0fe2b0bf"
FINAL = "3c15d6f32d233d33ab62b862b5f51dce4a7e2182"
PREVIEW = "b7748d828d517344bc730a8a8063c08d2b256c95"
BUILD = "adf25ae874db57bb80789e9d1c0949fc75b6ad32a04e49a73da2c4539b14192c"
FREEZES = {
    FINAL: (BUILD, "b42d92b3ed2abc5cd7e688a04d3ea47d21ade6b5e4af9a44539b209a44f01985"),
    FIRST: (
        "a0a14e8548708ac2f7c3597b5b8578d0a96f2d499330c481ab4ee5e475c523cf",
        "7a2b92bcb1112a88ad27843c4938187a01b3018576fa2b2f4d79183db7aff879",
    ),
    ABORTED: (
        PREVIOUS_BUILD,
        "c21fda948d888fea9a893e6e02efef955881f2873f46318cc006b89418331854",
    ),
}


def journal(folder, seen, *, rejected=None):
    web = folder.name in ("web", "preview")
    calls = {}
    keys = {p.stem for p in folder.glob("*.intent")}
    complete = keys - ({rejected} if rejected else set())
    require(keys and complete == {p.stem for p in folder.glob("*.receipt")}, "receipts")
    events = []
    if web:
        limit = 8 if FIRST in (folder / "plan").read_text() else 6
        require(len(keys) <= limit and not (folder / "halt").exists(), "browser")
    else:
        plan = load(folder / "plan")
        require(
            keys == {p.stem for p in folder.glob("*.raw")} and len(keys) <= plan["cap"],
            "raw",
        )
    for name in sorted(keys):
        sent = load(folder / (name + ".intent"))

        code = name if web else sent["sha"]
        require(code not in seen, "duplicate request")
        seen.add(code)
        if name == rejected:
            raw = folder / (name + ".raw")
            require(
                sha(raw.read_bytes())
                == "ab0fd8b94f078706c86a87051b2b02569acea9d1bcc95a3b56fd669eace7e076"
                and load(raw)["error"]["code"] == "invalid_request_error",
                "rejection",
            )
            continue
        r = load(folder / (name + ".receipt"))
        if web:
            start, end = sent, r["at"]
            require(
                r["status"] == 200
                and r["model"] == MODEL
                and end < int((folder / "deadline").read_text()),
                "web",
            )
            sec = end - start
        else:
            start, end, sec = sent["at"], r["end"], r["seconds"]
            require(
                sent["id"] == name and plan["start"] <= start < end <= plan["end"], name
            )
            body = (folder / (name + ".raw")).read_bytes()
            reply = parse(
                body, structured=True, tools=sent.get("tools"), reason=sent["reason"]
            )
            require(all(r[k] == v for k, v in vars(reply).items()), name)
            require(json.loads(body)["model"] == MODEL, name)
        events.extend([(start, 1), (end, -1)])
        calls[name] = {
            "model": MODEL,
            "usage": r["usage"],
            "seconds": sec,
            "started": start,
            "end": end,
        }
    active = 0
    for _, change in sorted(events):
        active += change
        require(0 <= active <= (1 if web else plan["concurrency"]), "in-flight")
    return calls


def verify_scan(folder, course, scan, selected):
    views = []
    for ms, digest in zip(scan["times"], scan["ids"], strict=True):
        path = folder / course / "images" / f"{ms}.jpg"
        if ms % 9000 == (3000 if course == "lesson1" else 6000):
            path = folder / "images" / f"{ms}.jpg"
        jpeg = path.read_bytes()
        identity = f"tutor-frame-v1\n1\n1\n1\n{ms}\n{sha(jpeg)}"
        require(sha(identity.encode()) == digest, "scoped frame digest")
        url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        views.append(temporal.thumbnail({"image_url": {"url": url}}))
    end = temporal.choose_end(views, len(scan["anchors"]) - 1)
    require([scan["times"][0], scan["times"][end]] == selected, "selected pair")


def compare(root, revision, calls):
    folder, trial = root / "holdout", root / "trial"
    plan = load(trial / "plan")
    require(plan["git"] == revision and plan["baseline"] == BASE, "build")
    require((plan["build"], plan["freeze"]) == FREEZES[revision], "candidate")
    require(sha((folder / "freeze.sha256").read_bytes()) == plan["freeze"], "freeze")
    for stem in ("materials", "frozen", "freeze", "quality", "review"):
        verify_manifest(folder / (stem + ".sha256"))
    for line in (folder / "masked.sha256").read_text().splitlines():
        digest, name = line.split()
        require(
            name in ("anonymized.json", "support.json", "../key.json")
            and sha((folder / name).read_bytes()) == digest,
            "mask",
        )
    tasks, key = assignments(folder), load(root / "key.json")
    quality, sources, answers, evidence = (
        load(folder / (n + ".json"))
        for n in ("quality", "sources", "anonymized", "support")
    )
    require(
        set(answers)
        == set(evidence)
        == set(tasks)
        == {f"s{s}.{t}" for s in range(1, 5) for t in (1, 2)},
        "assigned",
    )
    require(
        set(key) == set(quality) == {f"{i}.{a}" for i in tasks for a in "WXYZ"},
        "aliases",
    )
    require(set(sources) == {k for k, v in key.items() if v in "NB"}, "sources")
    require(
        {p.stem for p in trial.glob("*.result")}
        == {f"{i}.{a}" for i in tasks for a in "NBDR"},
        "delivery",
    )
    past, groups, rows, used = defaultdict(list), defaultdict(list), {}, set()
    for item, (course, task) in tasks.items():
        require(
            task["auto"]
            and task["investigate"]
            and not task["frames"]
            and task["reference"],
            "task",
        )
        srt = folder / (course + ".srt")
        labels = [
            int(c.splitlines()[0])
            for c in re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip())
            if len(c.strip().splitlines()) >= 3
        ]
        addresses = dict(
            zip((r["evidence_id"] for r in subtitles(srt)), labels, strict=True)
        )
        require({key[item + "." + a] for a in "WXYZ"} == set("NBDR"), "mapping")
        for alias in "WXYZ":
            k = item + "." + alias
            arm = key[k]
            require(arm == key[item[:2] + ".1." + alias], "session alias")
            name = item + "." + arm
            result = load(trial / (name + ".result"))
            trace = result["calls"]
            require(
                trace == [f"{name}.{i + 1}" for i in range(len(trace))]
                and 1 <= len(trace) <= 3,
                name,
            )
            require(
                all(
                    calls[x]["end"] <= calls[y]["started"]
                    for x, y in itertools.pairwise(trace)
                ),
                "call order",
            )
            used.update(trace)
            answer = (
                result.get("answer")
                if result["outcome"] in ("answered", "socratic_prompt", "direct")
                else None
            )
            if answer:
                answer = re.sub(r"\[[a-f0-9]{64}\]", "", answer).strip()
                if result.get("missing"):
                    answer += "（缺证：" + " ".join(result["missing"]) + "）"
            history = past[item[:2], arm]
            require(
                answers[item][alias] == {"past": history, "answer": answer}, "history"
            )
            if answer:
                history.append([task["q"], answer])
            if arm in "NB":
                check_sources(
                    evidence[item][alias],
                    result,
                    {"frames": result["observed"]},
                    addresses,
                )
                require(
                    [ms for obs in result["tools"] for ms in obs.get("times", [])]
                    == result["observed"],
                    "observations",
                )
            else:
                require(
                    result["observed"] == (task["reference"] if arm == "R" else []),
                    "direct frames",
                )
                require(
                    result.get("answer")
                    == load(trial / (trace[0] + ".receipt"))["raw_content"],
                    "direct answer",
                )
            grades = quality[k] + sources.get(k, [])
            require(
                len(grades) == (4 if arm in "NB" else 2)
                and all(v in (0, 1, 2) for v in grades),
                "scores",
            )
            require(answer or grades[:2] == [0, 0], "missing")
            scans = result.get("scans", [])
            observed = result["observed"]
            row = {
                "grades": grades,
                "delivered": bool(answer),
                "passed": grades[:2] == [2, 2],
                "calls": len(trace),
                "seconds": round(sum(calls[x]["seconds"] for x in trace), 3),
                "frames": len(observed),
                "scan": bool(scans),
                "followup": sum(obs["tool"] == "look" for obs in result["tools"]) > 1,
                "reopen": any(obs.get("reopened") for obs in result["tools"]),
            }
            if scans:
                scan = scans[0]
                require(
                    set(observed[:2]) <= set(scan["times"])
                    and len(scan["times"]) == len(scan["ids"]) <= temporal.PROBE_LIMIT,
                    "scan",
                )
                verify_scan(folder, course, scan, observed[:2])
                row["shift_ms"] = observed[1] - scan["anchors"][-1]
                if len(scan["anchors"]) == 3 and row["followup"]:
                    row["replanned"] = observed[-1] != scan["anchors"][1]
            if not answer:
                row["failure"] = result.get("failure", result["outcome"])
            rows[name] = row
            groups[arm].append(row)
    require(used == set(calls), "call coverage")
    scores = {}
    for arm, group in groups.items():
        records = [r for k, r in calls.items() if k.split(".")[2] == arm]
        scores[arm] = summary(records) | {
            "turn_median_s": round(median(r["seconds"] for r in group), 3),
            "full_scores": [
                sum(r["grades"][i] == 2 for r in group)
                for i in range(len(group[0]["grades"]))
            ],
            "complete_sessions": sum(
                all(rows[f"s{s}.{t}.{arm}"]["passed"] for t in (1, 2))
                for s in range(1, 5)
            ),
            **{
                k: sum(bool(r.get(k)) for r in group)
                for k in (
                    "passed",
                    "delivered",
                    "scan",
                    "followup",
                    "replanned",
                    "reopen",
                )
            },
        }
    return {
        "candidate": revision,
        "build": plan["build"],
        "freeze": plan["freeze"],
        "scores": scores,
        "turns": rows,
        "reviews": {
            name: sha((folder / (name + ".sha256")).read_bytes())
            for name in ("masked", "quality", "review")
        },
    }


def main(roots):
    require(build_digest() == BUILD, "Tutor version")
    all_calls, seen, trials, batches = [], set(), {}, {}
    for root, revision in zip(roots, (FIRST, ABORTED, FINAL), strict=True):
        if revision == FIRST:
            probe = journal(root / "probe", seen)
            batches["development"] = summary(list(probe.values()))
            all_calls.extend(probe.values())
        calls = journal(
            root / "trial", seen, rejected="s1.1.N.2" if revision == ABORTED else None
        )
        all_calls.extend(calls.values())
        batches[root.name] = summary(list(calls.values()))
        if revision == ABORTED:
            require(set(calls) == {"s1.1.N.1", "s1.1.B.1", "s1.1.B.2"}, "stopped")
            plan = load(root / "trial/plan")
            require(
                plan["git"] == revision
                and (plan["build"], plan["freeze"]) == FREEZES[revision],
                "failed revision",
            )
            batches[root.name].update(
                rejected=1,
                assigned=32,
                delivered_results=len(list((root / "trial").glob("*.result"))),
            )
            continue
        trials[root.name] = compare(root, revision, calls)
        for name in ("preview", "web") if revision == FINAL else ("web",):
            web = root / name
            expected = PREVIEW if name == "preview" else revision
            require(expected in (web / "plan").read_text(), "web candidate")
            paid = journal(web, seen)
            all_calls.extend(paid.values())
            batches[root.name + "-" + name] = summary(list(paid.values())) | {
                "interaction": load(web / "interaction.json"),
                "restored": load(web / "restored.json"),
                "seek": load(web / "replay.json"),
            }
            if revision == FINAL:
                observed = [
                    json.loads(line)
                    for line in (web / "observations.jsonl").read_text().splitlines()
                ]
                require(
                    [x["ordinal"] for x in observed] == [1, 2]
                    and sum(x["calls"] for x in observed) == len(paid),
                    "browser steps",
                )
                batches[root.name + "-" + name]["turns"] = observed
    return {
        "baseline": BASE,
        "model": MODEL,
        "unique_attempts": len(seen),
        "rejected": 1,
        "known": summary(all_calls),
        "batches": batches,
        "trials": trials,
    }


if __name__ == "__main__":
    print(json.dumps(main(list(map(Path, sys.argv[1:]))), indent=2, sort_keys=True))
