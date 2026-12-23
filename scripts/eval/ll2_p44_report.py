"""Reconcile P4.4 locally. Never send a request or print private answers."""

import base64
import json
import re
import sys
from itertools import pairwise
from pathlib import Path
from statistics import median

from lecturelens_real_eval.tutor.flash_ledger import build_digest
from ll2_harness_report import load, require, sha, subtitles
from ll2_p32_report import assignments
from ll2_p33_report import check_sources, summary
from ll2_p42_report import journal, verify_scan
from ll2_p43_report import manifests, verify_frames
from ll2_p43b_report import BUILD as BASE_BUILD
from ll2_p43b_report import FREEZE as PREVIOUS
from ll2_p43b_report import decode

BASE = "7fcf595bff9d53855c70ae2511d7c7764fbf5a51"
CANDIDATE = "e17a675a3c7238b62c25c52e58e77bc117fb5a7c"
BUILD = "3adae97d707718fc02a1967b3bfaa629eae51930d8a3889de78789ce2bec5349"
FREEZE = "763c2cbb049fd728a1d837a0bb4fa72bfdcb94455ee741042813be0e4943fd4f"
HARNESS = "db2de52efdc10a1050da3eb6771a8e538f6222c85afbca6547905da0047e25c8"
MASK = "881d346b32ad25f8c29ce5ca021b178e6dfa851e77c2dd6b315291ca6fd5733a"


def manifest(directory, name):
    path = directory / (name + ".sha256")
    for line in path.read_text().splitlines():
        expected, rel = line.split(maxsplit=1)
        p = (directory / rel).resolve()
        require(
            p.is_relative_to(directory.resolve()) and sha(p.read_bytes()) == expected,
            name,
        )
    return sha(path.read_bytes())


def plain(result):
    if result["outcome"] not in ("direct", "answered", "socratic_prompt"):
        return None
    answer = re.sub(r"\[[a-f0-9]{64}\]", "", result["answer"]).strip()
    if result.get("missing"):
        answer += "（缺证：" + " ".join(result["missing"]) + "）"
    return answer


def matched(root, item, course, task):
    # Reconstruct the comparator's input from the actual direct request,
    # including the preceding Flash answer and image on follow-ups.
    pack = root / ("compare" + course[-1])
    batch = root / "trial"
    data = (batch / (item + ".request")).read_bytes()
    require(sha(data) == load(batch / (item + ".R.1.intent"))["sha"], "reference wire")
    messages = json.loads(data)["messages"]
    first = item[:2] + ".1"
    history = ""
    if item != first:
        prior = load(batch / (first + ".request"))["messages"]
        history = load(batch / (first + ".R.result"))["answer"]
        require(
            messages[:-1] == prior + [{"role": "assistant", "content": history}],
            "fixed history",
        )
        history = "上轮固定回答\n" + history + "\n"
    else:
        require(len(messages) == 1, "new session")
    label, image, text = messages[-1]["content"]
    (ms,) = task["reference"]
    jpeg = (pack / (item + ".jpg")).read_bytes()
    require(
        jpeg
        == (root / "holdout/images" / f"{ms}.jpg").read_bytes()
        == base64.b64decode(image["image_url"]["url"].split(",")[1], validate=True),
        "matched pixels",
    )
    transcript = "课程原文：\n" + "\n".join(
        r["text"] for r in subtitles(root / "holdout" / (course + ".srt"))
    )
    require(
        (pack / "lecture.txt").read_text() == transcript
        and label["text"] == f"frame_ms={ms}"
        and (pack / (item + ".txt")).read_text()
        == history + label["text"] + "\n" + task["q"]
        and text["text"] == (transcript + "\n\n" if item == first else "") + task["q"],
        "matched words",
    )
    return (pack / (item + ".answer")).read_text().strip()


def evidence(folder, course, result, frames):
    srt = folder / (course + ".srt")
    labels = [
        int(c.splitlines()[0])
        for c in re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip())
        if len(c.strip().splitlines()) >= 3
    ]
    addresses = dict(
        zip((r["evidence_id"] for r in subtitles(srt)), labels, strict=True)
    )
    verify_frames(folder, course, result, addresses)
    observed = result["observed"]
    require(
        len(set(observed)) == len(observed) <= 3
        and observed == [ms for o in result["tools"] for ms in o.get("times", [])],
        "observations",
    )
    for scan in result["scans"]:
        verify_scan(folder, course, scan, observed[:2])
        frames.update((course, t) for t in scan["times"])
    return addresses


def old_pictures(old):
    actual = old["observed"]
    if not old["scans"]:
        return dict.fromkeys("GFJK", sorted(actual))
    proposed = old["scans"][0]["anchors"]
    return {
        "G": sorted(actual),
        "F": sorted(proposed),
        "J": sorted({actual[0], proposed[-1], *actual[2:]}),
        "K": sorted([*actual[:2], *proposed[1:-1]]),
    }


def compare(root, calls, historical=False):
    batch = root / ("history" if historical else "trial")
    folder = root / "archive/holdout" if historical else root / "holdout"
    marks = root / "known" if historical else folder
    plan = load(batch / "plan")
    require(
        (plan["git"], plan["baseline"], plan["build"], plan["freeze"])
        == (CANDIDATE, BASE, BUILD, PREVIOUS if historical else FREEZE),
        "candidate",
    )
    arms = "NGFJK" if historical else "NBDRXYA"
    tasks = assignments(folder)
    require(set(tasks) == {f"s{i}.{j}" for i in range(1, 5) for j in (1, 2)}, "turns")
    results = {p.stem: load(p) for p in batch.glob("*.result")}
    require(
        set(results) == {i + "." + a for i in tasks for a in arms if a != "A"},
        "deliveries",
    )
    marks_by_name = load(marks / "quality.json")
    if historical:
        aliases = load(root / "oldkey.json")
        require(
            set(aliases) == set(results)
            and set(aliases.values()) == set(marks_by_name),
            "history mask",
        )
        packets = load(marks / "anonymous.json")
        sources = {}
    else:
        key = load(root / "key.json")
        aliases = {k[:-1] + v: k for k, v in key.items()}
        packets = load(folder / "anonymized.json")
        support = load(folder / "support.json")
        sources = load(folder / "sources.json")
        require(
            set(key)
            == set(marks_by_name)
            == {f"{i}.{a}" for i in tasks for a in "ABCDEFG"}
            and set(sources) == {k for k, v in key.items() if v in "NB"},
            "mask",
        )
    used = set()
    frames = set()
    rows = {}
    for item, (course, task) in tasks.items():
        require(
            task["investigate"] and task["auto"] and not task["frames"], "automatic"
        )
        first = item[:2] + ".1."
        if historical:
            prior = root.parent / "p43b/trial"
            pics = old_pictures(load(prior / (item + ".N.result")))
        else:
            answer = matched(root, item, course, task)
            results[item + ".A"] = {
                "outcome": "direct",
                "answer": answer,
                "observed": task["reference"],
                "calls": [],
            }
            pics = {
                "D": [],
                "R": task["reference"],
                "A": task["reference"],
                "X": results[item + ".N"]["observed"],
                "Y": results[item + ".N"]["observed"],
            }
        for arm in arms:
            name = item + "." + arm
            alias = aliases[name]
            result = results[name]
            trace = result["calls"]
            if historical:
                past = ""
                if item.endswith(".2"):
                    past = plain(
                        results[first + "N"]
                        if arm == "N"
                        else load(prior / (first + "R.result"))
                    )
                require(
                    alias.startswith(item + ".")
                    and alias == aliases[item + "." + trace[-1].split(".")[2]],
                    "reuse",
                )
            else:
                require(alias[-1] == aliases[first + arm][-1], "session mask")
                past = []
                if item.endswith(".2"):
                    source = {"A": "R", "X": "R", "Y": "N"}.get(arm, arm)
                    past = [[tasks[first[:-1]][1]["q"], plain(results[first + source])]]
            answer = plain(result)
            require(
                packets[item][alias[-1]] == {"answer": answer, "past": past},
                "presented history",
            )
            observed = result["observed"]
            frames.update((course, t) for t in observed)
            if arm in "NB":
                addresses = evidence(folder, course, result, frames)
                require(arm == "B" or not result["scans"], "exact look")
                if not historical:
                    check_sources(
                        support[item][alias[-1]],
                        result,
                        {"frames": observed},
                        addresses,
                    )
                require(
                    trace == [f"{name}.{i + 1}" for i in range(len(trace))]
                    and 1 <= len(trace) <= 3,
                    "actions",
                )
            else:
                require(observed == pics[arm], "images")
                if arm != "A":
                    require(
                        len(trace) == 1
                        and trace[0].startswith(item + ".")
                        and answer
                        == load(batch / (trace[0] + ".receipt"))["raw_content"].strip(),
                        "direct reply",
                    )
            require(
                all(calls[x]["end"] <= calls[y]["started"] for x, y in pairwise(trace)),
                "order",
            )
            used.update(trace)
            grades = marks_by_name[alias] + sources.get(alias, [])
            require(
                len(grades) == (4 if alias in sources else 2)
                and all(type(v) is int and v in (0, 1, 2) for v in grades)
                and (answer or grades[:2] == [0, 0]),
                "marks",
            )
            rows[name] = {
                "grades": grades,
                "passed": grades[:2] == [2, 2],
                "delivered": bool(answer),
                "frames": len(observed),
                "calls": len(trace) if arm != "A" else None,
                "probes": sum(len(s["times"]) for s in result.get("scans", [])),
                "seconds": round(sum(calls[x]["seconds"] for x in trace), 3)
                if trace
                else None,
                "nearest_ms": [
                    min(abs(t - ms) for t in observed) for ms in task["reference"]
                ]
                if observed
                else [],
            }
    require(used == set(calls), "coverage")
    stats = {}
    for arm in arms:
        group = [rows[i + "." + arm] for i in tasks]
        stats[arm] = {
            "passed": sum(r["passed"] for r in group),
            "delivered": sum(r["delivered"] for r in group),
            "complete_sessions": sum(
                all(rows[f"s{i}.{j}.{arm}"]["passed"] for j in (1, 2))
                for i in range(1, 5)
            ),
            "full_scores": [
                col.count(2) for col in zip(*(r["grades"] for r in group), strict=True)
            ],
            "frames": sum(r["frames"] for r in group),
            "probes": sum(r["probes"] for r in group),
        }
        if arm != "A":
            stats[arm].update(
                turn_median_s=median(r["seconds"] for r in group),
                unique_sends=summary(
                    [v for k, v in calls.items() if k.split(".")[2] == arm]
                ),
            )
    for course, t in sorted(frames):
        decode(folder, course, t)
    return {
        "turns": rows,
        "scores": stats,
        "decoded": len(frames),
        "cost": summary(list(calls.values())),
    }


def browser(web, calls):
    turns = [
        json.loads(line)
        for line in (web / "observations.jsonl").read_text().splitlines()
    ]
    interaction = load(web / "interaction.json")
    restored = load(web / "restored.json")
    seek = load(web / "replay.json")

    # The earlier answer changes its action buttons after a second turn.
    def content(path):
        return [
            s
            for s in (web / path).read_text().splitlines()
            if s not in ("单独追问这一条", "写播放笔记")
        ]

    require(
        CANDIDATE in (web / "plan").read_text()
        and (web / "startup").read_text().strip().endswith("[]"),
        "teardown",
    )
    require(
        [t["ordinal"] for t in turns] == [1, 2]
        and all(
            t["status"] == "completed" and t["outcome"] == "answered" and not t["error"]
            for t in turns
        )
        and len(calls) == sum(t["calls"] for t in turns),
        "browser delivery",
    )
    require(
        interaction == [load(web / (name + ".json")) for name in ("auto", "follow")]
        and all(x["elapsed"] > 0 and not x["overflow"] for x in interaction)
        and restored == {"count": 2, "match": [False, True], "overflow": 0}
        and content("auto.txt") == content("after.txt")
        and seek["preview"] == 0
        and seek["t"] * 1000 in turns[1]["observed"],
        "browser",
    )
    return {
        "turns": turns,
        "interaction": interaction,
        "restored_with_controls": restored,
        "seek": seek,
        "cost": summary(list(calls.values())),
    }


def main(root):
    require(build_digest() == BUILD, "tutor")
    shared = Path(__file__).resolve().parents[2] / "agent-service/src/lecturelens_agent"
    files = sorted((root / "base").glob("*.py")) + [
        shared / "study/authority.py",
        shared / "study/store.py",
        shared / "contracts.py",
    ]
    require(
        sha(b"".join(bytes.fromhex(sha(p.read_bytes())) for p in files)) == BASE_BUILD,
        "baseline",
    )
    require(
        manifest(root, "harness") == HARNESS
        and manifest(root, "known")
        == "07e28cb36cea554627dbd699d78bf8ed01a75b7e7e3115b76bb61e900756796c",
        "adapters",
    )
    hashes = manifests(root / "holdout", freeze=FREEZE)
    require(hashes["masked"] == MASK, "mask")
    hashes["historical_marks"] = manifest(root / "known", "quality")
    for i in (1, 2):
        for name in ("input", "output"):
            hashes[f"course{i}_{name}"] = manifest(root / f"compare{i}", name)
    seen = set()
    batches = [journal(root / x, seen) for x in ("history", "trial", "web")]
    require(
        all(
            max(c["end"] for c in a.values()) < min(c["started"] for c in b.values())
            for a, b in pairwise(batches)
        ),
        "batches",
    )
    old, new, web = batches
    return {
        "candidate": CANDIDATE,
        "build": BUILD,
        "baseline": BASE,
        "baseline_build": BASE_BUILD,
        "harness": HARNESS,
        "manifests": hashes,
        "flash": summary([v for b in batches for v in b.values()]),
        "platform_usage": "UNKNOWN",
        "trial": compare(root, new),
        "history": compare(root, old, True),
        "browser": browser(root / "web", web),
    }


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), sort_keys=True, indent=2))
