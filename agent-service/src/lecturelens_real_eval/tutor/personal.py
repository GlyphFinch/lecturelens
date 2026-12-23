"""Normal course conversations use the learner's own model, never a trial key."""

from psycopg.types.json import Jsonb

from lecturelens_agent.study.errors import StudyError
from lecturelens_agent.study.models import Bindings

from . import inquiry, learning
from .contracts import MAX_FRAMES
from .course_sections import sections
from .flash_provider import MODEL, RATES, FlashProvider, digest
from .store import HISTORY_PAGE, TutorStore

# Debits survive course deletion. Only the active session stores source material,
# messages and answers. The request hash is also used to reconcile uncertain sends.
SCHEMA = """
CREATE TABLE IF NOT EXISTS tutor_personal_call (
 turn_id text PRIMARY KEY, owner_id bigint NOT NULL, request_sha256 text NOT NULL,
 reserved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 dispatched_at timestamptz, status_code integer, received_at timestamptz,
 response_sha256 text, fingerprint text, usage jsonb, peak_nano_usd bigint,
 error_code text
);
-- The historical single request is step 1. Upgrade under initialize's
-- advisory lock, preserving every prior debit, including unresolved sends.
DO $migration$
BEGIN
 IF NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid='tutor_personal_call'::regclass
                AND attname='call_no' AND NOT attisdropped) THEN
   ALTER TABLE tutor_personal_call ADD COLUMN call_no integer NOT NULL DEFAULT 1 CHECK (call_no > 0),
     DROP CONSTRAINT tutor_personal_call_pkey, ADD PRIMARY KEY (turn_id,call_no),
     ADD UNIQUE (turn_id,request_sha256);
 END IF;
END $migration$;
CREATE INDEX IF NOT EXISTS tutor_personal_by_owner ON tutor_personal_call(owner_id, reserved_at);
CREATE INDEX IF NOT EXISTS tutor_personal_pending ON tutor_personal_call(owner_id) WHERE received_at IS NULL;
"""


class PersonalStore(TutorStore):
    supports_investigation = True

    def __init__(self, dsn, registry, daily_calls, *, transport=None):
        super().__init__(dsn, engine="light", experiment="personal-course-v1")
        if daily_calls < 1:
            raise ValueError("TUTOR_PERSONAL_DAILY_CALLS must be positive")
        self.registry = registry
        self.daily_calls = daily_calls
        self.transport = transport

    def initialize(self):
        super().initialize()
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(7812250)")
            if conn.execute("SELECT to_regclass('tutor_flash_trial') AS t").fetchone()["t"]:
                raise RuntimeError("TUTOR_PERSONAL_REQUIRES_SEPARATE_DATABASE")
            conn.execute(SCHEMA)
            conn.execute(learning.SCHEMA)

    def route(self, conn, owner):
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (owner,))
        row = conn.execute("SELECT bindings FROM agent_model_routing WHERE owner_id=%s", (owner,)).fetchone()
        if row:
            binding = Bindings.model_validate(row["bindings"]).decision
            if binding.connection_id and binding.model == MODEL:
                snapshot = self.registry.snapshot(conn, owner, binding)
                if snapshot["base_url"] in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}:
                    key = self.registry.unseal(snapshot["credential"])
                    if key:
                        return {k: snapshot[k] for k in ("connection_id", "version", "model")}, key
        raise StudyError("MODEL_TUTOR_ROUTE_REQUIRED", 422)

    def allowance(self, conn, owner):
        # A crash between cancelling a reserved turn and the dispatcher's
        # fail() can strand a debit with no worker left to close it. The wire
        # observer requires a committed dispatch mark before external I/O.
        # Never release a marked send, or infer non-delivery from its age.
        conn.execute(
            """UPDATE tutor_personal_call c SET received_at=clock_timestamp(),
                      error_code='TUTOR_NOT_DISPATCHED'
               WHERE owner_id=%s AND received_at IS NULL AND dispatched_at IS NULL
                 AND NOT EXISTS (SELECT FROM tutor_turn t JOIN tutor_session s USING(session_id)
                                 WHERE t.turn_id=c.turn_id AND s.owner_id=c.owner_id
                                   AND s.status='active' AND t.status IN ('queued','running'))""",
            (owner,),
        )
        # The UTC boundary never releases a pending charge. A new session or
        # deleted course cannot reset the daily allowance or an unknown result.
        row = conn.execute(
            """SELECT count(*) AS reserved, count(dispatched_at) AS dispatched,
                      count(peak_nano_usd) AS reported,
                      coalesce(sum((usage->>'total_tokens')::bigint), 0)::bigint AS tokens,
                      coalesce(sum(peak_nano_usd), 0)::bigint AS peak_nano_usd,
                      EXISTS (SELECT FROM tutor_personal_call WHERE owner_id=%s
                              AND received_at IS NULL) AS unsettled,
                      to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD') AS utc_date
               FROM tutor_personal_call
               WHERE owner_id=%s AND reserved_at >= date_trunc('day', now(), 'UTC')""",
            (owner, owner),
        ).fetchone()
        return {
            "remaining": max(0, self.daily_calls - row["reserved"]),
            "unsettled": row.pop("unsettled"),
            "today": row,
        }

    def command(self, command):
        if command.operation == "PLAN":
            return learning.command(self, command)
        if command.operation == "HISTORY":
            return self.history(command)
        result = super().command(command)
        if command.operation == "LIST":
            result["supports_history"] = True
            result["supports_continuation"] = True
        with self.connect() as conn:
            allowance = self.allowance(conn, command.owner_id)
            try:
                self.route(conn, command.owner_id)
                configured = True
            except StudyError:
                configured = False
        return result | {
            "provider_mode": "personal-flash",
            "personal": {
                "configured": configured,
                **allowance,
                "max_frames": MAX_FRAMES,
                "investigation_calls": inquiry.MAX_CALLS,
            },
        }

    def prior_question(self, conn, session, *, with_answer=False):
        # Exactly one ordinary exchange. Never follow another continuation,
        # inherit a coaching record, or trust a client-supplied answer or time.
        fields = ",t.answer,t.outcome,t.anchor_ms,t.citations" if with_answer else ""
        row = conn.execute(
            f"""SELECT t.session_id,t.turn_id,t.ordinal,t.learner_text,
                        t.checkpoint->'observed_ms' AS images,
                        t.checkpoint->'visual' AS selected_visual {fields}
                FROM tutor_turn t JOIN tutor_session s USING(session_id)
                WHERE t.turn_id=%s AND s.owner_id=%s AND s.course_id=%s AND s.revision=%s
                  AND s.engine=%s AND s.experiment=%s AND s.status='active'
                  AND t.status='completed' AND t.outcome IN ('answered','socratic_prompt')
                  AND t.checkpoint->>'guided' IS NULL AND t.answer IS NOT NULL
                  AND t.citations <> '[]'::jsonb FOR KEY SHARE OF t""",
            (
                session["prior_turn_id"],
                session["owner_id"],
                session["course_id"],
                session["revision"],
                self.engine,
                self.experiment,
            ),
        ).fetchone()
        if not row:
            raise StudyError("TUTOR_TURN_NOT_FOUND", 404)
        visual = row.pop("selected_visual") or {}
        if not with_answer and visual.get("frames_only"):
            row["frames_only"] = True
            if "frame_crop" in visual:
                row["frame_crop"] = visual["frame_crop"]
        return row

    def view(self, conn, session):
        data = super().view(conn, session)
        if session.get("prior_turn_id"):
            data["continuation"] = self.prior_question(conn, session)
        return data

    def history(self, command):
        # Use a turn id as the cursor. Even its timestamp must come from
        # this owner's current, filtered set. A stale or foreign cursor
        # cannot leak existence or silently restart at the newest question.
        with self.connect() as conn:
            self.fence(conn, command.model_dump())
            rows = conn.execute(
                """WITH visible AS NOT MATERIALIZED (
                       SELECT t.session_id,t.turn_id,t.ordinal,t.created_at,t.status,t.learner_text
                       FROM tutor_turn t JOIN tutor_session s USING(session_id)
                       WHERE s.owner_id=%(owner)s AND s.course_id=%(course)s AND s.revision=%(revision)s
                         AND s.status='active' AND s.engine=%(engine)s AND s.experiment=%(experiment)s
                         AND strpos(lower(t.learner_text),lower(%(query)s)) > 0
                   )
                   SELECT * FROM visible
                   WHERE %(before)s::text IS NULL OR (created_at,turn_id) <
                      (SELECT created_at,turn_id FROM visible WHERE turn_id=%(before)s)
                   ORDER BY created_at DESC, turn_id DESC LIMIT %(limit)s""",
                {
                    "owner": command.owner_id,
                    "course": command.course_id,
                    "revision": command.revision,
                    "engine": self.engine,
                    "experiment": self.experiment,
                    "before": command.history.before,
                    "query": command.history.query.strip(),
                    "limit": HISTORY_PAGE + 1,
                },
            ).fetchall()
        page = rows[:HISTORY_PAGE]
        return {"questions": page, "next_before": page[-1]["turn_id"] if len(rows) > HISTORY_PAGE else None}

    def initial_checkpoint(self, conn, command):
        binding, _ = self.route(conn, command.owner_id)
        guided = command.guided.identity() if command.guided else None
        if guided:
            scope = command.model_dump() | {"experiment": self.experiment, "engine": self.engine}
            # Reject a stale selection before consuming a conversation turn.
            # The worker still resolves the immutable source again at dispatch.
            learning.coaching_context(conn, scope, guided)
        state = {"phase": "ready", "binding": binding, "visual": command.visual, "guided": guided}
        if command.investigate:
            state["investigate"] = True
            state["call_limit"] = min(self.allowance(conn, command.owner_id)["remaining"], inquiry.MAX_CALLS)
        return state

    def purge_deleted(self):
        super().purge_deleted()
        with self.connect() as conn:
            if not conn.execute("SELECT to_regclass('evidence_index') AS t").fetchone()["t"]:
                return
            # Topic observations cascade with their selected immutable sources.
            # Receipt fingerprints have no FK so forget remains replay-safe.
            conn.execute("""DELETE FROM tutor_plan_receipt r USING evidence_index i
                            WHERE i.state='DELETED' AND r.owner_id=i.owner_id AND r.course_id=i.course_id""")

    @staticmethod
    def check_guided(conn, session, state):
        if guided := state.get("guided"):
            if guided.get("focus") == "adaptive":
                learning.coaching_context(conn, session, guided)
                return
            learning.topic_at(conn, session, guided["topic_id"], guided["expected_version"], lock=True)

    def reserve(self, conn, session, turn, state, request_sha):
        self.check_guided(conn, session, state)
        owner = session["owner_id"]
        binding, _ = self.route(conn, owner)
        if binding != state["binding"]:
            raise StudyError("MODEL_VERSION_CONFLICT")
        allowance = self.allowance(conn, owner)
        if allowance["unsettled"]:
            raise StudyError("TUTOR_FLASH_UNRESOLVED_CHARGE")
        if not allowance["remaining"]:
            raise StudyError("TUTOR_DAILY_LIMIT")
        conn.execute(
            "INSERT INTO tutor_personal_call(turn_id,owner_id,request_sha256,call_no) VALUES(%s,%s,%s,%s)",
            (turn["turn_id"], owner, request_sha, turn["model_calls"] + 1),
        )

    def dispatch(self, turn_id, state, body, timeout):
        request_sha = digest(body)
        with self.connect() as conn:
            session, turn = self.rows(conn, turn_id)
            self.fence(conn, session)
            if turn["status"] != "running" or turn["checkpoint"]["phase"] != "reserved":
                raise StudyError("TUTOR_TURN_STOPPED")
            binding, key = self.route(conn, session["owner_id"])
            if binding != state["binding"]:
                raise StudyError("MODEL_VERSION_CONFLICT")

        def observe(request, response=None, status=None, complete=False):
            if digest(request) != request_sha:
                raise StudyError("TUTOR_FLASH_WIRE_JOURNAL_MISMATCH")
            with self.connect() as conn:
                if response is None:
                    # Lock the consent version and turn in the same transaction
                    # as the mark authorizing external I/O. No send after withdrawal.
                    session, turn = self.rows(conn, turn_id)
                    self.fence(conn, session)
                    if turn["status"] != "running" or turn["checkpoint"]["phase"] != "reserved":
                        raise StudyError("TUTOR_TURN_STOPPED")
                    self.check_guided(conn, session, state)
                    updated = conn.execute(
                        """UPDATE tutor_personal_call SET dispatched_at=clock_timestamp()
                           WHERE turn_id=%s AND request_sha256=%s AND dispatched_at IS NULL
                           AND received_at IS NULL""",
                        (turn_id, request_sha),
                    )
                else:
                    updated = conn.execute(
                        """UPDATE tutor_personal_call SET status_code=%s, response_sha256=%s
                           WHERE turn_id=%s AND request_sha256=%s AND dispatched_at IS NOT NULL""",
                        (status, digest(response) if complete else None, turn_id, request_sha),
                    )
                if updated.rowcount != 1:
                    raise StudyError("TUTOR_FLASH_WIRE_JOURNAL_MISMATCH")

        provider = FlashProvider(key, transport=self.transport, observer=observe, structured=True)
        result = provider.complete(body, timeout)
        with self.connect() as conn:
            price = sum(result.usage[k] * r for k, r in RATES.items()) if result.usage else None
            updated = conn.execute(
                """UPDATE tutor_personal_call SET fingerprint=%s,usage=%s,peak_nano_usd=%s,error_code=%s,
                   received_at=CASE WHEN %s THEN clock_timestamp() END
                   WHERE turn_id=%s AND request_sha256=%s AND response_sha256=%s AND received_at IS NULL""",
                (
                    result.fingerprint,
                    Jsonb(result.usage) if result.usage else None,
                    price,
                    result.error,
                    price is not None,
                    turn_id,
                    request_sha,
                    result.response_sha256,
                ),
            )
            if updated.rowcount != 1:
                raise StudyError("TUTOR_FLASH_SETTLEMENT_CONFLICT")
        return result

    def fail(self, turn_id, code, stale=False):
        # The observer must commit dispatch before any external I/O. A reservation
        # with no such mark is a definite non-send. Preserve that debit for audit.
        with self.connect() as conn:
            conn.execute(
                """UPDATE tutor_personal_call SET error_code=%s,
                   received_at=CASE WHEN dispatched_at IS NULL THEN clock_timestamp() END
                   WHERE turn_id=%s AND received_at IS NULL""",
                (code, turn_id),
            )
        super().fail(turn_id, code, stale)

    @staticmethod
    def public_turn(row):
        turn = TutorStore.public_turn(row)
        if row["checkpoint"].get("investigate"):
            turn["investigate"] = True
            turn["checks"] = inquiry.public_checks(row)
        if guided := row["checkpoint"].get("guided"):
            turn.update(
                guided=guided,
                next_action=row["checkpoint"].get("next_action"),
                observation=row["checkpoint"].get("observation"),
            )
            if turn["observation"] and row["checkpoint"].get("coaching_version"):
                turn.update(method_links=True, answer=turn["observation"]["text"])
        if visual := row["checkpoint"].get("visual"):
            turn.update(visual)
        if visual or guided:
            turn["observed_ms"] = row["checkpoint"].get("observed_ms", [])
            if region := row["checkpoint"].get("region"):
                turn["region"] = region
        if row["status"] == "completed":
            state = row["checkpoint"]
            turn.update(coverage=state["coverage"], missing=state.get("missing", []))
            if row["outcome"] == "answered" and (check := state.get("reference_check")):
                turn["reference_check"] = check["id"]
            # Only the local result is shown in the arithmetic card. The
            # model's explanation is neither its input nor its authority.
            if row["outcome"] == "answered" and state.get("calculation"):
                turn["calculation"] = state["calculation"]
            if state.get("needs_dialogue"):
                turn["needs_dialogue"] = True
            if visual and turn["observed_ms"]:
                # A caption can overlap a screen without being evidence for
                # any claim. Expose only its address, separate from citations.
                # The browser must re-read the original in the current revision.
                cited = {item["evidence_id"] for item in row["citations"]}
                turn["aligned_speech"] = [
                    {
                        "evidence_id": e["evidence_id"],
                        "start_ms": e["start_ms"],
                        "end_ms": e["end_ms"],
                        "cited": e["evidence_id"] in cited,
                    }
                    for e in state.get("evidence", [])
                    if e["source_type"] == "SUBTITLE"
                    and any(e["start_ms"] <= ms < e["end_ms"] for ms in turn["observed_ms"])
                ]
            if visual and len(turn["observed_ms"]) > 1:
                # The complete ordered selection is a comparison aid. Keep it
                # separate from the subset the model cited for its claims.
                frames = [
                    {k: e[k] for k in ("evidence_id", "start_ms", "end_ms", "source_type")}
                    for e in state.get("evidence", [])
                    if e["source_type"] == "FRAME"
                ]
                if [e["start_ms"] for e in frames] == turn["observed_ms"]:
                    turn["observed_frames"] = frames
            if state.get("lesson_map"):
                turn["lesson_map"] = True
                turn["sections"] = [
                    {"section_id": part.key, "heading": part.heading}
                    for part in sections(turn["turn_id"], turn["answer"], turn["citations"])
                ]
            # Local frame matching may scan captions the model never received.
            if state["coverage"] != "frames":
                for search in state.get("searches", ()):
                    if search.get("tool") == "timeline":
                        turn["transcript"] = {key: search[key] for key in ("included", "available")}
                        break
        return turn
