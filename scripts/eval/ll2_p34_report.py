"""Offline P3.4 session reconciliation. Private prompts, completions and marks stay on the trial host."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import NamedTuple

from lecturelens_real_eval.tutor.flash_ledger import build_digest
from lecturelens_real_eval.tutor.flash_provider import MODEL, RATES, parse
from ll2_harness_report import load, require, sha, subtitles
from ll2_p32_report import assignments, verify_manifest
from ll2_p33_report import check_sources, cost, summary


class Trial(NamedTuple):
    git: str
    build: str
    freeze: str
    sessions: int
    prefix: str
    web_calls: int


COMPACT = Trial(
    "b66a83f1a0f88750c552df5f8c09d2b25058ff9a",
    "a16fe3bc5e2b66b754f456b0635befcf0e8519baaf17b958fa49a5391ce610c6",
    "3772e16ba11cac709cf72c055209cd3c39ad1fae0b6ee9f5957d829718bb4f87",
    5,
    "P34-",
    1,
)
FINAL = Trial(
    "50d2333206fa52c9e19f99bc9999c9eba2dc20b8",
    "ea63630eadce1f651c136a405b05f9fccce769d4d49ad3e1b59b0cf0d42420e6",
    "6e9c468513f1a55bbda4b3b966120e26ef97c44d368705b49a53ed77f0baaaf5",
    3,
    "P34b-",
    5,
)
ARMS = "DRBMN"


def reconcile(root, trial):
    calls, batches = {}, {}
    windows = []
    fingerprints = set()
    for name in ("factor", "isolate", "trial") if trial == COMPACT else ("trial",):
        folder = root / name
        plan = load(folder / "plan")
        labels = {p.stem for p in folder.glob("*.intent")}
        require(
            0 < len(labels) <= plan["cap"] and plan["id"] == trial.prefix + name, name
        )
        for suffix in ("receipt", "raw"):
            require(labels == {p.stem for p in folder.glob("*." + suffix)}, suffix)
        records, events, stamps = [], [], []
        endings = Counter()
        for label in sorted(labels):
            paths = [folder / (label + "." + s) for s in ("intent", "receipt", "raw")]
            intent, receipt, raw = map(load, paths)
            stamps.extend(sha(p.read_bytes()) for p in paths)
            code = intent["sha"]
            fingerprints.add(raw["system_fingerprint"])
            require(
                code not in calls and raw["model"] == MODEL and intent["id"] == label,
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
            if trial == FINAL and label in {"s1.1.D", "s1.1.R"}:
                # Two complete bodies were on disk when the first observer stopped.
                require(receipt["recovered"] == "raw_mtime", label)
                require(
                    receipt["seconds"] == round(receipt["end"] - intent["at"], 3), label
                )
            if name == "trial":
                reason = intent["reason"]
            else:
                cfg = load(folder / (label + ".config"))
                require(cfg["sha"] == code, label)
                reason = cfg["low"]
            result = parse(paths[-1].read_bytes(), structured=True, reason=reason)
            require(all(receipt[k] == v for k, v in vars(result).items()), label)
            records.append(
                {
                    "model": raw["model"],
                    "usage": raw["usage"],
                    "seconds": receipt["seconds"],
                }
            )
            calls[code] = records[-1]
        require(not windows or min(events)[0] > windows[-1], "overlap")
        windows.append(max(events)[0])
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
    require(
        fingerprints == {"73542ed2c8053d571c85d712aa4ac397"}, "provider fingerprint"
    )
    return calls, batches


def compare(root, calls, trial):
    folder, batch = root / "holdout", root / "trial"
    tasks = assignments(folder)
    require(
        set(tasks)
        == {f"s{i}.{j}" for i in range(1, trial.sessions + 1) for j in range(1, 5)},
        "sessions",
    )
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
    require(set(sources) == {k for k, v in key.items() if v in "BMN"}, "support")
    past, groups, rows = defaultdict(list), defaultdict(list), {}
    require(
        {p.stem for p in batch.glob("*.result")}
        == {k + "." + a for k in tasks for a in ARMS},
        "delivery",
    )
    used = set()
    shared = {}
    positions = {}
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
            require(
                positions.setdefault((item.split(".")[0], alias), arm) == arm,
                "changed alias",
            )
            label = item + "." + arm
            result = load(batch / (label + ".result"))
            origin = result["source"]
            used.add(origin)
            require(
                origin == label
                or (origin[:-1] == label[:-1] and {origin[-1], arm} <= set("BMN")),
                label,
            )
            intent = load(batch / (origin + ".intent"))
            require(result["wire"] == intent["sha"], label)
            answer = result.get("answer")
            if result["outcome"] == "insufficient_evidence":
                answer = None
            if answer:
                answer = re.sub(r"\[[a-f0-9]{64}\]", "", answer).strip()
                if result.get("missing"):
                    answer += "（缺证：" + " ".join(result["missing"]) + "）"
            history = past[item.split(".")[0], arm]
            require(answers[item][alias] == {"answer": answer, "past": history}, k)
            if answer:
                history.append([turn["q"], answer])
            if arm in "BMN":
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
                and len(sources.get(k, [])) == (2 if arm in "BMN" else 0),
                k,
            )
            require(
                bool(answer)
                == (result["outcome"] in ("direct", "answered", "socratic_prompt")),
                label,
            )
            marks = quality[k] + sources.get(k, [])
            require(
                len(marks) == (4 if arm in "BMN" else 2)
                and all(type(m) is int and 0 <= m <= 2 for m in marks),
                k,
            )
            require(answer or (marks[:2] == [0, 0] and marks[-1] == 0), k)
            signature = (result["outcome"], answer, marks)
            require(shared.setdefault(origin, signature) == signature, "shared result")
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
        require(
            row["N"]["reason"]
            == row["M"]["reason"]
            == row["R"]["reason"]
            == row["D"]["reason"],
            item,
        )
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
        sessions = [
            [rows[f"s{i}.{j}"][arm] for j in range(1, 5)]
            for i in range(1, trial.sessions + 1)
        ]
        stats[arm]["sessions"] = [
            {
                "passed_turns": sum(t["score"].startswith("22") for t in session),
                "final_pass": session[-1]["score"].startswith("22"),
                "total_seconds": round(sum(t["seconds"] for t in session), 3),
            }
            for session in sessions
        ]
        stats[arm]["all_four"] = sum(
            x["passed_turns"] == 4 for x in stats[arm]["sessions"]
        )
        stats[arm]["final"] = sum(x["final_pass"] for x in stats[arm]["sessions"])
        stats[arm]["session_median_seconds"] = median(
            x["total_seconds"] for x in stats[arm]["sessions"]
        )
    return {"items": rows, "groups": stats}


def browser(folder, calls, last, trial):
    require(
        trial.git in (folder / "plan").read_text() and not (folder / "halt").exists(),
        "web plan",
    )
    rows = load(folder / "verified.json")
    keys = {r["sha"] for r in rows}
    require(
        len(rows) == len(keys) == trial.web_calls and not keys.intersection(calls),
        "web",
    )
    for kind in ("intent", "receipt"):
        require(keys == {p.stem for p in folder.glob("*." + kind)}, kind)
    events = [json.loads(s) for s in (folder / "ledger.jsonl").read_text().splitlines()]
    require(
        Counter(e["event"] for e in events)
        == ({"miss": 2} if trial == COMPACT else {"replay": 6}),
        "local preparation",
    )
    for event in events:
        if event["event"] == "replay":
            require(
                (folder / "base" / (event["sha"] + ".response")).is_file(),
                "local receipt",
            )
    records = []
    for row in rows:
        key = row["sha"]
        receipt = load(folder / (key + ".receipt"))
        require(
            last
            < float((folder / (key + ".intent")).read_text())
            < receipt["at"]
            < int((folder / "deadline").read_text()),
            "time",
        )
        require(
            row["state"] == ("completed" if trial == FINAL else "failed")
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
        last = receipt["at"]
        record = {"model": MODEL, "usage": row["usage"], "seconds": row["sec"]}
        require(cost(record) == row["peak"], "billing")
        records.append(record)
        calls[key] = record
    if trial == COMPACT:
        require(rows[0]["turn_error"] == "TUTOR_PROTOCOL_FAILURE", "browser refusal")
        require(rows[0]["pins"] == [108000, 119000], "refused input")
        return {
            **summary(records),
            "last": last,
            "failure": rows[0]["turn_error"],
            "visible_ms": None,
            "server_seconds": [round(rows[0]["turn"], 3)],
        }
    require(
        [r["pins"] for r in rows] == [[108000, 119000]] * 3 + [[], []], "pin selection"
    )
    require(
        [r["calculation"] for r in rows] == [False, False, False, True, False],
        "calculation",
    )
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
        "pins": [r["pins"] for r in rows],
        "calculation": [r["calculation"] for r in rows],
        "last": last,
        "playback": load(folder / "playback.json"),
        "server_seconds": [round(r["turn"], 3) for r in rows],
        "reason": [r["reason"] for r in rows],
    }


def evaluate(root, trial):
    require(not (root / "halt").exists(), "batch stopped")
    folder = root / "holdout"
    plan = load(root / "trial/plan")
    require(plan["git"] == trial.git and plan["build"] == trial.build, "candidate")
    require(
        plan["freeze"] == sha((folder / "freeze.sha256").read_bytes()) == trial.freeze,
        "materials",
    )
    for filename in ("freeze.sha256", "materials.sha256", "quality.sha256"):
        verify_manifest(folder / filename)
    calls, batches = reconcile(root, trial)
    require(
        len([*root.glob("*/*.intent")]) == len(calls) + trial.web_calls,
        "unaccounted send",
    )
    require(
        trial == FINAL
        or batches["factor"]["calls"] == 22
        and batches["isolate"]["calls"] == 11,
        "development",
    )
    comparison = compare(root, calls, trial)
    web = browser(root / "web", calls, batches["trial"]["last"], trial)
    hashes = {
        p.name: sha(p.read_bytes()) for p in [root / "key.json", *folder.glob("*.json")]
    }
    hashes["delivery"] = sha(
        "".join(
            sha(p.read_bytes()) for p in sorted((root / "trial").glob("*.result"))
        ).encode()
    )
    return calls, {
        "candidate": plan["git"],
        "provider_fingerprint_excluding_browser": "73542ed2c8053d571c85d712aa4ac397",
        "tutor_digest": plan["build"],
        "freeze": plan["freeze"],
        "batches": batches,
        "development": {
            p.parent.name + "." + p.stem: {
                "seconds": load(p)["seconds"],
                "output": load(p)["usage"]["completion_tokens"],
                "outcome": load(p.with_suffix(".result"))["outcome"],
            }
            for name in ("factor", "isolate")
            for p in (root / name).glob("*.receipt")
        },
        "comparison": comparison,
        "web": web,
        "total": summary(list(calls.values())),
        "request_set": sha("\n".join(sorted(calls)).encode()),
        "hashes": hashes,
        "peak_nano_usd_per_token": {MODEL: RATES},
    }


def main(first, second):
    require(build_digest() == FINAL.build, "final Tutor identity")
    earlier, a = evaluate(first, COMPACT)
    later, b = evaluate(second, FINAL)
    # Both runs took place after the peak window closed at 10:00 UTC.
    for packet in (a, b):
        start = min(info["start"] for info in packet["batches"].values())
        end = packet["web"]["last"]
        require(
            start // 86400 == end // 86400 and start % 86400 >= 10 * 3600,
            "pricing interval",
        )
    require(not earlier.keys() & later.keys(), "duplicate request across candidates")
    require(a["web"]["last"] < b["batches"]["trial"]["start"], "overlapping batches")
    return {
        "off_peak_estimated_nano_usd": (
            a["total"]["peak_nano_usd"] + b["total"]["peak_nano_usd"]
        )
        // 2,
        "compact": a,
        "final": b,
        "total": summary([*earlier.values(), *later.values()]),
    }


if __name__ == "__main__":
    print(
        json.dumps(
            main(Path(sys.argv[1]), Path(sys.argv[2])),
            sort_keys=True,
            indent=2,
            ensure_ascii=False,
        )
    )
