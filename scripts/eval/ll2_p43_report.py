"""Offline reconciliation of P4.3. Private course files and receipts stay local."""

import hashlib
import json
import re
import sys
from collections import defaultdict
from itertools import pairwise
from pathlib import Path
from statistics import median

from lecturelens_real_eval.tutor.flash_ledger import build_digest
from lecturelens_real_eval.tutor.flash_provider import MODEL
from ll2_harness_report import load, require, sha, subtitles
from ll2_p32_report import assignments
from ll2_p33_report import check_sources, summary
from ll2_p42_report import journal, verify_scan

BASE = "c014850e632073aeb5f43d49ba35d869d5db332e"
PREVIEW = "df66cb9fa715d805951c5c5419a533f58690c110"
SECOND = "de3c9eb75cb24357f6c540bc717e1a8afd3ccb7c"
CANDIDATE = "0153b9b69ece13961d59e6c5eb26496fc6bbcafe"
BUILD = "ec787601871cccb0c311b76743f0da6cacc9d900ee1bc5218b1edac8335d7aa8"
FREEZE = "dd38f9c8bc8c20d3f302e397d717cd60cc933501e6ddc2b8fdacbe950e78aaf9"


def manifests(folder, *, freeze=FREEZE):
    require(sha((folder / "freeze.sha256").read_bytes()) == freeze, "freeze")
    digests = {}
    for name in ("freeze", "materials", "frozen", "masked", "quality", "review"):
        manifest = folder / (name + ".sha256")
        digests[name] = sha(manifest.read_bytes())
        for line in manifest.read_text().splitlines():
            expected, rel = line.split(maxsplit=1)
            path = (folder / rel).resolve()
            require(
                path.is_relative_to(folder.resolve())
                or (name == "masked" and path == folder.resolve().parent / "key.json"),
                "scope",
            )
            # Full-length originals may individually exceed available RAM.
            with path.open("rb") as stream:
                require(
                    hashlib.file_digest(stream, "sha256").hexdigest() == expected, rel
                )
    return digests


def verify_frames(folder, course, result, addresses):
    # Bind observed and cited addresses to the actual trial JPEGs, including
    # frames decoded on demand outside the independent reference grid.
    identities = {}
    for ms in result["observed"]:
        parent = (
            folder
            if ms % 9000 == (3000 if course == "lesson1" else 6000)
            else folder / course
        )
        jpeg = (parent / "images" / f"{ms}.jpg").read_bytes()
        identities[sha(f"tutor-frame-v1\n1\n1\n1\n{ms}\n{sha(jpeg)}".encode())] = ms
    require(
        set(result["selected"]) - addresses.keys() == identities.keys(),
        "frame identity",
    )
    require(
        result.get("frame_times", {}).items() <= identities.items(), "frame citation"
    )


def compare(root, calls, *, candidate=CANDIDATE, build=BUILD, freeze=FREEZE):
    folder, trial = root / "holdout", root / "trial"
    plan = load(trial / "plan")
    require(
        (plan["baseline"], plan["git"], plan["build"], plan["freeze"])
        == (BASE, candidate, build, freeze),
        "candidate",
    )
    tasks, key = assignments(folder), load(root / "key.json")
    answers, support, quality, sources = (
        load(folder / (name + ".json"))
        for name in ("anonymized", "support", "quality", "sources")
    )
    arms = "NBDR"
    require(
        set(answers)
        == set(support)
        == set(tasks)
        == {f"s{s}.{t}" for s in range(1, 5) for t in (1, 2)},
        "turns",
    )
    require(
        set(key) == set(quality) == {f"{item}.{a}" for item in tasks for a in "WXYZ"},
        "assignments",
    )
    require(set(sources) == {k for k, v in key.items() if v in "NB"}, "sources")
    require(
        {p.stem for p in trial.glob("*.result")}
        == {f"{i}.{a}" for i in tasks for a in arms},
        "delivery",
    )
    past, rows, used = defaultdict(list), {}, set()
    for item, (course, task) in tasks.items():
        require(
            task["auto"]
            and task["investigate"]
            and not task["frames"]
            and task["reference"],
            "no pins",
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
        require({key[item + "." + alias] for alias in "WXYZ"} == set(arms), "mask")
        for alias in "WXYZ":
            k = item + "." + alias
            arm = key[k]
            require(arm == key[item[:2] + ".1." + alias], "session")
            name = item + "." + arm
            result = load(trial / (name + ".result"))
            trace = result["calls"]
            require(
                trace == [f"{name}.{i + 1}" for i in range(len(trace))]
                and 1 <= len(trace) <= (3 if arm in "NB" else 1),
                "calls",
            )
            require(
                all(calls[x]["end"] <= calls[y]["started"] for x, y in pairwise(trace)),
                "order",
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
            observed = result["observed"]
            tools = result["tools"]
            if arm in "NB":
                verify_frames(folder, course, result, addresses)
                check_sources(
                    support[item][alias], result, {"frames": observed}, addresses
                )
                require(
                    observed == [ms for obs in tools for ms in obs.get("times", [])],
                    "selected frames",
                )
                for scan in result.get("scans", []):
                    verify_scan(folder, course, scan, observed[:2])
            else:
                require(observed == (task["reference"] if arm == "R" else []), "direct")
                require(
                    result.get("answer")
                    == load(trial / (trace[0] + ".receipt"))["raw_content"],
                    "answer",
                )
            grades = quality[k] + sources.get(k, [])
            require(
                len(grades) == (4 if arm in "NB" else 2)
                and all(x in (0, 1, 2) for x in grades),
                "grades",
            )
            require(answer or grades[:2] == [0, 0], "non-delivery")
            rows[name] = {
                "grades": grades,
                "delivered": bool(answer),
                "passed": grades[:2] == [2, 2],
                "calls": len(trace),
                "seconds": round(sum(calls[x]["seconds"] for x in trace), 3),
                "frames": len(observed),
                "cited_frames": len(result.get("frame_times", {}))
                if arm in "NB"
                else None,
                "first_prompt_tokens": calls[trace[0]]["usage"]["prompt_tokens"],
                "actions": [
                    o.get("exact") or ("reopen" if o.get("reopened") else o["tool"])
                    for o in tools
                ],
                "outcome": result["outcome"],
            }
            if not answer:
                rows[name]["failure"] = result.get("failure", result["outcome"])
    require(used == set(calls), "coverage")
    scores = {}
    for arm in arms:
        group = [rows[item + "." + arm] for item in tasks]
        scores[arm] = summary(
            [r for name, r in calls.items() if name.split(".")[2] == arm]
        ) | {
            "turn_median_s": round(median(row["seconds"] for row in group), 3),
            "all_four": sum(r["grades"] == [2, 2, 2, 2] for r in group)
            if arm in "NB"
            else None,
            "full_scores": [
                col.count(2) for col in zip(*(r["grades"] for r in group), strict=True)
            ],
            "delivered": sum(r["delivered"] for r in group),
            "passed": sum(r["passed"] for r in group),
            "complete_sessions": sum(
                all(rows[f"s{s}.{t}.{arm}"]["passed"] for t in (1, 2))
                for s in range(1, 5)
            ),
        }
    return {"scores": scores, "turns": rows}


def main(root):
    require(build_digest() == BUILD, "tutor build")
    hashes = manifests(root / "holdout")
    seen, all_calls, batches = set(), [], {}
    for name in ("ablation", "development", "preview", "v2/web", "web", "trial"):
        calls = journal(root / name, seen)
        all_calls.extend(calls.values())
        batches[name] = summary(list(calls.values()))
        if name in {"ablation", "development", "trial"}:
            plan = load(root / name / "plan")
            batches[name].update(
                revision=plan["git"], build=plan["build"], limit=plan["cap"]
            )
        if name == "trial":
            trial = compare(root, calls)
        if name in {"web", "preview", "v2/web"}:
            web = root / name
            revision = {"web": CANDIDATE, "preview": PREVIEW, "v2/web": SECOND}[name]
            require(revision in (web / "plan").read_text(), "web candidate")
            observed = [
                json.loads(line)
                for line in (web / "observations.jsonl").read_text().splitlines()
            ]
            require(
                [x["ordinal"] for x in observed] == [1, 2]
                and sum(x["calls"] for x in observed) == len(calls),
                "web calls",
            )
            batches[name].update(
                turns=observed,
                revision=revision,
                interaction=load(web / "interaction.json"),
                restored=load(web / "restored.json"),
                seek=load(web / "replay.json"),
            )
    return dict(
        baseline=BASE,
        candidate=CANDIDATE,
        build=BUILD,
        model=MODEL,
        manifests=hashes,
        unique_attempts=len(seen),
        known=summary(all_calls),
        batches=batches,
        **trial,
    )


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), sort_keys=True, indent=2))
