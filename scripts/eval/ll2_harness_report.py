"""Reconcile P3.1 without credentials, provider calls or publishing learner content."""

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from types import SimpleNamespace

from lecturelens_real_eval.tutor.course import CourseTutor
from lecturelens_real_eval.tutor.course_reply import LessonReply, checked_text
from lecturelens_real_eval.tutor.flash_ledger import build_digest
from lecturelens_real_eval.tutor.flash_provider import RATES
from lecturelens_real_eval.tutor.light import source_only

RELEASE = "83a6aee4f60d778de20692615b599d6652c56d16"
BUILD = "f53ff00b35efdcdcf585d71c099101af6fbab6098f6d2012db59a24221715c3b"
# Ruff restored one blank line after the trial. Keep the original grant identity.
FORMATTED = "53625d6cf945d3d2f3f3398a7c08efbc995030f0d82670d704a6149fc7efed61"
BASE = "53b0331db3ed820214a49d25f99b5508b0c5c246"
HOLD = "27d3fe2aa450ff1a56a625c8acde1752827a9b4e"
COURSES = ("tries", "http", "sql")
ARMS = "DRBN"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def millis(stamp):
    h, m, s, ms = map(int, re.split("[:,]", stamp))
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def subtitles(path):
    for cue in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        _, interval, *words = cue.strip().splitlines()
        if not words:
            continue
        start, end = map(millis, interval.split(" --> "))
        yield {
            "source_type": "SUBTITLE",
            "text": " ".join(words),
            "start_ms": start,
            "end_ms": end,
            "evidence_id": sha(cue.encode()),
        }


class Timeline:
    def __init__(self, rows):
        self.rows = rows

    def read(self, scope, mode):
        require(mode == "TUTOR_TIMELINE", "Unexpected retrieval")
        return {"complete": True, "evidence": self.rows}


def verify_pair(folder, rows, key, question, check, receipts):
    runtime = CourseTutor(SimpleNamespace(engine="light"), Timeline(rows))
    turn = {
        "learner_text": question,
        "ordinal": 1,
        "anchor_ms": None,
        "passage_only": False,
        "socratic": check,
        "checkpoint": {"binding": None},
    }
    state = runtime.prepare({}, turn, [])
    turn["checkpoint"] = state
    body = runtime.before_dispatch({}, state)
    require(
        body == (folder / f"{key}N.body").read_bytes(), f"Changed release wire {key}"
    )
    require(state["evidence"] == rows, f"Incomplete speech {key}")
    if key + "N" in receipts:
        result = receipts[key + "N"]
        reply, quotes, _ = checked_text(
            result["raw_content"], rows, turn, protocol=state["lesson_protocol"]
        )
        LessonReply.model_validate({k: reply[k] for k in ("outcome", "text")})
        require(not source_only(reply["text"], rows), key)
        require(
            (reply["outcome"], len(quotes)) == (result["outcome"], result["citations"]),
            key,
        )
    configs = []
    messages = {}
    for arm in ARMS:
        payload = load(folder / f"{key}{arm}.body")
        messages[arm] = payload.pop("messages")
        configs.append(payload)
    require(all(c == configs[0] for c in configs), f"Inference settings differ {key}")
    require(messages["D"] == [{"role": "user", "content": question}], key)
    data = {arm: json.loads(messages[arm][1]["content"]) for arm in "BN"}
    require(all(d["learner_question"] == question for d in data.values()), key)
    speech = [r[-1] for r in data["B"]["speech"]]
    require(speech == [r[-1] for r in data["N"]["speech"]], key)
    reference = "课程原文：\n" + "\n".join(speech) + "\n\n" + question
    require(messages["R"] == [{"role": "user", "content": reference}], key)
    return configs[0]


def usage(records):
    items = [r["usage"] for r in records]
    p, c, h = (
        sum(u.get(k, 0) for u in items)
        for k in ("prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens")
    )
    peak = (
        h * RATES["prompt_cache_hit_tokens"]
        + (p - h) * RATES["prompt_cache_miss_tokens"]
        + c * RATES["completion_tokens"]
    )
    return {
        "sends": len(items),
        "prompt": p,
        "completion": c,
        "known_hits": h,
        "unknown_cache_calls": sum("prompt_cache_hit_tokens" not in u for u in items),
        "peak_estimate_usd": peak / 1e9,
    }


def stats(items):
    return dict(
        **usage(items),
        median_s=round(median(i["seconds"] for i in items), 4),
        max_s=max(i["seconds"] for i in items),
        rejected=sum("rejected" in i for i in items),
    )


def compare(records, names):
    return {arm: stats([records[n + arm] for n in names]) for arm in ARMS}


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def main(folder):
    require(
        build_digest() in {BUILD, FORMATTED}, "Run at the frozen P3.1 Tutor revision"
    )
    receipts = {}
    for path in folder.glob("*.intent"):
        intent = load(path)
        key = intent["id"]
        r = load(folder / f"{key}.receipt")
        require(
            key not in receipts
            and path.stem == sha((folder / f"{key}.body").read_bytes()),
            key,
        )
        require(
            intent.items() <= r.items() and path.stem == r["sha"] and not r["error"],
            key,
        )
        require(
            r["end"] >= r["at"]
            and r["usage"]["total_tokens"]
            == r["usage"]["prompt_tokens"] + r["usage"]["completion_tokens"],
            key,
        )
        receipts[key] = r
    require(
        len(receipts) == len(list(folder.glob("*.receipt"))) == 187,
        "Unsettled local requests",
    )
    require(
        len({r["provider_id"] for r in receipts.values()}) == len(receipts),
        "Duplicate provider ID",
    )
    browser = load(folder / "browser/reconciled.json")
    journal = folder / "browser"
    events = [
        json.loads(line) for line in (journal / "ledger.jsonl").read_text().splitlines()
    ]
    require(
        [e for e in events if e["event"] == "received"] == browser["java"],
        "Preparation journal",
    )
    require(
        sorted(e["sha"] for e in events if e["event"] == "send")
        == sorted(r["sha"] for r in browser["java"]),
        "Unsettled preparation",
    )
    for row in browser["java"]:
        require(
            sha((journal / (row["sha"] + ".response")).read_bytes())
            == row["response_sha"],
            "Java",
        )
    require(
        {p.stem for p in journal.glob("*.intent")}
        == {r["sha"] for r in browser["tutor"]},
        "Tutor",
    )
    for row in browser["tutor"]:
        receipt = load(journal / (row["sha"] + ".receipt"))
        require(
            receipt["usage"]["total_tokens"] == row["usage"]["total_tokens"],
            "Tutor charge",
        )
    calls = [r for k in ("java", "tutor", "study") for r in browser[k]]
    require(
        len(calls) == 25
        and len({r["sha"] for r in [*calls, *receipts.values()]}) == 212,
        "Collision",
    )
    require(
        all(not r.get("error") and r.get("status", 200) == 200 for r in calls),
        "Browser error",
    )
    require(
        len({r["fingerprint"] for r in [*receipts.values(), *browser["tutor"]]}) == 1,
        "Model drift",
    )
    web = [
        json.loads(line)
        for line in (folder / "web-timeline.private").read_text().splitlines()
    ]
    records = dict(receipts)
    latency = []
    configs = []
    for name in (*COURSES, "web"):
        questions = load(folder / f"{name}.json")
        require(len(questions) == (3 if name == "web" else 8), name)
        rows = (
            web[0]["evidence"]
            if name == "web"
            else list(subtitles(folder / f"{name}.srt"))
        )
        for i, q in enumerate(questions, 1):
            key = f"{name}{i}"
            configs.append(verify_pair(folder, rows, key, q, i == 8, receipts))
            require(receipts[key + "B"]["version"] == BASE, key)
            if name == "web":
                r = web[i - 1]
                require(
                    r["sha"] == sha((folder / f"{key}N.body").read_bytes())
                    and any(
                        x["sha"] == r["sha"] and x["usage"] == r["usage"]
                        for x in browser["tutor"]
                    ),
                    key,
                )
                records[key + "N"] = {
                    "seconds": r["sec"],
                    "usage": r["usage"],
                    "citations": r["cnt"],
                }
                path = ("01-simple", "15-get", "16-ok")[i - 1]
                latency.append(
                    {
                        "turn_s": r["turn"],
                        "visible_ms": int(
                            (folder / f"browser/{path}.latency").read_text()
                        ),
                    }
                )
            else:
                rev = RELEASE if name == "sql" else HOLD
                require(receipts[key + "N"]["version"] == rev, key)
    require(all(c == configs[0] for c in configs), "Config changed")
    require(
        configs[0]
        == {
            "model": "deepseek-flash",
            "thinking": {"type": "disabled"},
            "response_format": {"type": "text"},
            "temperature": 0.2,
            "max_tokens": 4096,
            "stream": False,
        },
        "Not the frozen inference configuration",
    )
    batches = {}
    for name, pattern in [
        ("dev", "dev.[DRBSPC]"),
        ("coach", "coach.[BC]"),
        ("iteration", "(dev|coach).N"),
        ("order", "coach.F"),
        ("hold", "(tries|http).*"),
        ("memory", "memory.*"),
        ("release", "sql.*"),
        ("web_pair", "web.*"),
    ]:
        items = [r for k, r in receipts.items() if re.fullmatch(pattern, k)]
        batches[name] = dict(
            **usage(items),
            start=iso(min(r["at"] for r in items)),
            end=iso(max(r["end"] for r in items)),
        )
    require(
        sum(b["sends"] for b in batches.values()) == len(receipts), "Unassigned send"
    )
    paired = [f"{n}{i}" for n in COURSES for i in range(1, 9)]
    simple = [k for k in paired if k[-1] in "123"]
    webkeys = [f"web{i}" for i in range(1, 4)]
    return {
        "release": RELEASE,
        "digest": BUILD,
        "inference": configs[0],
        "material_sha256": {
            n: sha((folder / f"{n}.srt").read_bytes()) for n in COURSES
        },
        "total": usage([*receipts.values(), *calls]),
        "batches": batches,
        "browser": {k: usage(browser[k]) for k in ("java", "tutor", "study")},
        "rejected": {
            k: r["rejected"] for k, r in sorted(receipts.items()) if "rejected" in r
        },
        "ablation": {
            a: stats([records[f"dev{i}{a}"] for i in range(1, 8)]) for a in "DRBSPCN"
        },
        "simple": compare(records, simple),
        "all_pairs": compare(records, paired),
        "release_pairs": compare(records, paired[-8:]),
        "browser_pairs": compare(records, webkeys),
        "visible": latency,
        "items": {
            k: {
                "seconds": [records[k + a]["seconds"] for a in ARMS],
                "citations": [records[k + a]["citations"] for a in "BN"],
            }
            for k in paired + webkeys
        },
    }


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), ensure_ascii=False, indent=2))
