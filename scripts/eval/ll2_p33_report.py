"""Offline P3.3 reconciliation. Private prompts, completions and marks stay on the trial host."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from lecturelens_real_eval.tutor.flash_ledger import build_digest
from lecturelens_real_eval.tutor.flash_provider import MODEL, RATES, parse
from ll2_harness_report import load, require, sha, subtitles
from ll2_p32_report import assignments, verify_manifest

CANDIDATE = "88f70ad4ef66ef2b7416bf05bbbd6d5ababc8899"
FREEZE = "995910adf2ac14793224712d7d7b625394fb363c1e84cc16bfbac8bbad13d624"
ARMS = "DRBPN"
PRO = "deepseek-v4-pro"
PRO_RATES = {
    "prompt_cache_hit_tokens": 44,
    "prompt_cache_miss_tokens": 1320,
    "completion_tokens": 3960,
}


def cost(record):
    usage = record["usage"]
    require(
        usage["prompt_tokens"]
        == usage["prompt_cache_hit_tokens"] + usage["prompt_cache_miss_tokens"],
        "cache",
    )
    require(
        usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"],
        "usage",
    )
    rates = PRO_RATES if record["model"] == PRO else RATES
    return sum(usage[k] * rate for k, rate in rates.items())


def summary(records):
    return {
        "calls": len(records),
        "median_seconds": round(median(r["seconds"] for r in records), 3),
        "peak_nano_usd": sum(map(cost, records)),
        **{k: sum(r["usage"][k] for r in records) for k in (*RATES, "prompt_tokens")},
    }


def reconcile(root):
    calls, batches = {}, {}
    for name in (
        "calibrate",
        "focus",
        "routed",
        "trial",
        "detail",
        "actions",
        "verify",
    ):
        folder = root / name
        plan = load(folder / "plan")
        labels = {p.stem for p in folder.glob("*.intent")}
        require(0 < len(labels) <= plan["cap"] and plan["id"] == "P33-" + name, name)
        for suffix in ("receipt", "raw"):
            require(labels == {p.stem for p in folder.glob("*." + suffix)}, suffix)
        records, events, stamps = [], [], []
        endings = Counter()
        for label in sorted(labels):
            paths = [folder / (label + "." + s) for s in ("intent", "receipt", "raw")]
            intent, receipt, raw = map(load, paths)
            stamps.extend(sha(p.read_bytes()) for p in paths)
            code = intent["sha"]
            require(
                code not in calls
                and raw["model"] == (PRO if label == "t3.pro" else MODEL),
                label,
            )
            require(
                plan["start"] <= intent["at"] < receipt["end"] <= plan["end"], label
            )
            events.extend([(intent["at"], 1), (receipt["end"], -1)])
            require(
                all(raw["usage"][k] == v for k, v in receipt["usage"].items()), label
            )
            endings[raw["choices"][0]["finish_reason"]] += 1
            if name == "trial":
                result = parse(
                    paths[-1].read_bytes(), structured=True, reason=intent["reason"]
                )
                require(all(receipt[k] == v for k, v in vars(result).items()), label)
            records.append(
                {
                    "model": raw["model"],
                    "usage": raw["usage"],
                    "seconds": receipt["seconds"],
                }
            )
            calls[code] = records[-1]
        active = 0
        for _, delta in sorted(events):
            active += delta
            require(0 <= active <= plan["concurrency"], name)
        batches[name] = {
            **{
                k: plan[k]
                for k in ("git", "build", "start", "end", "concurrency", "cap")
            },
            "last": max(events)[0],
            "finish": dict(endings),
            "journal": sha("".join(stamps).encode()),
            **summary(records),
        }
    return calls, batches


def check_sources(packet, result, turn, addresses):
    observed = []
    for span in filter(None, packet["observed_srt"].split(",")):
        bounds = list(map(int, span.split("-")))
        observed.extend(range(bounds[0], bounds[-1] + 1))
    require(
        observed == [addresses[k] for k in result["selected"] if k in addresses],
        "coverage",
    )
    loc = addresses | {k: f"image{v}" for k, v in result.get("frame_times", {}).items()}
    cited = re.sub(
        r"\[([a-f0-9]{64})\]", lambda m: f"[{loc[m[1]]}]", result.get("answer", "")
    )
    require(packet["frames"] == turn["frames"] and packet["cited"] == cited, "sources")


def compare(root, calls):
    folder, batch = root / "holdout", root / "trial"
    tasks = assignments(folder)
    key = load(root / "key.json")
    answers, evidence, quality, sources = (
        load(folder / (name + ".json"))
        for name in ("anonymized", "support", "quality", "sources")
    )
    require(set(answers) == set(evidence) == set(tasks), "items")
    require(
        set(quality) == set(key) == {k + "." + a for k in tasks for a in "VWXYZ"},
        "grades",
    )
    require(set(sources) == {k for k, v in key.items() if v in "BPN"}, "support")
    past, groups, rows = defaultdict(list), defaultdict(list), {}
    require(
        {p.stem for p in batch.glob("*.result")}
        == {k + "." + a for k in tasks for a in ARMS},
        "delivery",
    )
    used = set()
    for item, (course, turn) in tasks.items():
        srt = folder / (course + ".srt")
        labels = [
            int(c.splitlines()[0])
            for c in re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip())
            if len(c.strip().splitlines()) >= 3
        ]
        addresses = dict(
            zip((r["evidence_id"] for r in subtitles(srt)), labels, strict=True)
        )
        row = rows[item] = {"kind": turn["kind"], "images": len(turn["frames"])}
        require(sorted(key[item + "." + a] for a in "VWXYZ") == sorted(ARMS), item)
        for alias in "VWXYZ":
            k = item + "." + alias
            arm = key[k]
            label = item + "." + arm
            result = load(batch / (label + ".result"))
            origin = result["source"]
            used.add(origin)
            require(
                origin == label
                or (origin[:-1] == label[:-1] and {origin[-1], arm} == {"P", "N"}),
                label,
            )
            intent = load(batch / (origin + ".intent"))
            require(result["wire"] == intent["sha"], label)
            answer = result.get("answer")
            if answer:
                answer = re.sub(r"\[[a-f0-9]{64}\]", "", answer).strip()
                if result.get("missing"):
                    answer += "（缺证：" + " ".join(result["missing"]) + "）"
            history = past[item.split(".")[0], arm]
            require(answers[item][alias] == {"answer": answer, "past": history}, k)
            if answer:
                history.append([turn["q"], answer])
            if arm in "BPN":
                check_sources(evidence[item][alias], result, turn, addresses)
            else:
                receipt = load(batch / (origin + ".receipt"))
                require(
                    result.get("answer")
                    == (None if receipt["error"] else receipt["raw_content"]),
                    label,
                )
            require(
                len(quality[k]) == 2
                and len(sources.get(k, [])) == (2 if arm in "BPN" else 0),
                k,
            )
            require(
                bool(answer)
                == (result["outcome"] in ("direct", "answered", "socratic_prompt")),
                label,
            )
            marks = quality[k] + sources.get(k, [])
            require(
                len(marks) == (4 if arm in "BPN" else 2)
                and all(type(m) is int and 0 <= m <= 2 for m in marks),
                k,
            )
            require(answer or (marks[:2] == [0, 0] and marks[-1] == 0), k)
            row[arm] = {
                "score": "".join(map(str, marks)),
                "outcome": result["outcome"],
                "seconds": calls[intent["sha"]]["seconds"],
                "reason": intent["reason"],
            }
            if result.get("failure"):
                row[arm]["failure"] = result["failure"]
            if origin != label:
                row[arm]["shared_with"] = origin[-1]
            if intent["detail"]:
                row[arm]["detail"] = True
            groups[arm].append(calls[intent["sha"]])
        require(row["N"]["reason"] == row["R"]["reason"] == row["D"]["reason"], item)
    require(used == {p.stem for p in batch.glob("*.intent")}, "assignments")
    stats = {}
    for arm, group in groups.items():
        marks = [r[arm]["score"] for r in rows.values()]
        stats[arm] = {
            **summary(group),
            "strict": [c.count("2") for c in zip(*marks, strict=True)],
            "both": sum(s.startswith("22") for s in marks),
            "outcomes": dict(Counter(r[arm]["outcome"] for r in rows.values())),
        }
        simple = [
            g
            for g, r in zip(group, rows.values(), strict=True)
            if r["kind"] == "simple"
        ]
        stats[arm]["simple"] = summary(simple)
    return {"items": rows, "groups": stats}


def browser(folder, calls):
    require(
        CANDIDATE in (folder / "plan").read_text() and not (folder / "halt").exists(),
        "web plan",
    )
    rows = load(folder / "verified.json")
    keys = {r["sha"] for r in rows}
    require(len(rows) == len(keys) == 4 and not keys.intersection(calls), "web")
    for kind in ("intent", "receipt"):
        require(keys == {p.stem for p in folder.glob("*." + kind)}, kind)
    events = [json.loads(s) for s in (folder / "ledger.jsonl").read_text().splitlines()]
    require(
        len(events) == 2 and all(e["event"] == "miss" for e in events),
        "local preparation",
    )
    records = []
    for row in rows:
        key = row["sha"]
        receipt = load(folder / (key + ".receipt"))
        require(
            float((folder / (key + ".intent")).read_text())
            < receipt["at"]
            < int((folder / "deadline").read_text()),
            "time",
        )
        require(
            row["state"] == "completed"
            and row["clean"]
            and row["calls"] == 1
            and not row["error"],
            "state",
        )
        require(
            receipt["status"] == row["status"] == 200 and receipt["model"] == MODEL,
            "transport",
        )
        require(all(receipt["usage"][k] == v for k, v in row["usage"].items()), "usage")
        record = {"model": MODEL, "usage": row["usage"], "seconds": row["sec"]}
        require(cost(record) == row["peak"], "billing")
        records.append(record)
        calls[key] = record
    visible = list(map(int, (folder / "times").read_text().splitlines()))
    require(len(visible) == len(rows), "timings")
    require(
        load(folder / "playback.json")
        == {"count": len(rows), "overflow": 0, "seconds": 108},
        "playback",
    )
    return {
        **summary(records),
        "visible_ms": visible,
        "playback": load(folder / "playback.json"),
        "server_seconds": [round(r["turn"], 3) for r in rows],
        "reason": [r["reason"] for r in rows],
    }


def main(root):
    require(not (root / "halt").exists(), "batch stopped")
    folder = root / "holdout"
    plan = load(root / "trial/plan")
    require(plan["git"] == CANDIDATE and plan["build"] == build_digest(), "candidate")
    require(
        plan["freeze"] == sha((folder / "freeze.sha256").read_bytes()) == FREEZE,
        "materials",
    )
    for filename in ("freeze.sha256", "materials.sha256"):
        verify_manifest(folder / filename)
    calls, batches = reconcile(root)
    comparison = compare(root, calls)
    web = browser(root / "web", calls)
    hashes = {
        p.name: sha(p.read_bytes()) for p in [root / "key.json", *folder.glob("*.json")]
    }
    hashes["delivery"] = sha(
        "".join(
            sha(p.read_bytes()) for p in sorted((root / "trial").glob("*.result"))
        ).encode()
    )
    return {
        "batches": batches,
        "comparison": comparison,
        "web": web,
        "total": summary(list(calls.values())),
        "request_set": sha("\n".join(sorted(calls)).encode()),
        "hashes": hashes,
        "peak_nano_usd_per_token": {MODEL: RATES, PRO: PRO_RATES},
    }


if __name__ == "__main__":
    print(
        json.dumps(
            main(Path(sys.argv[1])), sort_keys=True, indent=2, ensure_ascii=False
        )
    )
