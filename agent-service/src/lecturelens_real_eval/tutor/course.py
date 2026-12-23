"""Course-wide evidence and learner-owned models on the existing Tutor journal."""

import json
from itertools import pairwise

from psycopg.types.json import Jsonb

from lecturelens_agent.study.errors import StudyError

from . import course_map, inquiry, temporal
from .coaching import COACH, COACHING_VERSION, checked_guidance, coaching_request
from .course_answer import checked_answer
from .course_context import (
    TIME,
    choose,
    course_data,
    digest_rows,
    encode,
    fallback_ids,
    related_speech,
    stated_times,
    timeline,
)
from .course_frames import IMAGE_TOKENS, model_input, read_frames, select_frames
from .course_navigation import course_queries, screen_search
from .course_passages import lesson_data
from .course_reply import (
    CHECK_PROTOCOL,
    INQUIRY_ANSWER,
    INQUIRY_CHECK,
    POINT_PROTOCOLS,
    PREVIOUS,
    PROTOCOL,
    SCREEN_ANSWER,
    SCREEN_CHECK,
    SCREEN_FORMATS,
    TEXT_PROTOCOLS,
    LessonReply,
    checked_text,
)
from .course_teaching import conversation, lesson_map, needs_reasoning, visual_reasoning
from .flash_provider import digest, output_limit, payload
from .learning import agenda, coaching_context
from .light import LIGHT_ABSTENTION, LightTutorRuntime
from .light_retrieval import focus_window


class CourseTutor(LightTutorRuntime):
    supports_frames = True
    supports_plan = True
    supports_history = True

    def agenda(self, request):
        return agenda(self.store, request)

    def command(self, command):
        if command.operation != "LOCATE":
            result = super().command(command)
            if command.operation == "LIST":
                result.update(supports_frame_search=True, supports_frames_only=True, supports_frame_crop=True)
            return result
        # Read-only preview of this question. No history, model binding,
        # session, journal reservation or image transfer through the Agent.
        scope = command.model_dump(include={"course_id", "owner_id", "revision"})
        self.authority.read(scope)
        turn = dict(
            anchor_ms=None,
            ordinal=1,
            passage_only=False,
            learner_text=command.text,
            checkpoint={"visual": command.visual},
        )
        rows, _, searches, _, _ = self.select(scope, turn, [])
        times = select_frames(command.visual, rows, command.text, [], searches, self.search_authority, scope)
        self.authority.read(scope)
        return {**scope, "frame_ms": times}

    def context(self, conn, session, turn):
        visual = turn["checkpoint"].get("visual") or {}
        if turn["passage_only"] or turn["checkpoint"].get("guided") or visual.get("frames_only"):
            return []
        # An abandoned or failed draft must never silently decide future assumptions.
        rows = conn.execute(
            """SELECT learner_text, answer, outcome, anchor_ms, citations, checkpoint->'observed_ms' AS images,
                      checkpoint->'visual'->'frames_only' AS frames_only, checkpoint->'investigate' AS investigated
               FROM tutor_turn
               WHERE session_id=%s AND ordinal<%s AND status='completed'
                 AND checkpoint->>'guided' IS NULL ORDER BY ordinal""",
            (session["session_id"], turn["ordinal"]),
        ).fetchall()
        if session.get("prior_turn_id"):
            # Old answers are conversational context only. References must be
            # resolved again against this turn's current, authorized evidence.
            prior = self.store.prior_question(conn, session, with_answer=True)
            rows.insert(0, {**prior, "selected_exchange": True})
        for row in rows:
            citations = row.pop("citations")
            row["cited"] = [c["evidence_id"] for c in citations]
            # Image numbers are local to a turn. Only a reverified full
            # frame can serve as the same observation in a later comparison.
            row["visual_ids"] = [c["evidence_id"] for c in citations if c["source_type"] == "FRAME"]
            row["frame_times"] = {
                c["evidence_id"]: c["start_ms"]
                for c in citations
                if c["source_type"] == "FRAME" and not c.get("region")
            }
            row["quotes"] = {c["evidence_id"]: c.get("quotes") for c in citations}
            row["quote_groups"] = {
                c["evidence_id"]: c["quote_groups"] for c in citations if c.get("quote_groups")
            }
        return rows

    def select(self, session, turn, history):
        at = turn["anchor_ms"]
        if turn["passage_only"]:
            ids, searches = focus_window(self.search_authority, session, at)
            return self.read_evidence(session, ids), at, searches, None, "passage"
        navigation, screens = {}, {}
        rows = timeline(self.search_authority, session, navigation=navigation, screens=screens)
        visual = turn["checkpoint"].get("visual") or {}
        question = turn["learner_text"]
        locate = visual.get("find_frames") and not TIME.search(question)
        if rows:
            screen_hits = (
                list(screen_search(screens, course_queries(question), speech=rows))
                if locate and screens
                else []
            )
            selected, at, searches = choose(
                rows,
                turn,
                history,
                self.search_authority,
                session,
                navigation=navigation,
                screen_hits=screen_hits,
            )
            searches.extend(screen_hits)
            observation = {"tool": "timeline", "available": len(rows), "included": len(selected)}
            if locate and turn["checkpoint"].get("investigate") and not visual.get("frame_ms"):
                observation["map"] = True
                # Part of the checkpoint. A previously issued look must still
                # run with the selection rules advertised to that model.
                observation["exact_look"] = True
                observation["adaptive_reasoning"] = 2
                if screens:
                    observation["screen_hash"] = digest_rows(sorted(screens.items()))
                    observation["captures"] = course_map.captures(screens, question, selected)
            if len(rows) != len(selected):
                # The gap is a property of selection, not elapsed time. A
                # silent pause alone does not indicate missing evidence.
                included = {row["evidence_id"] for row in selected}
                observation["after_gap"] = [
                    row["evidence_id"]
                    for previous, row in pairwise(rows)
                    if previous["evidence_id"] not in included and row["evidence_id"] in included
                ]
            searches.insert(0, observation)
            coverage = "transcript" if len(selected) == len(rows) else "windows"
            return selected, at, searches, digest_rows(rows), coverage
        if rows == []:
            # OCR can locate the slide, but teaching a learner from unverified
            # screen text without permission to send the pixels is unsafe.
            if not visual:
                raise StudyError("TUTOR_FRAME_REQUIRED")
            searches = list(screen_search(screens, course_queries(question))) if locate else []
            if locate and not searches:
                ids, observations = fallback_ids(self.search_authority, session, turn, history, [])
                hits = self.read_evidence(session, ids)
                times = [e["start_ms"] for e in hits if e["source_type"] == "OCR"]
                searches.extend([*observations, {"tool": "screen_search", "times": times}])
            return [], None, searches, digest_rows(rows), "frames"
        focus, observations = focus_window(self.search_authority, session, at) if at is not None else ([], [])
        ids, searches = fallback_ids(self.search_authority, session, turn, history, focus)
        hits = sorted(self.read_evidence(session, ids), key=lambda e: e["start_ms"])
        if locate:
            # Oversized timelines can still return individual OCR hits.
            screens.update({e["start_ms"]: e["text"] for e in hits if e["source_type"] == "OCR"})
            searches.extend(screen_search(screens, course_queries(question)))
        # The fallback must respect the same boundary as a complete timeline:
        # translated cues and screen text are locators, never speech evidence.
        selected = [e for e in hits if e["source_type"] == "SUBTITLE"]
        return selected, at, [*observations, *searches], None, "windows"

    def prepare(self, session, turn, history):
        visual = turn["checkpoint"].get("visual")
        frames_only = (visual or {}).get("frames_only", False)
        if turn["passage_only"] or frames_only:
            history = []
        guided = turn["checkpoint"].get("guided")
        crop = (visual or {}).get("frame_crop") or {}
        region = crop.get("region")
        frame_ids = crop.get("frame_ids", [])
        if guided:
            with self.store.connect() as conn:
                sources, record = coaching_context(conn, session, guided)
            history, at, timeline_hash, coverage = [], None, None, "plan"
            ids = [e["evidence_id"] for e in sources if e["source_type"] != "FRAME"]
            frames = [e for e in sources if e["source_type"] == "FRAME"]
            if frames:
                region = frames[0].get("region")
                if any(e.get("region") != region for e in frames):
                    raise StudyError("TUTOR_CITATION_MISMATCH")
            frame_ids = [e["evidence_id"] for e in frames]
            times = [e["start_ms"] for e in frames]
            searches = [{"tool": "selected_memory", "evidence_ids": ids}]
            if guided.get("focus") == "related":
                navigation = {}
                transcript = timeline(self.search_authority, session, navigation=navigation)
                if not transcript:
                    raise StudyError("LEARNING_SOURCE_UNAVAILABLE")
                timeline_hash = digest_rows(transcript)
                rows = related_speech(
                    transcript,
                    navigation,
                    ids,
                    record["student_reflection"],
                    turn["learner_text"],
                    turn["ordinal"],
                )
                additions = [r["evidence_id"] for r in rows if r["evidence_id"] not in ids]
                searches.append({"tool": "related_speech", "evidence_ids": additions})
            else:
                rows = self.read_evidence(session, ids)
        else:
            if frames_only and not visual["find_frames"]:
                rows, at, searches, timeline_hash, coverage = [], None, [], None, "frames"
            else:
                rows, at, searches, timeline_hash, coverage = self.select(session, turn, history)
            if turn["checkpoint"].get("investigate") and rows:
                # Pins and explicit timestamps are binding. The agent can add
                # frames only with separate automatic search consent.
                times = list((visual or {}).get("frame_ms", []))
                if visual and visual["find_frames"]:
                    times = list(dict.fromkeys([*times, *stated_times(turn["learner_text"])]))
                if len(times) > inquiry.MAX_FRAMES:
                    raise StudyError("TUTOR_FRAME_LIMIT")
            else:
                times = select_frames(
                    visual, rows, turn["learner_text"], history, searches, self.search_authority, session
                )
            if frames_only:
                # Speech may locate a frame locally, never cross this boundary
                # or become selectable evidence for the model's response.
                rows, at, coverage = [], None, "frames"
        if turn["checkpoint"].get("investigate"):
            limit = min(turn["checkpoint"]["call_limit"], session["max_calls"] - session["model_calls"])
            if limit < 2:
                raise StudyError("TUTOR_INVESTIGATION_BUDGET")
            state = dict(
                investigate=True,
                temporal=bool(visual and visual["find_frames"] and not times),
                visual=visual,
                steps=[],
                call_limit=limit,
                searches=searches,
                coverage=coverage,
                timeline_hash=timeline_hash,
                binding=turn["checkpoint"]["binding"],
                observed_ms=times,
                focus=at,
                frame_ids=[],
                region=None,
                guided=None,
            )
            return self.inquiry_step(state, turn, history, rows)
        data = (
            course_data(rows, turn, at, coverage)
            if guided
            else lesson_data(
                rows,
                turn,
                history,
                at,
                coverage,
                moments=times,
                after_gap=searches[0].get("after_gap", ()) if searches else (),
            )
        )
        if times:
            data["pinned_ms"] = visual["frame_ms"] if visual else times
            data["observed_ms"] = times
            searches.append({"tool": "frames", "times": times})
        guide = COACH
        protocol = None
        if not guided:
            protocol = CHECK_PROTOCOL if turn["socratic"] else PROTOCOL
            if times:
                protocol = SCREEN_CHECK if turn["socratic"] else SCREEN_ANSWER
            guide, data = conversation(data, turn)
        reason = not guided and needs_reasoning(turn, times, history)
        messages = [{"role": "system", "content": guide}, {"role": "user", "content": encode(data)}]
        layout = False
        if times and not guided:
            # A self-check must leave visible differences for the learner to find.
            layout = "diagram" if turn["socratic"] else ("single" if len(times) == 1 else "palette")
        return {
            "phase": "prepared",
            "lesson_protocol": protocol,
            "reason": reason,
            "compare_detail": bool(not guided and not region and len(times) == 2),
            "calculation": data.get("calculation"),
            "reference_check": data.get("reference_check"),
            "lesson_map": not guided and lesson_map(turn),
            "screen_layout": layout,
            "question_after_images": bool(times and not guided),
            "visual": visual,
            "guided": guided,
            "coaching_version": COACHING_VERSION if guided else None,
            "frame_ids": frame_ids,
            "prior_frames": {
                eid: ms
                for previous in history
                for eid, ms in previous.get("frame_times", {}).items()
                if ms in times
            },
            "region": region,
            "observed_ms": times,
            "abstention": LIGHT_ABSTENTION,
            "binding": turn["checkpoint"]["binding"],
            "selected": [e["evidence_id"] for e in rows],
            "evidence": rows,
            "searches": searches,
            "coverage": coverage,
            "timeline_hash": timeline_hash,
            "messages": messages,
            "reservation": len(payload(messages, structured=True, lesson_text=True, reason=reason))
            + output_limit(reason)
            + len(times) * IMAGE_TOKENS,
        }

    @staticmethod
    def inquiry_step(state, turn, history, speech):
        times = state["observed_ms"]
        data = lesson_data(
            speech,
            turn,
            history,
            state["focus"],
            state["coverage"],
            moments=times,
            after_gap=state["searches"][0].get("after_gap", ()) if state["searches"] else (),
        )
        index = state["searches"][0] if state["searches"] else {}
        if index.get("map"):
            data["map"] = True
            if index.get("exact_look"):
                data["exact_look"] = True
        if (
            state.get("temporal")
            and len(times) < inquiry.MAX_FRAMES
            and len(state["steps"]) + 1 < state["call_limit"]
        ):
            # An old frame at a current speech midpoint must have one
            # selectable name. Two aliases spent two slots on the same pixels.
            centers = {(start + end) // 2: ref for ref, start, end, _ in data["speech"]}
            data["reopen"] = {
                centers.get(ms, f"p{ms}"): ms
                for prev in history
                if not prev.get("frames_only") and not prev.get("selected_exchange")
                for ms in prev.get("frame_times", {}).values()
                if ms not in times
            }
            if index.get("map"):
                if not times:
                    course_map.compact(data)
                elif inquiry.refining(state):
                    step = state["steps"][-1]
                    anchors = step["probes"]["anchors"] if "probes" in step else step["anchors"]
                    course_map.refine(data, [*anchors, *times])
                if index.get("screen_hash"):
                    occupied = set(times).union(data["reopen"].values())
                    data["captures"] = {
                        centers.get(v[0], key): v
                        for key, v in index["captures"].items()
                        if v[0] not in occupied
                    }
            if times or data["reopen"]:
                data["nearby"] = inquiry.neighboring_times(data, set(times).union(data["reopen"].values()))
            if inquiry.refining(state):
                data["pending_ref"] = state["steps"][-1]["pending_ref"]
        if times:
            data["observed_ms"] = times
            data["pinned_ms"] = state["visual"]["frame_ms"]
        state = {**state, "native": True}
        # The model can answer while optional tools are still advertised.
        # Bind the policy to the locator, including on checkpoint recovery.
        if index.get("adaptive_reasoning") and times:
            reason = visual_reasoning(turn, times, data["dialogue"], state["steps"])
            data["review_visual"] = True
            if reason and index["adaptive_reasoning"] == 2:
                # Visual reasoning can produce parallel arithmetic requests.
                # Keep observation tools, but do not offer a batch calculator.
                state["visual_review"] = True
            tools = inquiry.functions(state, data)
        else:
            tools = inquiry.functions(state, data)
            reason = not tools and needs_reasoning(turn, times, history)
        return {
            **state,
            "phase": "prepared",
            "reason": reason,
            "tools": tools,
            "messages": inquiry.messages(state, data),
            "abstention": LIGHT_ABSTENTION,
            "lesson_protocol": INQUIRY_CHECK if turn["socratic"] else INQUIRY_ANSWER,
            "screen_layout": "single" if len(times) == 1 else "diagram",
            "calculation": data.get("calculation"),
            "reference_check": data.get("reference_check"),
            "prior_frames": {
                eid: ms for prev in history for eid, ms in prev.get("frame_times", {}).items() if ms in times
            },
            "evidence": speech,
            "selected": [e["evidence_id"] for e in speech],
        }

    def previous_calls(self, state):
        if not state.get("investigate"):
            return 0
        count = len(state["steps"])
        if not count < state["call_limit"] <= inquiry.MAX_CALLS:
            raise StudyError("TUTOR_INVESTIGATION_BUDGET")
        return count

    def next_generation(self, session, turn, state, history):
        if not state.get("investigate") or not (obs := inquiry.action(state, turn)):
            return None
        self.guard(session, turn)
        if turn["model_calls"] != self.previous_calls(state) + 1:
            raise StudyError("TUTOR_UNKNOWN_MODEL_OUTCOME")
        rows = self.unchanged(session, state)
        speech = [r for r in rows if r["source_type"] != "FRAME"]
        prior = [r["evidence_id"] for r in rows if r["source_type"] == "FRAME"]
        # A transient highlight can be the entire answer. Neither a stable
        # later screen nor a proposed replacement may consume its slot.
        exact = bool(state["searches"] and state["searches"][0].get("exact_look"))
        probes = None
        separate = (
            not exact
            and obs.get("exact") == "separate"
            and inquiry.locating(state)
            and len(obs["times"]) == inquiry.MAX_FRAMES
            and len(state["steps"]) + 2 < state["call_limit"]
        )
        if separate:
            # Preserve both distant endpoints without moving either across
            # a cut. Do not spend the last slot until the model sees them.
            anchors = obs["times"]
            obs["times"] = [anchors[0], anchors[-1]]
        elif (
            not exact
            and state.get("temporal")
            and inquiry.locating(state)
            and len(obs.get("times", [])) >= 2
            and not obs.get("reopened")
            and not obs.get("fine")
            and not obs.get("exact")
            and len(state["steps"]) + 2 < state["call_limit"]
        ):

            def read(group):
                self.guard(session, turn)
                return read_frames(self.search_authority, session, group)

            data = json.loads(state["messages"][-1]["content"])
            obs["times"], prior, probes = temporal.scan(data, obs["times"], read)
        elif state["steps"] and (previous_scan := state["steps"][-1].get("probes")):
            # Only one slot remains after a scan. A previously probed
            # instant must still resolve to the exact same pixels.
            for ms in obs.get("times", []):
                if ms in previous_scan["times"]:
                    prior.append(previous_scan["ids"][previous_scan["times"].index(ms)])
        times = [*state["observed_ms"], *obs.get("times", [])]
        searches = state["searches"].copy()
        mapping = searches and searches[0].get("map")
        # A pending middle address belongs to the current map. Keep its
        # alphabet stable until the model confirms or replaces it.
        defer = separate or (probes and len(probes["anchors"]) == inquiry.MAX_FRAMES)
        if obs["tool"] == "find" or (mapping and obs["tool"] == "look" and not defer):
            screens = {} if mapping and searches[0].get("screen_hash") else None
            full = timeline(self.search_authority, session, screens=screens)
            if not full or digest_rows(full) != state["timeline_hash"]:
                raise StudyError("COURSE_UNAVAILABLE_OR_CHANGED")
            if screens is not None and digest_rows(sorted(screens.items())) != searches[0]["screen_hash"]:
                raise StudyError("COURSE_UNAVAILABLE_OR_CHANGED")
            if obs["tool"] == "find":
                speech = inquiry.expand(speech, full, obs)
                if mapping and searches[0].get("screen_hash"):
                    hits = course_map.captures(screens, obs["term"])
                    searches[0] = {**searches[0], "captures": hits}
            else:
                speech = course_map.reading(full, times, state["focus"], history, turn["ordinal"])
            included = {r["evidence_id"] for r in speech}
            gaps = [
                b["evidence_id"]
                for a, b in pairwise(full)
                if a["evidence_id"] not in included and b["evidence_id"] in included
            ]
            searches[0] = {**searches[0], "included": len(speech), "after_gap": gaps}
        # Retain the decision and immutable observation bindings, not image
        # bytes, provider reasoning, or a second copy of the transcript.
        record = dict(
            request_sha=state["request_sha"],
            response=state["response"],
            observation=obs,
            selected=state["selected"],
            reason=state["reason"],
        )
        if probes:
            record["probes"] = probes
        if separate:
            record["anchors"] = anchors
        if defer:
            middle = (anchors if separate else probes["anchors"])[1]
            speech_map = json.loads(state["messages"][-1]["content"])["speech"]
            record["pending_ref"] = next(
                ref for ref, start, end, _ in speech_map if (start + end) // 2 == middle
            )
        fresh = {
            k: state[k]
            for k in (
                "investigate",
                "call_limit",
                "binding",
                "coverage",
                "timeline_hash",
                "focus",
                "visual",
                "region",
                "guided",
            )
        }
        if mapping and not defer:
            fresh["coverage"] = "transcript" if len(speech) == searches[0]["available"] else "windows"
        fresh.update(
            steps=[*state["steps"], record],
            observed_ms=times,
            frame_ids=[],
            temporal=state.get("temporal", False),
            inspected=prior,
            searches=[*searches, obs],
        )
        return self.inquiry_step(fresh, turn, history, speech)

    def verify_text(self, session, state):
        speech = [e for e in state["evidence"] if e["source_type"] != "FRAME"]
        ids = [e["evidence_id"] for e in speech]
        if not state["timeline_hash"]:
            selected = self.read_evidence(session, ids)
        else:
            screen_hash = state["searches"][0].get("screen_hash") if state.get("searches") else None
            screens = {} if screen_hash else None
            rows = timeline(self.search_authority, session, screens=screens)
            if screen_hash and digest_rows(sorted(screens.items())) != screen_hash:
                raise StudyError("COURSE_UNAVAILABLE_OR_CHANGED")
            if rows is None or digest_rows(rows) != state["timeline_hash"]:
                raise StudyError("COURSE_UNAVAILABLE_OR_CHANGED")
            by_id = {e["evidence_id"]: e for e in rows}
            selected = [by_id.get(eid) for eid in ids]
        if selected != speech:
            raise StudyError("TUTOR_CITATION_MISMATCH")
        return selected

    def before_dispatch(self, session, state):
        # Serialized checkpoints hold an ordered list of scoped frame digests.
        # Only this stack frame owns the transient multimodal wire body.
        visual = state.get("visual") or {}
        if crop := visual.get("frame_crop"):
            if (
                not visual.get("frames_only")
                or state.get("region") != crop["region"]
                or state.get("frame_ids") != crop["frame_ids"]
                or state.get("observed_ms") != visual["frame_ms"]
                or state["evidence"]
            ):
                raise StudyError("TUTOR_CITATION_MISMATCH")
        speech = self.verify_text(session, state)
        if speech != state["evidence"] or [e["evidence_id"] for e in speech] != state["selected"]:
            raise StudyError("TUTOR_CITATION_MISMATCH")
        images = []
        if times := state.get("observed_ms"):
            frames, images = read_frames(
                self.search_authority, session, times, expected_ids=state.get("frame_ids")
            )
            if (
                state.get("inspected")
                and [f["evidence_id"] for f in frames[: len(state["inspected"])]] != state["inspected"]
            ):
                raise StudyError("TUTOR_CITATION_MISMATCH")
            observed = {frame["evidence_id"]: frame["start_ms"] for frame in frames}
            if any(observed.get(eid) != ms for eid, ms in state.get("prior_frames", {}).items()):
                raise StudyError("TUTOR_CITATION_MISMATCH")
            if (state.get("guided") or state.get("region")) and state["frame_ids"] != [
                e["evidence_id"] for e in frames
            ]:
                raise StudyError("TUTOR_CITATION_MISMATCH")
            state["evidence"] = [*speech, *frames]
            state["selected"] = [e["evidence_id"] for e in state["evidence"]]
        messages = state["messages"]
        if guided := state.get("guided"):
            with self.store.connect() as conn:
                sources, record = coaching_context(conn, session, guided)
                # A diagnostic answer only makes sense with the question that
                # elicited it. Never import ordinary discussion, another topic,
                # or guidance from before a correction or review.
                # The learner can reply before opening a hint. A hidden
                # suggestion is never a premise for credit on their next step.
                discussion = conn.execute(
                    """SELECT learner_text AS question,
                              checkpoint->'next_action'->>'kind' AS activity,
                              checkpoint->'next_action'->>'text' AS next_step,
                              checkpoint->'observation' AS teaching
                       FROM tutor_turn WHERE session_id=%s AND status='completed' AND outcome='answered'
                         AND checkpoint->'guided'=%s ORDER BY ordinal""",
                    (session["session_id"], Jsonb(guided)),
                ).fetchall()
            for entry in discussion:
                signal = entry.pop("teaching") or {}
                if guided.get("focus") == "adaptive" and signal.get("finding"):
                    entry.update({k: signal[k] for k in ("finding", "skill", "move")})
                    if signal["finding"] == "stuck":
                        entry["shown_hint"] = signal["text"]
            original = {e["evidence_id"] for e in sources}
            if guided.get("focus") == "related":
                # The timeline digest is checked again by verify_text. Only a
                # related-note request may use speech outside the saved links.
                if (
                    not state.get("timeline_hash")
                    or images
                    or original != set(state["searches"][0]["evidence_ids"])
                    or not original <= set(state["selected"])
                    or set(state["selected"]) - original != set(state["searches"][1]["evidence_ids"])
                ):
                    raise StudyError("TUTOR_CITATION_MISMATCH")
            elif set(state["selected"]) != original:
                raise StudyError("TUTOR_CITATION_MISMATCH")
            if any(e.get("region") != state.get("region") for e in sources if e["source_type"] == "FRAME"):
                raise StudyError("TUTOR_CITATION_MISMATCH")
            system, user = messages
            system, data = coaching_request(system, json.loads(user["content"]), record, discussion, state)
            messages = [system, {**user, "content": encode(data)}]
        protocol = state.get("lesson_protocol")
        hues = []
        if state.get("investigate"):
            if images:
                messages, image_bytes = inquiry.multimodal(messages, images, state["observed_ms"])
            else:
                image_bytes = 0
            body = payload(messages, structured=True, reason=state["reason"], tools=state.get("tools"))
        else:
            body, image_bytes = model_input(
                messages,
                images,
                lesson_text=(bool(guided) and state.get("adaptive_version") not in (3, 4))
                or (protocol in TEXT_PROTOCOLS and protocol not in SCREEN_FORMATS),
                screen_json=protocol in SCREEN_FORMATS,
                mark_images=protocol in TEXT_PROTOCOLS and protocol != PREVIOUS,
                method_images=bool(guided),
                layout=state.get("screen_layout", False),
                question_after_images=state.get("question_after_images", False),
                region=state.get("region"),
                fill_hues=hues,
                reason=state.get("reason", False),
                compare_detail=state.get("compare_detail", False),
            )
            if hues:
                state["fill_hues"] = hues
        # Include the actual per-image captions and any refreshed coaching
        # instructions. Base64 data URLs are ASCII and unescaped on this wire.
        # The visual token reservation replaces just those URL bytes.
        state["reservation"] = (
            len(body)
            - image_bytes
            + output_limit(state.get("reason", False))
            + len(state["observed_ms"]) * IMAGE_TOKENS
        )
        state["request_sha"] = digest(body)
        return body

    def unchanged(self, session, state):
        current = self.verify_text(session, state)
        if times := state.get("observed_ms"):
            frames, _ = read_frames(
                self.search_authority, session, times, expected_ids=state.get("frame_ids")
            )
            current.extend(frames)
        if current != state["evidence"] or [e["evidence_id"] for e in current] != state["selected"]:
            raise StudyError("TUTOR_CITATION_MISMATCH")
        return current

    def reserve_generation(self, conn, session, turn, state):
        self.reserve_call(conn, session, turn, state["reservation"])
        self.store.reserve(conn, session, turn, state, state["request_sha"])

    def dispatch_input(self, turn, state, timeout, transient):
        if digest(transient) != state["request_sha"]:
            raise StudyError("TUTOR_FLASH_WIRE_JOURNAL_MISMATCH")
        result = self.store.dispatch(turn["turn_id"], state, transient, timeout)
        return {"content": result.raw_content, "error": result.error, "usage": result.usage or {}}

    def publish(self, turn_id, state):
        if state["selected"]:
            response = state["response"]
            if response["error"]:
                raise StudyError(response["error"])
            with self.store.connect() as conn:
                session, turn = self.store.rows(conn, turn_id)
                self.guard(session, turn)
                record = None
                if guided := turn["checkpoint"].get("guided"):
                    _, record = coaching_context(conn, session, guided)
            proposal = response["content"], state["evidence"], turn
            if record is not None:
                reply, quotes, missing = checked_guidance(*proposal, record)
            elif state.get("lesson_protocol") in TEXT_PROTOCOLS:
                reply, quotes, missing = checked_text(*proposal, protocol=state["lesson_protocol"])
            else:
                # Pre-upgrade received checkpoints retain their exact quote contract.
                reply, quotes, missing = checked_answer(*proposal)
            state = {
                **state,
                "provider_content": response["content"],
                "needs_dialogue": reply.pop("needs_dialogue", False),
                "next_action": reply.pop("next_action", None),
                "observation": reply.pop("observation", None),
                "quote_groups": reply.pop("quote_groups", {}),
                "response": {**reply, "usage": response["usage"]},
                "quotes": quotes,
                "missing": missing,
            }
        super().publish(turn_id, state)

    def publication_committed(self, conn, turn_id):
        session, turn = self.store.rows(conn, turn_id)
        self.store.check_guided(conn, session, turn["checkpoint"])

    def reply_schema(self, state):
        if state.get("lesson_protocol") in POINT_PROTOCOLS:
            return LessonReply
        return super().reply_schema(state)

    def citation(self, row, state):
        eid = row["evidence_id"]
        result = {**row, "quotes": state["quotes"][eid]}
        if row["source_type"] == "FRAME" and state.get("region"):
            result["region"] = state["region"]
        if groups := state.get("quote_groups", {}).get(eid):
            result["quote_groups"] = groups
        return result
