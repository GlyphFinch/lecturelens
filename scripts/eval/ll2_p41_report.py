"""Offline reconciliation of P4.1 Flash receipts, anonymous sessions and personal turns."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from lecturelens_real_eval.tutor.flash_ledger import build_digest
from lecturelens_real_eval.tutor.flash_provider import MODEL, parse
from ll2_harness_report import load, require, sha, subtitles
from ll2_p4_report import ARMS, MASKS, metrics, validate_steps
from ll2_p32_report import assignments, verify_manifest
from ll2_p33_report import check_sources, cost, summary

BASE = "40ec3980e36507de7ecfbfab68dd8d4a91b2c277"
FIRST = "eca95d37381ad271a7214bb9327bde36b9ec7f41"
FIRST_BUILD = "db7b51a7e077032e179e8f2f68b67de0d418fbbd8b3f5dcc9a0056ad0202c940"
FIRST_FREEZE = "ece6736b67c1549e294777887035bc41e9506004db41382f1b0fe4d11e6bd8c9"
CANDIDATE = "6781fec3bb8e4e91a83b05424e5a47eae2eb703d"
BUILD = "5f9049588c7206376bebf0f681eddd526569b717f8fad1f6ee2716a9fb5e375d"
FREEZE = "13cdfc85d16f7adaec1649fe5dffcf463e800f5992f5442fe2ddcfcd8ea2a225"
INTERRUPTED = "s6.1.B.2"
UNKNOWN_INTENT = "42d934eec43013c6461891d39410425dd2ca929ef462d3d315a557efb9f5b496"
CONTINUATION = "cb6a8ec0a37afe71ff3b99bc44620424682f010df206d5407c929b5acd7f8bae"
STAGES = {
    "off": (6, "e85e6a5fb4e37c29d5f6b5c34ba969495443acf37af188acce65f3b3e76a2dc1"),
    "native": (8, "c6e5ff3e51aa7d4bf6dfdc0f3e7ffb3725bc384b8824608afa97dc9bd243aadd"),
    "scoped": (7, "48909e6bd5289c233e95a44fead5053c4ec05dfd4c9b24bdf4fb2d843bef038f"),
    "trial": (96, FIRST_BUILD),
}


def measured(records):
    return summary(records) | {
        "reasoning_tokens": sum(t["reasoning"] for t in records),
        "fingerprints": sorted({t["fingerprint"] for t in records}),
    }


def journal(folder, seen, last, *, final=False):
    plan = load(folder / "plan")
    trial = folder.name == "trial"
    require(
        plan["id"] == ("P41b-" if final else "P41-") + folder.name
        and last <= plan["start"],
        "batch order",
    )
    require(
        (plan["cap"], plan["build"])
        == ((96 if trial else 5, BUILD) if final else STAGES[folder.name]),
        "candidate",
    )
    require(
        plan["git"] == (CANDIDATE if final else FIRST if trial else BASE), "revision"
    )
    require(plan["concurrency"] == (2 if trial else 1), "parallelism")
    if trial:
        require(
            plan["freeze"] == (FREEZE if final else FIRST_FREEZE)
            and plan["baseline"] == BASE,
            "trial",
        )
    keys = {p.stem for p in folder.glob("*.intent")}
    require(0 < len(keys) <= plan["cap"], "sends")
    if final and trial:
        # The supervisor exited during one P4 generation. The only permitted
        # gap is this exact intent. No response, price or latency is imputed.
        path = folder / (INTERRUPTED + ".intent")
        require(sha(path.read_bytes()) == UNKNOWN_INTENT, "unknown send")
        continuation = folder.parent / "continuation"
        require(sha(continuation.read_bytes()) == CONTINUATION, "tail plan")
        resume = load(continuation)
        sent = load(path)
        require(
            plan["start"] < sent["at"] < resume["start"] < plan["end"]
            and sent["sha"] not in seen,
            "interrupt",
        )
        seen.add(sent["sha"])
        keys.remove(INTERRUPTED)
        tail = {
            k for k in keys if load(folder / (k + ".intent"))["at"] >= resume["start"]
        }
        require(
            tail
            == {f"s6.{i}.{a}.1" for i in (1, 2, 3) for a in ("DR" if i == 1 else ARMS)}
            and len(tail) == resume["cap"],
            "new inputs only",
        )
    for ext in ("raw", "receipt"):
        require(keys == {p.stem for p in folder.glob("*." + ext)}, ext)
    events, records, stamps = [], {}, []
    for k in sorted(keys):
        paths = [folder / f"{k}.{suffix}" for suffix in ("intent", "receipt", "raw")]
        stamps.extend(sha(p.read_bytes()) for p in paths)
        intent, receipt, raw = map(load, paths)
        require(intent["id"] == k and intent["sha"] not in seen, "duplicate")
        seen.add(intent["sha"])
        require(plan["start"] <= intent["at"] < receipt["end"] <= plan["end"], k)
        events.extend([(intent["at"], 1), (receipt["end"], -1)])
        # The exploratory logger predates tool-schema capture. Only look
        # was invoked natively in those two batches. Its sole argument is refs.
        tools = intent.get("tools")
        if (
            not trial
            and not final
            and raw["choices"][0]["finish_reason"] == "tool_calls"
        ):
            tools = [
                {"function": {"name": "look", "parameters": {"required": ["refs"]}}}
            ]
        reason = intent.get("reason", folder.name == "scoped" and k == "s4.4.1")
        parsed = parse(
            paths[-1].read_bytes(), structured=True, tools=tools, reason=reason
        )
        require(
            all(receipt[field] == value for field, value in vars(parsed).items()), k
        )
        require(raw["model"] == MODEL and parsed.usage, "settlement")
        records[k] = dict(
            receipt,
            model=MODEL,
            reason=reason,
            started=intent["at"],
            reasoning=raw["usage"]["completion_tokens_details"]["reasoning_tokens"],
        )
    active = 0
    for _, delta in sorted(events):
        active += delta
        require(0 <= active <= plan["concurrency"], "concurrency")
    stats = {k: plan[k] for k in ("git", "build", "cap", "start", "end", "concurrency")}
    stats.update(
        measured(list(records.values())),
        last=max(events)[0],
        journal=sha("".join(stamps).encode()),
    )
    if final and trial:
        stats.update(unknown=[INTERRUPTED], sends=len(keys) + 1)
    if folder.name == "target":
        expected = {"s3.4", "s4.3", "s4.4"}
        require(
            {p.stem for p in folder.glob("*.result")} == expected, "development items"
        )
        stats["items"] = {}
        used = set()
        for item in sorted(expected):
            result = load(folder / f"{item}.result")
            trace = validate_steps(result, records)
            require(
                all(key.startswith(item + ".") for key in result["calls"]),
                "development binding",
            )
            used.update(result["calls"])
            stats["items"][item] = {
                "outcome": result["outcome"],
                "tools": [t["tool"] for t in result["tools"]],
                "seconds": round(sum(t["seconds"] for t in trace), 3),
                "reasoning_tokens": sum(t["reasoning"] for t in trace),
            }
        require(used == keys, "development receipts")
    return records, stats


def by_turn(rows):
    timed = [r for r in rows if r["seconds"] is not None]
    result = metrics(timed)
    # Missing delivery scores zero for facts, teaching and support.
    # Its observable retrieval still has a grade.
    result.update(
        turns=len(rows),
        timed=len(timed),
        delivered=sum(
            r["outcome"] in ("answered", "socratic_prompt", "direct") for r in rows
        ),
        all_dimensions=sum(set(r["score"]) == {"2"} for r in rows),
        max_seconds=max(r["seconds"] for r in timed),
        strict=[
            col.count("2") for col in zip(*(r["score"] for r in rows), strict=True)
        ],
    )
    return result


def compare(root, calls, *, final=False):
    folder = root / "holdout"
    for name in ("materials", "frozen", "freeze", "masked", "quality", "review"):
        verify_manifest(folder / f"{name}.sha256")
    require(
        sha((folder / "freeze.sha256").read_bytes())
        == (FREEZE if final else FIRST_FREEZE),
        "material freeze",
    )
    for path, expected in (
        (
            folder / "masked.sha256",
            "804032f977fcbda063db03188a576c944720bcacfe6d6303dd025de65a03e009"
            if final
            else "cbd54a2d20dd46e5e134b55b6205bed89627879f41a37df7bf6b8c6d4275f89f",
        ),
        (
            root / "key.json",
            "cf2fc09b5ba5bb45736c1ba0fc515ac444f4c02a722e4a2fc6f05ff5545a3d68"
            if final
            else "e51dc25de46ac36b492bd642f611892ec1a7fbf554de07a779fe53844c1556eb",
        ),
        (
            folder / "review.sha256",
            "abe83158adac6d35904ce2a657ee4e2177b1598011bd041a8a55b446784a28f1"
            if final
            else "3d7ff11900f913e08483ddc0c260340002046bd95f1ea43e78f02db0dcd5ad51",
        ),
    ):
        require(sha(path.read_bytes()) == expected, "review identity")
    tasks = assignments(folder)
    require(
        set(tasks) == {f"s{i}.{j}" for i in range(1, 7) for j in range(1, 4)},
        "sessions",
    )
    key = load(root / "key.json")
    answers, evidence, grades, support, notes = (
        load(folder / f"{name}.json")
        for name in ("anonymized", "support", "quality", "sources", "notes")
    )
    require(set(load(folder / "source_notes.json")) == set(support), "source reviews")
    require(set(answers) == set(evidence) == set(tasks), "assignments")
    require(
        set(grades)
        == set(notes)
        == set(key)
        == {f"{k}.{a}" for k in tasks for a in MASKS},
        "scores",
    )
    require(set(support) == {k for k, v in key.items() if v in "BN"}, "sources")
    paths = {p.stem: p for p in (root / "trial").glob("*.result")}
    require(set(paths) == {f"{k}.{arm}" for k in tasks for arm in ARMS}, "deliveries")
    histories, groups = defaultdict(list), defaultdict(list)
    aliases, rows, used = {}, {}, set()
    for item, (course, task) in tasks.items():
        srt = folder / f"{course}.srt"
        labels = [
            int(c.splitlines()[0])
            for c in re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip())
            if len(c.strip().splitlines()) >= 3
        ]
        addresses = dict(
            zip((r["evidence_id"] for r in subtitles(srt)), labels, strict=True)
        )
        row = rows[item] = {
            k: task[k] for k in ("kind", "investigate", "auto", "check")
        }
        require(sorted(key[f"{item}.{a}"] for a in MASKS) == list(ARMS), item)
        require(
            set(answers[item]) == set(MASKS)
            and set(evidence[item])
            == {a for a in MASKS if key[item + "." + a] in "BN"},
            "mask",
        )
        session = item.split(".")[0]
        for alias in MASKS:
            k = f"{item}.{alias}"
            arm = key[k]
            require(aliases.setdefault((session, alias), arm) == arm, "alias")
            result = load(paths[f"{item}.{arm}"])
            # An explicit lookup may use the exact argument object without
            # a function envelope. Never normalize the stored receipt itself.
            trace_calls = calls.copy()
            for origin in result["calls"][:-1]:
                invocation = calls[origin]
                decision = json.loads(invocation["raw_content"])
                if final and arm == "N" and task["auto"] and set(decision) == {"refs"}:
                    trace_calls[origin] = dict(
                        invocation, raw_content=json.dumps({"look": decision["refs"]})
                    )
            interrupted = final and item == "s6.1" and arm == "B"
            if interrupted:
                require(
                    result["failure"] == "EXTERNAL_UNKNOWN"
                    and result["outcome"] == "failed"
                    and result["calls"] == ["s6.1.B.1"],
                    "external failure",
                )
                first = calls["s6.1.B.1"]
                decision = json.loads(first["raw_content"])
                (obs,) = result["tools"]
                require(
                    list(decision) == [obs["tool"]] == ["look"]
                    and len(decision["look"]) == len(obs["times"])
                    and set(obs["times"]) <= set(result["observed"])
                    and first["end"]
                    <= load(root / "trial" / (INTERRUPTED + ".intent"))["at"],
                    "last observation",
                )
                trace = [first]
            else:
                trace = validate_steps(result, trace_calls)
            for origin in result["calls"]:
                require(origin.rsplit(".", 2)[0] == item, "response reuse")
                used.add(origin)
            if arm in "DR" or not task["investigate"]:
                require(len(trace) <= 1 and not result["tools"], "unexpected tool")
            if arm in "DR" or not task["auto"]:
                expected = (
                    task["reference"] if arm == "R" and task["auto"] else task["frames"]
                )
                require(result["observed"] == expected, "images")
            delivered = result["outcome"] in ("direct", "answered", "socratic_prompt")
            answer = result.get("answer") if delivered else None
            require(bool(answer) == delivered, k)
            if answer:
                answer = re.sub(r"\[[a-f0-9]{64}\]", "", answer).strip()
                if result.get("missing"):
                    answer += "（缺证：" + " ".join(result["missing"]) + "）"
            history = histories[session, arm]
            require(
                answers[item][alias] == {"answer": answer, "past": history},
                "masked history",
            )
            if answer:
                history.append([task["q"], answer])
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
            marks = grades[k] + support.get(k, [])
            require(
                len(grades[k]) == 2
                and len(marks) == (4 if arm in "BN" else 2)
                and all(type(m) is int and 0 <= m <= 2 for m in marks),
                k,
            )
            require(answer or marks[:2] == [0, 0] and marks[-1] == 0, "non-delivery")
            groups[arm].extend(trace)
            row[arm] = {
                "score": "".join(map(str, marks)),
                "outcome": result["outcome"],
                "calls": len(trace) + int(interrupted),
                "frames": len(result["observed"]),
                "tools": [o["tool"] for o in result["tools"]],
                "low": result["reason"],
                "seconds": round(sum(t["seconds"] for t in trace), 3),
                "reasoning": sum(t["reasoning"] for t in trace),
                "peak_nano_usd": sum(map(cost, trace)),
            }
            if interrupted:
                row[arm].update(seconds=None, peak_nano_usd=None, reasoning=None)
            if failure := result.get("failure"):
                require(re.fullmatch("[A-Z_0-9]+", failure), "private exception")
                row[arm]["failure"] = failure
        require(row["N"]["low"] == row["D"]["low"] == row["R"]["low"], "direct effort")
        if task["auto"]:
            # These are distances to a separate author's sample, not a
            # correctness threshold. Other moments may also answer the question.
            frames = {a: load(paths[item + "." + a])["observed"] for a in "BN"}
            row["same_frames"] = frames["B"] == frames["N"]
            row["nearest_reference_ms"] = {
                arm: [
                    min((abs(ms - ref) for ms in times), default=None)
                    for ref in task["reference"]
                ]
                for arm, times in frames.items()
            }
        row["shared"] = bool(
            set(load(paths[item + ".B"])["calls"])
            & set(load(paths[item + ".N"])["calls"])
        )
    require(used == set(calls), "orphan receipts")
    report = {}
    for arm in ARMS:
        assigned = [r[arm] for r in rows.values()]
        sessions = [[rows[f"s{i}.{j}"][arm] for j in range(1, 4)] for i in range(1, 7)]
        require(all(sum(t["calls"] for t in session) <= 6 for session in sessions), arm)
        stats = report[arm] = measured(groups[arm])
        stats["median_call_seconds"] = stats.pop("median_seconds")
        stats.update(
            by_turn(assigned),
            sends=sum(r["calls"] for r in assigned),
            low_turns=sum(r["low"] for r in assigned),
            outcomes=dict(Counter(r["outcome"] for r in assigned)),
            sessions=[by_turn(s)["both"] for s in sessions],
            final=sum(s[-1]["score"].startswith("22") for s in sessions),
        )
        if final:
            stats["without_interrupted_session"] = by_turn(
                [r[arm] for item, r in rows.items() if not item.startswith("s6.")]
            )
            stats["fully_timed_pairs"] = by_turn(
                [r[arm] for r in rows.values() if r["B"]["seconds"] is not None]
            )
        for field in ("check", "investigate", "auto", "other", "ordinary"):
            subset = [
                r[arm]
                for r in rows.values()
                if (
                    not r["auto"]
                    if field == "other"
                    else not r["investigate"]
                    if field == "ordinary"
                    else r[field]
                )
            ]
            stats[field] = by_turn(subset)
    return {
        "items": rows,
        "groups": report,
        "delivery": sha(
            "".join(sha(p.read_bytes()) for p in sorted(paths.values())).encode()
        ),
    }


def browser(folder, seen, last, *, final):
    candidate = CANDIDATE if final else FIRST
    require(
        candidate in (folder / "plan").read_text() and not (folder / "halt").exists(),
        "browser",
    )
    records = load(folder / "verified.json")
    times = load(folder / "interaction.json")
    media = Counter(
        json.loads(line)["event"]
        for line in (folder / "ledger.jsonl").read_text().splitlines()
    )
    require(media and set(media) <= {"miss", "replay"}, "media replay")
    keys = {row["sha"] for row in records}
    require(
        0 < len(keys) == len(records) <= 8 and not keys.intersection(seen),
        "web duplicate",
    )
    seen.update(keys)
    for ext in ("receipt", "intent"):
        require({p.stem for p in folder.glob("*." + ext)} == keys, ext)
    turns = []
    for row in records:
        key = row["sha"]
        receipt = load(folder / (key + ".receipt"))
        require(
            last
            < float((folder / (key + ".intent")).read_text())
            < receipt["at"]
            < int((folder / "deadline").read_text()),
            "order",
        )
        require(
            receipt["status"] == row["status"] == 200
            and row["model"] == receipt["model"] == MODEL,
            "transport",
        )
        require(
            row["clean"] and row["costed"] and row["wire"] and not row["error"],
            "web journal",
        )
        require(
            all(receipt["usage"][k] == v for k, v in row["usage"].items())
            and row["peak"] == cost(row),
            "web usage",
        )
        last = receipt["at"]
        if row["n"] == 1:
            entry = {
                k: row[k]
                for k in ("state", "outcome", "turn_error", "tools", "pins", "calls")
            }
            entry["server_seconds"] = round(row["turn"], 3)
            entry["received"] = 0
            turns.append(entry)
        entry["received"] += 1
        require(
            (row["index"], row["n"]) == (len(turns), entry["received"]), "step order"
        )
    require(len(times) == len(turns) == (5 if final else 2), "web turns")
    require([e["elapsed"] for e in times] == load(folder / "timings.json"), "elapsed")
    for i, (turn, event) in enumerate(zip(turns, times, strict=True), 1):
        saved = load(folder / f"turn{i}.json")
        require(
            saved["id"] == i
            and saved["status"] == turn["state"]
            and turn.pop("received") == turn["calls"],
            "turn state",
        )
        require(
            [step["observation"]["tool"] for step in saved["points"] or []]
            == turn["tools"],
            "steps",
        )
        require(
            0 <= event["started"] <= event["elapsed"]
            and (event["deep"] or turn["calls"] == 1),
            "timings",
        )
        turn.update(
            visible_ms=event["elapsed"],
            first_visible_ms=event["started"],
            overflow=event["overflow"],
        )
    stats = summary(records) | {
        "last": last,
        "turns": turns,
        "local_preparation": dict(media),
    }
    if final:
        replay = load(folder / "playback.json")
        require(
            replay["target"] in turns[0]["pins"]
            and round(1000 * replay["at"]["pos"]) == replay["target"]
            and any(
                c["source_type"] == "FRAME" and c["start_ms"] == replay["target"]
                for c in load(folder / "turn1.json")["citations"]
            ),
            "playback",
        )
        restored = load(folder / "restored.json")
        require(
            [r["width"] for r in restored] == [1440, 390]
            and all(
                r["items"] == len(turns)
                and r["checks"] == sum(t["deep"] for t in times)
                and r["answers"] == sum(t["state"] == "completed" for t in turns)
                for r in restored
            ),
            "reload",
        )
        stats.update(replay=replay, restored=restored)
    return records, stats


def main(root, final_root):
    require(build_digest() == BUILD, "Tutor changed")
    seen, records, report = set(), [], {}
    last = 0
    for folder, final in ((root, False), (final_root, True)):
        batches = {}
        sequence = ("web", "trial", "target") if final else (*STAGES, "web")
        for name in sequence:
            if name == "web":
                web, stats = browser(folder / name, seen, last, final=final)
                records.extend(web)
            else:
                calls, stats = journal(folder / name, seen, last, final=final)
                records.extend(calls.values())
                if name == "trial":
                    trial_calls = calls
            batches[name] = stats
            last = stats["last"]
        report["fresh" if final else "seen"] = compare(
            folder, trial_calls, final=final
        ) | {"batches": batches}
    require(len(records) + 1 == len(seen), "unique receipts")
    report["total"] = summary(records) | {
        "sends": len(seen),
        "unknown": 1,
        "retries": 0,
    }
    return report


if __name__ == "__main__":
    print(json.dumps(main(*map(Path, sys.argv[1:])), sort_keys=True, indent=2))
