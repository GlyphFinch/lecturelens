"""Reconcile the two local experiments, held-out sessions and browser journal offline."""

import itertools
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from lecturelens_real_eval.tutor.flash_ledger import build_digest
from lecturelens_real_eval.tutor.flash_provider import MODEL, RATES, parse
from lecturelens_real_eval.tutor.inquiry import MAX_CALLS
from ll2_harness_report import load, require, sha, subtitles
from ll2_p32_report import assignments, verify_manifest
from ll2_p33_report import check_sources, cost, summary

BASE = "1298f59c8bbdd03f7b90d24d5349dccf08b66967"
CANDIDATE = "31ccb31aa1bfe54168397196b26716b222abf231"
BUILD = "e85e6a5fb4e37c29d5f6b5c34ba969495443acf37af188acce65f3b3e76a2dc1"
FREEZE = "d4df4c90b1f1ebdae1122a900238ed126f3e19dc519b1feacc85674cd77c2f57"
STAGES = {
    "probe": (
        BASE,
        "ea63630eadce1f651c136a405b05f9fccce769d4d49ad3e1b59b0cf0d42420e6",
        9,
    ),
    "walk": (
        "db64f4c4f8efcd46e0c673fb7593fe5ccca25f0e",
        "9a21fb13d1c1b12c57c0c6746ffe45df4734210b77aade069540d48efe8fd869",
        9,
    ),
    "trial": (CANDIDATE, BUILD, 90),
}
ARMS = "BDNR"
MASKS = "WXYZ"


def journal(folder, sent):
    plan = load(folder / "plan")
    stage = folder.name
    require((plan["git"], plan["build"], plan["cap"]) == STAGES[stage], stage)
    require(
        plan["id"] == "P4-" + stage
        and plan["concurrency"] == (2 if stage == "trial" else 1),
        stage,
    )
    if stage == "trial":
        require(plan["freeze"] == FREEZE and plan["baseline"] == BASE, "freeze")
    calls = {}
    events = []
    stamps = []
    labels = {p.stem for p in folder.glob("*.intent")}
    require(0 < len(labels) <= plan["cap"], stage)
    for suffix in ("receipt", "raw"):
        require(
            {p.stem for p in folder.glob("*." + suffix)} == labels, "missing receipt"
        )
    for key in sorted(labels):
        paths = [
            folder / (key + "." + suffix) for suffix in ("intent", "receipt", "raw")
        ]
        intent, receipt, raw = map(load, paths)
        stamps.extend(sha(p.read_bytes()) for p in paths)
        code = intent["sha"]
        require(intent["id"] == key and code not in sent and raw["model"] == MODEL, key)
        sent.add(code)
        require(plan["start"] <= intent["at"] < receipt["end"] <= plan["end"], key)
        events.extend([(intent["at"], 1), (receipt["end"], -1)])
        reason = intent.get(
            "reason", not (key.endswith("action") or key in ("w0.0", "w2.0"))
        )
        parsed = parse(paths[-1].read_bytes(), structured=True, reason=reason)
        require(all(receipt[k] == v for k, v in vars(parsed).items()), key)
        require(all(raw["usage"][k] == v for k, v in receipt["usage"].items()), key)
        calls[key] = dict(receipt, model=MODEL, reason=reason, started=intent["at"])
    active = 0
    for _, delta in sorted(events):
        active += delta
        require(0 <= active <= plan["concurrency"], stage)
    report = {
        k: plan[k] for k in ("git", "build", "start", "end", "concurrency", "cap")
    }
    report.update(
        summary(list(calls.values())),
        last=max(events)[0],
        journal=sha("".join(stamps).encode()),
        fingerprints=sorted({r["fingerprint"] for r in calls.values()}),
    )
    return calls, report


def validate_steps(result, calls):
    trace = [calls[key] for key in result["calls"]]
    if not trace:
        require(result["outcome"] == "failed" and not result["tools"], "no send")
        return []
    require(len(trace) <= MAX_CALLS, "per-turn calls")
    for previous, following in itertools.pairwise(trace):
        require(previous["end"] <= following["started"], "parallel steps")
    require(result["reason"] == trace[-1]["reason"], "terminal effort")
    require(len(result["tools"]) == len(trace) - 1, "decision count")
    for call, obs in zip(trace[:-1], result["tools"], strict=True):
        decision = json.loads(call["raw_content"])
        require(list(decision) == [obs["tool"]], "tool binding")
        if "look" in decision:
            require(
                len(decision["look"]) == len(obs["times"])
                and set(obs["times"]) <= set(result["observed"]),
                "inspection",
            )
        if "compute" in decision:
            require(decision["compute"].strip() == obs["expression"], "arithmetic")
    return trace


def compare(root, calls):
    folder = root / "holdout"
    for filename in (
        "freeze.sha256",
        "frozen.sha256",
        "materials.sha256",
        "quality.sha256",
        "review.sha256",
    ):
        verify_manifest(folder / filename)
    require(sha((folder / "freeze.sha256").read_bytes()) == FREEZE, "materials")
    verify_manifest(root / "holdout" / "masked.sha256")
    tasks = assignments(folder)
    require(
        set(tasks) == {f"s{i}.{j}" for i in range(1, 6) for j in range(1, 5)},
        "sessions",
    )
    key = load(root / "key.json")
    answers, evidence, quality, sources = (
        load(folder / (n + ".json"))
        for n in ("anonymized", "support", "quality", "sources")
    )
    require(set(answers) == set(evidence) == set(tasks), "all turns")
    require(
        set(quality) == set(key) == {k + "." + a for k in tasks for a in MASKS},
        "all grades",
    )
    require(set(sources) == {k for k, v in key.items() if v in "BN"}, "all sources")
    require(set(load(folder / "notes.json")) == set(key), "item feedback")
    results = {p.stem: p for p in (root / "trial").glob("*.result")}
    require(
        set(results) == {k + "." + a for k in tasks for a in ARMS}, "all assignments"
    )
    used = set()
    aliases = {}
    histories = defaultdict(list)
    rows = {}
    groups = defaultdict(list)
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
        row = rows[item] = {
            k: turn[k] for k in ("kind", "check", "auto", "investigate")
        }
        require(sorted(key[item + "." + a] for a in MASKS) == list(ARMS), item)
        session = item.split(".")[0]
        require(
            set(answers[item]) == set(MASKS)
            and set(evidence[item])
            == {a for a in MASKS if key[item + "." + a] in "BN"},
            item,
        )
        for alias in MASKS:
            k = item + "." + alias
            arm = key[k]
            require(aliases.setdefault((session, alias), arm) == arm, "switched alias")
            result = load(results[item + "." + arm])
            trace = validate_steps(result, calls)
            for origin in result["calls"]:
                require(origin.rsplit(".", 2)[0] == item, "unrelated response")
                used.add(origin)
            if arm != "N" or not turn["investigate"]:
                require(len(trace) <= 1 and not result["tools"], k)
            if arm == "D" or (arm in "BN" and not turn["auto"]):
                require(result["observed"] == turn["frames"], k)
            delivered = result["outcome"] in ("direct", "answered", "socratic_prompt")
            answer = result.get("answer") if delivered else None
            require(bool(answer) == delivered, k)
            if answer:
                answer = re.sub(r"\[[a-f0-9]{64}\]", "", answer).strip()
                if result.get("missing"):
                    answer += "（缺证：" + " ".join(result["missing"]) + "）"
            history = histories[session, arm]
            require(answers[item][alias] == {"answer": answer, "past": history}, k)
            if answer:
                history.append([turn["q"], answer])
            if arm in "BN":
                check_sources(
                    evidence[item][alias],
                    result,
                    {"frames": result["observed"]},
                    addresses,
                )
            else:
                require(
                    result.get("answer")
                    == (None if trace[0]["error"] else trace[0]["raw_content"]),
                    k,
                )
            marks = quality[k] + sources.get(k, [])
            require(
                len(quality[k]) == 2
                and len(marks) == (4 if arm in "BN" else 2)
                and all(type(m) is int and 0 <= m <= 2 for m in marks),
                k,
            )
            require(answer or marks[:2] == [0, 0] and marks[-1] == 0, k)
            groups[arm].extend(trace)
            row[arm] = {
                "score": "".join(map(str, marks)),
                "outcome": result["outcome"],
                "calls": len(trace),
                "frames": len(result["observed"]),
                "tools": [o["tool"] for o in result["tools"]],
                "low": result["reason"],
                "seconds": round(sum(t["seconds"] for t in trace), 3),
            }
            if result.get("failure"):
                require(
                    re.fullmatch("[A-Z_0-9]+", result["failure"]), "private exception"
                )
                row[arm]["failure"] = result["failure"]
        require(row["N"]["low"] == row["R"]["low"] == row["D"]["low"], item)
        require(
            load(results[item + ".R"])["observed"]
            == load(results[item + ".N"])["observed"],
            "matched images",
        )
        row["shared"] = bool(
            set(load(results[item + ".B"])["calls"])
            & set(load(results[item + ".N"])["calls"])
        )
    require(used == set(calls), "all receipts")
    report = {}
    for arm in ARMS:
        assigned = [r[arm] for r in rows.values()]
        sessions = [[rows[f"s{i}.{j}"][arm] for j in range(1, 5)] for i in range(1, 6)]
        require(all(sum(t["calls"] for t in session) <= 6 for session in sessions), arm)
        stats = report[arm] = summary(groups[arm])
        stats["median_call_seconds"] = stats.pop("median_seconds")
        stats.update(
            metrics(assigned),
            outcomes=dict(Counter(r["outcome"] for r in assigned)),
            sessions=[metrics(s) for s in sessions],
            all_four=sum(metrics(s)["both"] == 4 for s in sessions),
            final=sum(s[-1]["score"].startswith("22") for s in sessions),
            session_median_seconds=median(metrics(s)["seconds"] for s in sessions),
        )
        for field in ("simple", "check", "auto", "investigate", "followup"):
            subset = [
                r[arm]
                for k, r in rows.items()
                if (
                    not k.endswith(".1")
                    if field == "followup"
                    else r["kind"] == "simple"
                    if field == "simple"
                    else r[field]
                )
            ]
            if subset:
                stats[field] = metrics(subset)
    return {
        "items": rows,
        "groups": report,
        "delivery": sha(
            "".join(sha(p.read_bytes()) for p in sorted(results.values())).encode()
        ),
    }


def metrics(rows):
    marks = [r["score"] for r in rows]
    times = [r["seconds"] for r in rows]
    return {
        "turns": len(rows),
        "strict": [col.count("2") for col in zip(*marks, strict=True)],
        "both": sum(m.startswith("22") for m in marks),
        "seconds": round(sum(times), 3),
        "median_seconds": round(median(times), 3),
    }


def browser(folder, sent, trial_end):
    require(
        CANDIDATE in (folder / "plan").read_text() and not (folder / "halt").exists(),
        "browser",
    )
    rows = load(folder / "verified.json")
    times = load(folder / "timings.json")
    interactions = load(folder / "interaction.json")
    require(
        [x["elapsed"] for x in interactions] == times
        and all(0 <= x["started"] <= x["elapsed"] for x in interactions),
        "browser timings",
    )
    media = Counter(
        json.loads(s)["event"]
        for s in (folder / "ledger.jsonl").read_text().splitlines()
    )
    require(media and set(media) <= {"replay", "miss"}, "local media")
    keys = {r["sha"] for r in rows}
    require(
        len(keys) == len(rows) <= 8 and not keys.intersection(sent), "duplicate send"
    )
    sent.update(keys)
    for ext in ("receipt", "intent"):
        require({p.stem for p in folder.glob("*." + ext)} == keys, ext)
    journal = []
    turns = []
    last = trial_end
    for row in rows:
        k = row["sha"]
        receipt = load(folder / (k + ".receipt"))
        require(
            last
            < float((folder / (k + ".intent")).read_text())
            < receipt["at"]
            < int((folder / "deadline").read_text()),
            "order",
        )
        require(
            receipt["status"] == row["status"] == 200
            and receipt["model"] == row["model"] == MODEL,
            "transport",
        )
        require(
            row["costed"] and row["wire"] and row["clean"] and not row["error"],
            "journal",
        )
        require(
            all(receipt["usage"][k] == v for k, v in row["usage"].items())
            and row["peak"] == cost(row),
            "settlement",
        )
        last = receipt["at"]
        journal.append(k)
        if row["n"] == 1:
            turns.append(
                {
                    k: row[k]
                    for k in (
                        "index",
                        "state",
                        "outcome",
                        "calls",
                        "tools",
                        "pins",
                        "turn_error",
                    )
                }
            )
            turns[-1]["server_seconds"] = round(row["turn"], 3)
        require(
            row["index"] == len(turns)
            and row["n"] == sum(x["index"] == len(turns) for x in rows[: len(journal)]),
            "sequence",
        )
    require(
        len(times) == len(turns) and all(type(t) is int and t > 0 for t in times),
        "timings",
    )
    for turn, ms, event in zip(turns, times, interactions, strict=True):
        turn["first_visible_ms"] = event["started"]
        turn["investigate"] = event["deep"]
        turn["overflow_px"] = event["overflow"]
        turn["visible_ms"] = ms
        require(turn["investigate"] or turn["calls"] == 1, "ordinary call")
        require(
            sum(x["index"] == turn["index"] for x in rows) == turn["calls"],
            "turn ledger",
        )
        saved = load(folder / f"turn{turn['index']}.json")
        require(
            saved["id"] == turn["index"]
            and saved["status"] == turn["state"]
            and [step["observation"]["tool"] for step in saved["points"] or []]
            == turn["tools"],
            "persisted turn",
        )
    replay = load(folder / "playback.json")
    restored = load(folder / "restored.json")
    first = load(folder / "turn1.json")
    require(
        replay["target"] in turns[0]["pins"]
        and any(
            c["source_type"] == "FRAME" and c["start_ms"] == replay["target"]
            for c in first["citations"]
        )
        and round(1000 * replay["at"]["pos"]) == replay["target"],
        "citation seek",
    )
    require(
        [view["width"] for view in restored] == [1440, 390]
        and all(
            view["items"] == len(turns)
            and view["checks"] == sum(t["investigate"] for t in turns)
            for view in restored
        ),
        "reload",
    )
    return rows, {
        **summary(rows),
        "replay": replay,
        "restored": restored,
        "turns": turns,
        "last": last,
        "local_preparation": dict(media),
        "journal": sha("".join(journal).encode()),
    }


def main(root):
    require(build_digest() == BUILD, "Tutor build")
    require(not (root / "halt").exists(), "unresolved")
    sent = set()
    batches = {}
    all_records = []
    for stage in STAGES:
        calls, report = journal(root / stage, sent)
        require(
            not batches or max(b["last"] for b in batches.values()) < report["start"],
            "provider overlap",
        )
        batches[stage] = report
        all_records.extend(calls.values())
        if stage == "probe":
            require(
                set(calls)
                == {
                    f"{i}{kind}"
                    for i in range(3)
                    for kind in ("action", "with", "without")
                },
                "probes",
            )
            report["seconds"] = {k: v["seconds"] for k, v in calls.items()}
        if stage == "walk":
            report["turns"] = []
            observed = set()
            for index in range(3):
                result = load(root / stage / f"w{index}.result")
                trace = validate_steps(result, calls)
                observed.update(result["calls"])
                report["turns"].append(
                    {
                        "tools": [o["tool"] for o in result["tools"]],
                        "seconds": round(sum(r["seconds"] for r in trace), 3),
                        "outcome": result["outcome"],
                    }
                )
            require(observed == set(calls), "development")
    comparison = compare(root, calls)
    web, batches["web"] = browser(root / "web", sent, batches["trial"]["last"])
    all_records.extend(web)
    require(
        len(all_records) == len(sent) == len(list(root.glob("*/*.intent"))),
        "unaccounted sends",
    )
    folder = root / "holdout"
    files = [root / "key.json", *sorted(folder.glob("*.json"))]
    return {
        "freeze": FREEZE,
        "hashes": {p.name: sha(p.read_bytes()) for p in files},
        "comparison": comparison,
        "request_set": sha("\n".join(sorted(sent)).encode()),
        "batches": batches,
        "total": summary(all_records),
        "peak_nano_usd_per_token": RATES,
    }


if __name__ == "__main__":
    print(
        json.dumps(
            main(Path(sys.argv[1])), sort_keys=True, ensure_ascii=False, indent=2
        )
    )
