"""Audit P5 receipts, matched inputs and anonymized marks locally, without inference."""

import base64
import json
import re
import subprocess
import sys
from pathlib import Path
from statistics import median

from lecturelens_real_eval.tutor.flash_ledger import build_digest
from lecturelens_real_eval.tutor.flash_provider import RATES
from ll2_harness_report import load, require, sha, subtitles
from ll2_p33_report import summary
from ll2_p42_report import journal
from ll2_p44_report import BUILD as BASE_BUILD
from ll2_p44_report import FREEZE as HISTORY
from ll2_p44_report import manifest, plain

BASE = "90d0572b859754d5569522efd8efe74ac935a288"
FIRST = "f689d3a4f5e0a5c8711edcdf123a0b8daa90a6fa"
FIRST_BUILD = "fe3c5bee218ab8f6869eff34f88ed3605cde69cbc52ac6667425094c72d979bb"
FINAL = "3d7de37c152e3a9ece9e9c340e045b7cd2253266"
BUILD = "20d21f2319ead093427e2ecc9dbd3da4d6892f2dfd94ba8d011aefc177a71f2c"
FREEZE = "907cd7e1e6b979bc5106c52d0085877e477ad4aa661b8c38aad66bddedc8b630"
HARNESS = "4b3c6e216af15be0b703193fa2517751353b2a6c63fd5389d43d14604720111c"
MASK = "d9e8310062d170140755165280d59f4b9358de6b1bd43f5cccd7fe1861f17699"
PARTIAL = "f9e88f61edd2dc554171caed555762154b2a9ccf42721962ff0594b01aeec6c2"


def receipts(root):
    seen, calls, batches = set(), {}, {}
    pilot = sha(
        b"".join(
            p.read_bytes()
            for p in sorted((root.parent / "p44/trial").glob("*.request"))
        )
    )
    for name, commit, build, freeze in [
        ("pilot", BASE, BASE_BUILD, pilot),
        ("history", FIRST, FIRST_BUILD, HISTORY),
        ("regression", FINAL, BUILD, HISTORY),
        ("trial", FINAL, BUILD, FREEZE),
        ("web", FINAL, BUILD, None),
    ]:
        path = root / name
        rows = journal(path, seen)
        if name == "web":
            require(commit in (path / "plan").read_text(), "browser candidate")
        else:
            p = load(path / "plan")
            require(
                (p["git"], p["build"], p["freeze"], p["baseline"])
                == (commit, build, freeze, BASE),
                name,
            )
            require(set(rows) == {f.stem for f in path.glob("*.wire")}, "wire coverage")
            for label in rows:
                data = (path / (label + ".wire")).read_bytes()
                sent = load(path / (label + ".intent"))
                payload = json.loads(data)
                require(
                    sha(data) == sent["sha"]
                    and payload.get("tools") == sent["tools"]
                    and payload.get("reasoning_effort") == sent["effort"]
                    and (payload["thinking"]["type"] == "enabled") == sent["reason"],
                    "wire",
                )
        calls.update({"p5/" + name + "/" + k: v for k, v in rows.items()})
        batches[name] = summary(list(rows.values()))
    # Historical calls were paid and counted in P4.4.
    active = 0
    events = [
        event for r in calls.values() for event in [(r["started"], 1), (r["end"], -1)]
    ]
    for _, delta in sorted(events):
        active += delta
        require(0 <= active <= 3, "combined Flash concurrency")
    billed = summary(list(calls.values()))
    reused = journal(root.parent / "p44/trial", seen)
    calls.update({"p44/trial/" + k: v for k, v in reused.items()})
    return calls, batches, billed


def matched(root, group, item, result):
    pack = root / group
    body = load(root.parent / (result["calls"][-1] + ".wire"))
    messages = body["messages"]
    if group.startswith("A"):
        messages = messages[-1:]
    lines = []
    images = set()
    for message in messages:
        lines.append(message["role"])
        value = message["content"]
        if isinstance(value, str):
            lines.append(value)
            continue
        for i, part in enumerate(value):
            if part["type"] == "text":
                lines.append(part["text"])
                continue
            name = f"{item}.{i}.jpg"
            if name in images:
                name = f"{item}.next.{i}.jpg"
            images.add(name)
            require(
                (pack / name).read_bytes()
                == base64.b64decode(
                    part["image_url"]["url"].split(",")[1], validate=True
                ),
                "matched image",
            )
            lines.append(name)
    require(
        (pack / (item + ".txt")).read_text() == "\n".join(lines)
        and {f.name for f in pack.glob(item + ".*.jpg")} == images,
        "matched teacher input",
    )
    answer = (pack / (item + ".answer")).read_text().strip()
    require(answer, "empty teacher answer")
    return {"outcome": "direct", "answer": answer}


def audit_frames(folder, course, result, frames):
    srt = folder / (course + ".srt")
    indices = [
        int(p.splitlines()[0])
        for p in re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip())
        if len(p.strip().splitlines()) >= 3
    ]
    locations = dict(
        zip((r["evidence_id"] for r in subtitles(srt)), indices, strict=True)
    )
    images = {}
    for ms in result["observed"]:
        frames.add((course, ms))
        jpeg = (folder / course / "images" / f"{ms}.jpg").read_bytes()
        images[sha(f"tutor-frame-v1\n1\n1\n1\n{ms}\n{sha(jpeg)}".encode())] = ms
    require(
        set(result["selected"]) - locations.keys() == images.keys()
        and result.get("frame_times", {}).items() <= images.items(),
        "observed images",
    )
    require(
        result["observed"]
        == [t for tool in result["tools"] for t in tool.get("times", [])],
        "tool history",
    )
    return locations


def check_pixels(folder, course, ms):
    jpeg = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-v",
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
    require(
        jpeg == (folder / course / "images" / f"{ms}.jpg").read_bytes(), "video decode"
    )


def rating(mark):
    require(
        len(mark) == 2 and all(type(v) is int and v in range(3) for v in mark), "mark"
    )
    return mark


def summarize(rows, records):
    passed = {k for k, x in rows.items() if x["quality"] == [2, 2]}
    counts = {
        "assigned": len(rows),
        "delivered": sum(v["delivered"] for v in rows.values()),
        "facts": sum(v["quality"][0] == 2 for v in rows.values()),
        "teaching": sum(v["quality"][1] == 2 for v in rows.values()),
        "both": len(passed),
        "paired": sum(k.endswith(".1") and k[:-1] + "2" in passed for k in passed),
    }
    if all("evidence" in v for v in rows.values()):
        counts.update(
            selection=sum(v["evidence"][0] == 2 for v in rows.values()),
            both_with_full_selection=sum(rows[k]["evidence"][0] == 2 for k in passed),
            citation=sum(v["evidence"][1] == 2 for v in rows.values()),
            all_four=sum(rows[k]["evidence"] == [2, 2] for k in passed),
        )
    if records:
        stats = summary(records)
        stats.update(
            no_cache_nano_usd=stats["prompt_tokens"] * RATES["prompt_cache_miss_tokens"]
            + stats["completion_tokens"] * RATES["completion_tokens"],
            median_turn_seconds=round(median(v["seconds"] for v in rows.values()), 4),
            longest_turn_seconds=max(v["seconds"] for v in rows.values()),
            thinking_calls=sum(v["thinking"] for v in rows.values()),
            reasoning_tokens=sum(v["reasoning_tokens"] for v in rows.values()),
        )
        counts["usage"] = stats
    if all("kind" in v for v in rows.values()):
        counts["both_by_group"] = {
            "first": sum(k.endswith(".1") for k in passed),
            "follow_up": sum(k.endswith(".2") for k in passed),
            "simple": sum(rows[k]["kind"] == "simple" for k in passed),
            "complex": sum(rows[k]["kind"] == "complex" for k in passed),
            "courses": [
                sum(k[1] in pair for k in passed) for pair in ("12", "34", "56", "78")
            ],
        }
    return dict(**counts, turns=rows)


def timing(root, calls, result, records):
    group = [calls[k] for k in result["calls"]]
    records.extend(group)
    return {
        "calls": len(group),
        "reasoning_tokens": sum(
            load(root.parent / (k + ".raw"))["usage"]
            .get("completion_tokens_details", {})
            .get("reasoning_tokens", 0)
            for k in result["calls"]
        ),
        "seconds": round(sum(r["seconds"] for r in group), 3),
        "thinking": sum(
            load(root.parent / (k + ".intent"))["reason"] for k in result["calls"]
        ),
    }


def pilot(root, calls):
    key = load(root / "pilotkey.json")
    marks = load(root / "graded/quality.json")
    require(
        set(key) == set(marks) and len(key) == len(set(key.values())) == 16, "pilot"
    )
    output = {}
    for arm in "LH":
        rows, records = {}, []
        for alias, label in key.items():
            if not label.endswith(arm):
                continue
            item = label[:-2]
            x = load(root / "pilot" / (label + ".result"))
            body = load(root.parent / (x["calls"][0] + ".wire"))
            require(
                body.get("reasoning_effort") == {"H": "high", "L": "low"}[arm]
                and body["thinking"]["type"] == "enabled",
                "effort",
            )
            original = load(root.parent / "p44/trial" / (item + ".request"))
            for field in ["temperature", "thinking", "reasoning_effort", "max_tokens"]:
                original.pop(field, None)
                body.pop(field, None)
            require(
                body == original
                and plain(x) == load(root / "graded/answers.json")[alias]["answer"],
                "pilot match",
            )
            rows[item] = dict(
                delivered=bool(plain(x)),
                quality=rating(marks[alias]),
                **timing(root, calls, x, records),
            )
        output[arm] = summarize(rows, records)
    require(all(v["assigned"] == 8 for v in output.values()), "pilot coverage")
    return output


def compare(root, calls, frames, history=False):
    folder = root / ("archive/holdout" if history else "holdout")
    cases = load(folder / "cases.json")
    rubric = load(folder / "rubric.json")
    arms = "BFN" if history else "BNDLRAV"
    results = {a: {} for a in arms}
    records = {a: [] for a in arms}
    used = set()
    require(
        len(cases) == (4 if history else 8)
        and all(len(c["turns"]) == 2 for c in cases),
        "trial coverage",
    )
    for i, case in enumerate(cases):
        part = str(1 + i * 2 // len(cases))
        pack = root / ("J" + part)
        key = load(root / ("key" + part + ".json"))
        grades = load(pack / ("history.json" if history else "quality.json"))
        prior = {}
        for n, turn in enumerate(case["turns"], 1):
            item = f"{case['id']}.{n}"
            tag = ("h" + item[1:]) if history else item
            course = case["course"]
            if not history:
                frames.update((course, t) for t in turn["reference"])
            blind = load(pack / (tag + ".json"))
            criteria = rubric["cases"][i]["turns"][n - 1] if history else rubric[item]
            require(
                blind["question"] == turn["q"] and blind["rubric"] == criteria, "rubric"
            )
            labels = {key[tag + "." + a]: a for a in blind["answers"]}
            require(
                set(labels) == set(arms) and len(blind["answers"]) == len(arms),
                "assignment",
            )
            current = {}
            duplicates = {}
            for arm in arms:
                alias = labels[arm]
                label = tag + "." + alias
                if arm in "AV":
                    x = matched(
                        root, arm + part, item, current["N" if arm == "A" else "R"]
                    )
                else:
                    batch = (
                        ("history" if arm == "F" else "regression")
                        if history
                        else "trial"
                    )
                    x = load(
                        root
                        / batch
                        / (item + "." + ("N" if arm == "F" else arm) + ".result")
                    )
                    used.update(x["calls"])
                current[arm] = x
                answer = plain(x)
                past = prior.get({"A": "N", "V": "R"}.get(arm, arm), [])
                require(
                    blind["answers"][alias] == {"past": past, "answer": answer},
                    "blind copy",
                )
                mark = rating(grades[label])
                same = json.dumps(blind["answers"][alias], sort_keys=True)
                require(
                    duplicates.setdefault(same, mark) == mark,
                    "inconsistent identical answers",
                )
                require(answer or mark == [0, 0], "nondelivery")
                row = {
                    "delivered": bool(answer),
                    "outcome": x["outcome"],
                    "quality": mark,
                }
                if "failure" in x:
                    require(
                        x["failure"]
                        in {"TUTOR_PROTOCOL_FAILURE", "TUTOR_CITATION_MISMATCH"},
                        "failure",
                    )
                    row["failure"] = x["failure"]
                if not history:
                    row["kind"] = turn["kind"]
                if arm not in "AV":
                    row.update(timing(root, calls, x, records[arm]))
                    row["images"] = len(x["observed"])
                if not history and arm != "R" and arm not in "AV":
                    ids = audit_frames(folder, course, x, frames)
                    if arm in "BN":
                        source = load(pack / (item + ".support"))[alias]
                        addresses = {
                            **ids,
                            **{
                                k: "frame" + str(t)
                                for k, t in x.get("frame_times", {}).items()
                            },
                        }
                        cited = re.sub(
                            r"\[([a-f0-9]{64})\]",
                            lambda m, addresses=addresses: (
                                "[" + str(addresses[m[1]]) + "]"
                            ),
                            x.get("answer", ""),
                        )
                        require(
                            source
                            == {
                                "course": course,
                                "available_srt": [
                                    ids[k] for k in x["selected"] if k in ids
                                ],
                                "observed": x["observed"],
                                "answer": cited,
                                "missing": x.get("missing", []),
                            },
                            "evidence pack",
                        )
                        row["evidence"] = rating(load(pack / "evidence.json")[label])
                        require(answer or row["evidence"][1] == 0, "absent citation")
                results[arm][item] = row
            if not history:
                # The last request can be an unsuccessful action. An identical user
                # message does not imply an identical tool list or generation mode.
                target = current["N"]
                original = load(root.parent / (target["calls"][-1] + ".wire"))
                for a in "BDL":
                    control = current[a]
                    body = load(root.parent / (control["calls"][-1] + ".wire"))
                    results[a][item]["same_as_adaptive"] = {
                        "frames": target["observed"] == control["observed"],
                        "user": original["messages"][-1] == body["messages"][-1],
                        "request": target["calls"][-1] == control["calls"][-1],
                    }
            if n == 1:
                for a, x in current.items():
                    value = (
                        x["answer"]
                        if x["outcome"] == "insufficient_evidence"
                        else plain(x)
                    )
                    if value:
                        prior[a] = [[turn["q"], value]]
    names = ["history", "regression"] if history else ["trial"]
    require(
        all(
            k in used for k in calls if k.split("/")[1] in names and k.startswith("p5/")
        ),
        "orphan call",
    )
    return {a: summarize(results[a], records[a]) for a in arms}


def browser(web):
    rows = [
        json.loads(x) for x in (web / "observations.jsonl").read_text().splitlines()
    ]
    require(
        len(rows) == 2
        and all(
            x["status"] == "completed"
            and x["outcome"] == "answered"
            and x["calls"] == 2
            and len(x["observed"]) == 3
            for x in rows
        ),
        "browser DB",
    )
    routes = [
        x["route"]
        for x in sorted(map(load, web.glob("*.receipt")), key=lambda x: x["at"])
    ]
    require(routes == ["disabled"] * 3 + ["enabled"], "browser routing")
    require(
        (web / "follow.txt").read_bytes() == (web / "restored.txt").read_bytes()
        and load(web / "preview.json") == [0, 0]
        and load(web / "seek.json") == 235.243,
        "preview/seek",
    )
    require(
        (web / "startup").read_text().strip().endswith("[]")
        and not (web / "errs").exists(),
        "cleanup",
    )
    events = (web / "network").read_text().splitlines()
    times = []
    for line in events:
        t, status, method, path = line.split()
        if times and path == "/api/me":
            break
        if path.endswith("/investigation-turns") and status == "200":
            times.append([int(t)])
        if times and method == "GET" and re.search(r"/tutor/sessions/[^/]+$", path):
            times[-1].append(int(t))
    require(len(times) == 2 and all(len(v) > 1 for v in times), "polls")
    return {
        "routes": routes,
        "observed": [x["observed"] for x in rows],
        "poll_intervals_ms": [v[-1] - v[0] for v in times],
    }


def main(root):
    require(
        build_digest() == BUILD
        and manifest(root, "harness") == HARNESS
        and sha((root / "mask.py").read_bytes()) == MASK,
        "identity",
    )
    require(
        sha((root / "archive/holdout/materials.sha256").read_bytes())
        == sha((root.parent / "p44/holdout/materials.sha256").read_bytes()),
        "archive identity",
    )
    for path, expected in [
        (root / "holdout", FREEZE),
        (root / "archive/holdout", HISTORY),
    ]:
        require(manifest(path, "freeze") == expected, "freeze")
        # Historical videos are symlinks to the frozen P4.4 originals.
        manifest(path, "frozen")
        manifest(
            root.parent / "p44/holdout" if expected == HISTORY else path, "materials"
        )
    calls, batches, total = receipts(root)
    # The three saved answers must survive the platform interruption unmodified.
    partial = (root / "partial.sha256").read_bytes()
    require(
        sha(partial) == PARTIAL
        and (root / "V2/output.sha256").read_bytes().startswith(partial),
        "resumed teacher output",
    )
    hashes = {"pilot": manifest(root / "graded", "quality")}
    for name in ["A1", "A2", "V1", "V2", "J1", "J2"]:
        pack = root / name
        if not name.startswith("J"):
            require(
                len(list(pack.glob("*.answer"))) == 8
                and len((pack / "output.sha256").read_text().splitlines()) == 8,
                "teacher coverage",
            )
        files = (
            ["input", "output"]
            if not name.startswith("J")
            else ["input", "quality", "evidence", "history"]
        )
        hashes[name] = {k: manifest(pack, k) for k in files}
        if name.startswith("J"):
            for label, count in [("quality", 56), ("evidence", 16), ("history", 12)]:
                require(len(load(pack / (label + ".json"))) == count, "graded count")
            for p in [*pack.glob("*.jpg"), *pack.glob("*.srt")]:
                path = root / "holdout" / p.name
                if p.suffix == ".jpg":
                    course, ms = p.name.split("-")
                    path = root / "holdout" / course / "images" / ms
                require(path.read_bytes() == p.read_bytes(), "judge material")
    frames = set()
    trial = compare(root, calls, frames)
    for course, ms in sorted(frames):
        check_pixels(root / "holdout", course, ms)
    return {
        "baseline": BASE,
        "first": FIRST,
        "candidate": FINAL,
        "build": BUILD,
        "freeze": FREEZE,
        "manifests": hashes,
        "new_flash_usage": total,
        "batches": batches,
        "pilot": pilot(root, calls),
        "history": compare(root, calls, frames, True),
        "trial": trial,
        "decoded": len(frames),
        "browser": browser(root / "web"),
    }


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]).resolve()), indent=2, sort_keys=True))
