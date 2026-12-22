"""Offline P3.2 receipt and blind-score reconciliation. Prints no learner content."""

import itertools
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

from lecturelens_real_eval.tutor.flash_ledger import build_digest
from lecturelens_real_eval.tutor.flash_provider import MODEL, PRICE_ID, RATES, parse
from ll2_harness_report import ARMS, load, require, sha, subtitles

BATCHES = {
    # transcript set, arms, coaching arm if applicable, git prefix
    "diag": ("dev", "DRB", "", "62ac73a"),
    "coachB": ("dev", "", "B", "62ac73a"),
    "revised": ("dev", "N", "N", "2bd8179"),
    "finaldev": ("dev", "N", "N", "119a260"),
    "hold": ("blind", ARMS, "", "c50d468"),
    "newhold": ("fresh", ARMS, "", "4e9990b"),
    "screenhold": ("visual", ARMS, "", "838c9c9"),
}
FREEZES = {
    "frozen3.sha256": "ac451deae7dc6ea107c3019c553d83b1b81f969bef686633dd61e69933ee3aca",
    "frozen.sha256": "008ca8327d54c88a4d052bb0a222150f687d8d0550c400b53dfa96efe14c488c",
    "frozen2.sha256": "0cf81168196ae534871778060963eb0a1188542465772d88933fdf123048fcbb",
}
AXES = ("fact", "goal", "retrieval", "support")


def verify_manifest(path):
    for line in path.read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        target = (path.parent / name).resolve()
        require(
            target.is_relative_to(path.parent.resolve())
            and sha(target.read_bytes()) == digest,
            name,
        )


def summarize(calls):
    counts = Counter()
    for c in calls:
        u = c["usage"]
        require(
            u["prompt_tokens"]
            == u["prompt_cache_hit_tokens"] + u["prompt_cache_miss_tokens"],
            "cache",
        )
        require(
            u["total_tokens"] == u["completion_tokens"] + u["prompt_tokens"], "tokens"
        )
        counts.update({k: u[k] for k in (*RATES, "prompt_tokens")})
    return {
        "calls": len(calls),
        "median_seconds": round(median(x["seconds"] for x in calls), 3),
        **counts,
        "peak_nano_usd": sum(counts[k] * rate for k, rate in RATES.items()),
    }


def assignments(folder):
    return {
        f"{case['id']}.{i}": (case["course"], t)
        for case in load(folder / "cases.json")
        for i, t in enumerate(case["turns"], 1)
    }


def blind_scores(folder, batch, key, tasks):
    anonymous = load(folder / "anonymized.json")
    evidence = load(folder / "support.json")
    quality = load(folder / "quality.json")
    sources = load(folder / "sources.json")
    scores = load(folder / "scores.json")
    require(set(anonymous) == set(evidence) == set(tasks), "questions")
    require(
        set(key)
        == set(scores)
        == set(quality)
        == {f"{k}.{a}" for k in tasks for a in "WXYZ"},
        "aliases",
    )
    require(set(sources) == {k for k, v in key.items() if v in "BN"}, "source aliases")
    seen = defaultdict(list)
    matrix = {}
    for item, (course, turn) in tasks.items():
        case = item.split(".")[0]
        require(sorted(key[item + "." + a] for a in "WXYZ") == sorted(ARMS), item)
        srt = folder / (course + ".srt")
        cues = re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip())
        labels = [c.splitlines()[0] for c in cues if len(c.strip().splitlines()) >= 3]
        addresses = dict(
            zip((r["evidence_id"] for r in subtitles(srt)), labels, strict=True)
        )
        row = {"screen": bool(turn["frames"]), "check": turn["check"]}
        for a in "WXYZ":
            alias = item + "." + a
            arm = key[alias]
            result = load(batch / f"{item}.{arm}.result")
            answer = result.get("answer")
            if answer:
                answer = re.sub(r"\[[a-f0-9]{64}\]", "", answer).strip()
                if result.get("missing"):
                    answer += "（缺证：" + " ".join(result["missing"]) + "）"
            history = seen[case, arm]
            require(anonymous[item][a] == {"past": history, "answer": answer}, alias)
            if answer:
                history.append([turn["q"], answer])
            if arm in "BN":
                packet = evidence[item][a]
                loc = addresses | {
                    k: f"image{v}" for k, v in result.get("frame_times", {}).items()
                }
                cited = re.sub(
                    r"\[([a-f0-9]{64})\]",
                    lambda m, loc=loc: "[" + loc[m[1]] + "]",
                    result.get("answer", ""),
                )
                require(
                    packet["frames"] == turn["frames"] and packet["cited"] == cited,
                    alias,
                )
                observed = []
                for span in filter(None, packet["observed_srt"].split(",")):
                    bounds = list(map(int, span.split("-")))
                    observed.extend(range(bounds[0], bounds[-1] + 1))
                require(
                    observed
                    == [
                        int(addresses[k]) for k in result["selected"] if k in addresses
                    ],
                    alias,
                )
            raw = quality[alias] + sources.get(alias, [])
            require(all(x in (0, 1, 2) for x in raw), alias)
            strict = [int(x == 2) for x in raw] + [None] * (4 - len(raw))
            require(dict(zip(AXES, strict, strict=True)) == scores[alias], alias)
            require(answer or (raw[:2] == [0, 0] and raw[-1] == 0), alias)
            row[arm] = "".join(map(str, raw))
        matrix[item] = row
    return matrix


def run_batch(root, name, calls):
    course, arms, coach, rev = BATCHES[name]
    folder, batch = root / course, root / name
    plan = load(batch / "plan")
    require(plan["git"].startswith(rev) and plan["id"] == "P32-" + name, name)
    tasks = assignments(folder)
    expected = {f"{k}.{a}" for k in tasks for a in arms} | {
        f"coach.{i}.{a}" for i in range(1, 6) for a in coach
    }
    require(len(expected) == plan["cap"] and plan["concurrency"] == 1, name)
    for suffix in ["intent", "raw", "receipt", "result"]:
        require({p.stem for p in batch.glob("*." + suffix)} == expected, suffix)
    groups = defaultdict(list)
    outcomes, failures = {}, {}
    journal = []
    times = []
    for label in sorted(expected):
        i = load(batch / f"{label}.intent")
        receipt = load(batch / f"{label}.receipt")
        raw = (batch / f"{label}.raw").read_bytes()
        require(load(batch / f"{label}.raw")["model"] == MODEL, label)
        original = parse(raw, structured=True)
        require(
            not original.error
            and all(receipt[k] == v for k, v in vars(original).items()),
            label,
        )
        require(plan["start"] <= i["at"] < receipt["end"] <= plan["end"], label)
        times.append((i["at"], receipt["end"]))
        arm = label[-1]
        version = load(root / "diag/plan") if arm == "B" else plan
        require(
            i["id"] == label and all(i[k] == version[k] for k in ("git", "build")),
            label,
        )
        require(
            i["sha"] not in calls and original.usage["total_tokens"] <= 46000, label
        )
        calls[i["sha"]] = receipt
        groups[("coach_" if label.startswith("coach.") else "") + arm].append(receipt)
        result = load(batch / f"{label}.result")
        outcomes[label] = result["outcome"]
        if arm in "DR":
            require(
                result == {"outcome": "direct", "answer": original.raw_content}, label
            )
        if result["outcome"] == "rejected":
            code = result["failure"]
            require(
                code in {"TUTOR_CITATION_MISMATCH", "TUTOR_PROTOCOL_FAILURE"}, label
            )
            failures[label] = code
        journal.extend(
            sha((batch / f"{label}.{suffix}").read_bytes())
            for suffix in ("intent", "raw", "receipt", "result")
        )
    times.sort()
    require(all(a[1] <= b[0] for a, b in itertools.pairwise(times)), name)
    report = {k: plan[k] for k in ("git", "build", "start", "end", "cap")}
    report.update(
        last_receipt=times[-1][1],
        groups={k: summarize(v) for k, v in groups.items()},
        outcomes=outcomes,
        failures=failures,
        journal_sha256=sha("".join(journal).encode()),
    )
    if course != "dev":
        key = (
            root
            / {"hold": "key.json", "newhold": "key2.json", "screenhold": "key3.json"}[
                name
            ]
        )
        matrix = blind_scores(folder, batch, load(key), tasks)
        report["scores"] = matrix
        report["hashes"] = {
            f.name: sha(f.read_bytes())
            for f in [key, *folder.glob("*.json"), *folder.glob("*.sha256")]
        }
        for a in ARMS:
            report["groups"][a]["delivered"] = sum(
                outcomes[item + "." + a] != "rejected" for item in matrix
            )
            rows = [r[a] for r in matrix.values()]
            report["groups"][a]["strict"] = [
                col.count("2") for col in zip(*rows, strict=True)
            ]
            report["groups"][a]["both"] = sum(v.startswith("22") for v in rows)
    return report


def browser(root, calls, repeat):
    folder = root / ("finalweb" if repeat else "web")
    count = 2 if repeat else 6
    db = load(folder / f"reconciled{count}.json")
    require(
        not db["study"]
        and len(db["tutor"]) == count
        and not (folder / "halt").exists(),
        "web totals",
    )
    events = [
        json.loads(line) for line in (folder / "ledger.jsonl").read_text().splitlines()
    ]
    media = load(root / "web/reconciled6.json")["java"]
    originals = {c["sha"]: c["response_sha"] for c in media}
    require(len(media) == len(originals) == 6, "ingest")
    output = {}
    if repeat:
        # The last upload had two different ingestion requests. The replay-only
        # endpoint refused both locally. The player used the original subtitles.
        require(
            len(events) == 2
            and all(e["event"] == "miss" and e["sha"] not in originals for e in events),
            "replay misses",
        )
        output["local_media_misses"] = len(events)
        require(
            all(
                sha((folder / "base" / (k + ".response")).read_bytes()) == v
                for k, v in originals.items()
            ),
            "media",
        )
        blocked = root / "screenweb"
        attempt = load(blocked / "blocked.json")
        require(
            attempt["received"] is None
            and attempt["error"] == "TUTOR_PROTOCOL_FAILURE"
            and not list(blocked.glob("*.intent"))
            and not list(blocked.glob("*.receipt")),
            "blocked",
        )
        prior = [
            json.loads(line)
            for line in (blocked / "ledger.jsonl").read_text().splitlines()
        ]
        require(
            len(prior) == 6
            and {e["sha"] for e in prior if e["event"] == "replay"} == set(originals),
            "prior media",
        )
        output["local_media_replays"] = len(prior)
        output["monitor_blocked_before_io"] = 1
    else:
        start = {
            e["sha"]: datetime.fromisoformat(e["at"])
            for e in events
            if e["event"] == "send"
        }
        require(
            len(events) == 12
            and set(start) == set(originals)
            and [e for e in events if e["event"] == "received"] == media,
            "ingest",
        )
        for item in media:
            key = item["sha"]
            raw = (folder / (key + ".response")).read_bytes()
            require(
                item["status"] == 200
                and item["model"] == MODEL
                and sha(raw) == originals[key]
                and key not in calls,
                "java",
            )
            require(json.loads(raw)["usage"] == item["usage"], "java usage")
            calls[key] = {
                "usage": item["usage"],
                "seconds": (
                    datetime.fromisoformat(item["at"]) - start[key]
                ).total_seconds(),
            }
        output["media"] = summarize([calls[k] for k in originals])
    require(
        {p.stem for p in folder.glob("*.intent")}
        == {p.stem for p in folder.glob("*.receipt")}
        == {c["sha"] for c in db["tutor"]},
        "tutor calls",
    )
    tutor = []
    for row in db["tutor"]:
        key = row["sha"]
        receipt = load(folder / (key + ".receipt"))
        require(
            key not in calls
            and row["status"] == receipt["status"] == 200
            and not row["error"]
            and receipt["model"] == MODEL,
            "web",
        )
        require(
            float((folder / (key + ".intent")).read_text())
            < receipt["at"]
            < int((folder / "deadline").read_text()),
            "deadline",
        )
        require(
            all(receipt["usage"][k] == v for k, v in row["usage"].items()), "web usage"
        )
        call = {"usage": row["usage"], "seconds": row["sec"]}
        require(summarize([call])["peak_nano_usd"] == row["peak"], "db peak")
        calls[key] = call
        tutor.append(call)
    output["tutor"] = summarize(tutor)
    output["states"] = (folder / f"states{count}").read_text().splitlines()
    require(len(output["states"]) == count, "web turns")
    output["visible_ms"] = list(map(int, (folder / "times").read_text().splitlines()))
    require(
        len(output["visible_ms"])
        == sum(t.startswith("completed|") for t in output["states"]),
        "visible",
    )
    output["server_seconds"] = [round(t["turn"], 3) for t in db["tutor"]]
    return output


def main(root):
    require(not (root / "halt").exists(), "unknown result")
    for filename, stamp in FREEZES.items():
        require(sha((root / filename).read_bytes()) == stamp, filename)
        verify_manifest(root / filename)
    for folder in {v[0] for v in BATCHES.values()}:
        for manifest in ("freeze.sha256", "materials.sha256"):
            verify_manifest(root / folder / manifest)
    require(
        build_digest() == load(root / "screenhold/plan")["build"], "changed candidate"
    )
    calls = {}
    report = {name: run_batch(root, name, calls) for name in BATCHES}
    report["web"] = browser(root, calls, False)
    report["screenweb"] = browser(root, calls, True)
    require(
        load(root / "screenweb/blocked.json")["sha"] not in calls,
        "blocked hash was sent",
    )
    report["total"] = summarize(list(calls.values()))
    report["rates"] = PRICE_ID
    report["request_set_sha256"] = sha("\n".join(sorted(calls)).encode())
    return report


if __name__ == "__main__":
    print(
        json.dumps(
            main(Path(sys.argv[1])), ensure_ascii=False, sort_keys=True, indent=2
        )
    )
