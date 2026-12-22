"""Run journal and idempotent artifacts; PostgreSQL owns the execution lifecycle."""

import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .errors import StudyError as StudyError
from .failures import failure_category
from .learning_scope import ACTIVE_SQL, POLL_SQL, public_status, stored_status
from .model_evidence import single_turn_evidence

SCHEMA = """
CREATE TABLE IF NOT EXISTS study_session (
    session_id text PRIMARY KEY, owner_id bigint NOT NULL, course_id text NOT NULL,
    revision bigint NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS study_session_scope ON study_session(owner_id,course_id,created_at);
CREATE TABLE IF NOT EXISTS study_run (
    run_id text PRIMARY KEY, session_id text NOT NULL REFERENCES study_session,
    request_key text NOT NULL, goal text NOT NULL, status text NOT NULL DEFAULT 'queued',
    model_mode text NOT NULL, worker_token text, model_calls integer NOT NULL DEFAULT 0,
    tool_calls integer NOT NULL DEFAULT 0, reserved_tokens integer NOT NULL DEFAULT 0,
    deadline timestamptz, error_code text, created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz, UNIQUE(session_id,request_key)
);
CREATE UNIQUE INDEX IF NOT EXISTS study_one_active_run ON study_run(session_id)
    WHERE status IN ('queued','running','awaiting_approval');
ALTER TABLE study_run ADD COLUMN IF NOT EXISTS model_config jsonb;
ALTER TABLE study_run ADD COLUMN IF NOT EXISTS trial_hash text;
ALTER TABLE study_run ADD COLUMN IF NOT EXISTS learning_scope jsonb;
ALTER TABLE study_run ADD COLUMN IF NOT EXISTS practice_format text NOT NULL DEFAULT 'open';
CREATE UNIQUE INDEX IF NOT EXISTS study_one_active_scope_run ON study_run(session_id)
    WHERE status IN ('queued','running','awaiting_approval','queued_scoped_v1','running_scoped_v1','awaiting_approval_scoped_v1');
CREATE TABLE IF NOT EXISTS study_event (
    run_id text NOT NULL REFERENCES study_run ON DELETE CASCADE, sequence bigint NOT NULL,
    event_type text NOT NULL, payload jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(run_id,sequence), UNIQUE(run_id,event_type,payload)
);
ALTER TABLE study_event ADD COLUMN IF NOT EXISTS trace_detail jsonb;
CREATE TABLE IF NOT EXISTS study_tool_result (
    run_id text NOT NULL REFERENCES study_run ON DELETE CASCADE, call_id text NOT NULL,
    tool_name text NOT NULL, arguments jsonb NOT NULL, result jsonb NOT NULL,
    PRIMARY KEY(run_id,call_id)
);
CREATE TABLE IF NOT EXISTS study_artifact (
    artifact_id text PRIMARY KEY, run_id text NOT NULL UNIQUE REFERENCES study_run ON DELETE CASCADE,
    call_id text NOT NULL, content jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(run_id,call_id)
);
"""
TERMINAL = {"succeeded", "failed", "cancelled", "budget_exceeded"}

# Per-Run ceilings: a misbehaving model cannot loop or spend without limit. The
# token figure is a conservative byte-based reservation, deliberately generous
# for now so long-cue courses complete; call counts and the Run deadline are the
# effective loop guards.
RUN_RESERVED_TOKEN_LIMIT = 600_000
RUN_MODEL_CALL_LIMIT = 12
RUN_TOOL_CALL_LIMIT = 8


class RunStopped(Exception):
    pass


class BudgetExceeded(Exception):
    def __init__(self, reason=None, **details):
        self.diagnostics = {"reason": reason, **details} if reason else {}
        super().__init__(reason or "RUN_BUDGET_EXCEEDED")


def reservation_error(row, kind, tokens=0, **context):
    reason = (
        "model_calls"
        if kind == "model" and row["model_calls"] >= RUN_MODEL_CALL_LIMIT
        else "tool_calls"
        if kind == "tool" and row["tool_calls"] >= RUN_TOOL_CALL_LIMIT
        else "reserved_tokens"
        if row["reserved_tokens"] + tokens > RUN_RESERVED_TOKEN_LIMIT
        else None
    )
    if reason:
        return BudgetExceeded(
            reason,
            kind=kind,
            requested_tokens=tokens,
            reserved_tokens=row["reserved_tokens"],
            remaining_tokens=max(0, RUN_RESERVED_TOKEN_LIMIT - row["reserved_tokens"]),
            token_limit=RUN_RESERVED_TOKEN_LIMIT,
            model_calls=row["model_calls"],
            model_call_limit=RUN_MODEL_CALL_LIMIT,
            tool_calls=row["tool_calls"],
            tool_call_limit=RUN_TOOL_CALL_LIMIT,
            **context,
        )
    return None


class StudyStore:
    def __init__(self, dsn, model_resolver=None, *, trial=None):
        self.trial = trial
        self.trial_hash = trial.grant_hash if trial else None
        self.dsn = dsn
        self.model_resolver = model_resolver

    def connect(self, **kwargs):
        from .connections import execution_connection

        scope = execution_connection.get()
        if scope is not None and scope[0] is self and not kwargs:
            return scope[1].borrow()
        # Explicit autocommit connections include the Session advisory lock;
        # they must retain their dedicated connection and lifetime.
        return psycopg.connect(self.dsn, connect_timeout=5, row_factory=dict_row, **kwargs)

    @contextmanager
    def execution_connections(self):
        from .connections import RunConnection, execution_connection

        lease = RunConnection(
            lambda: psycopg.connect(self.dsn, connect_timeout=5, row_factory=dict_row, autocommit=True)
        )
        context = execution_connection.set((self, lease))
        try:
            yield
        finally:
            execution_connection.reset(context)
            lease.close()

    def initialize(self):
        from .attempts import SCHEMA as ATTEMPT_SCHEMA
        from .feedback_store import SCHEMA as FEEDBACK_SCHEMA

        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(7812250)")
            conn.execute(SCHEMA)
            conn.execute(ATTEMPT_SCHEMA)
            conn.execute(FEEDBACK_SCHEMA)
            from .approval import SCHEMA as APPROVAL_SCHEMA

            conn.execute(APPROVAL_SCHEMA)
            from .learning_scope import SCHEMA as SCOPE_SCHEMA

            conn.execute(SCOPE_SCHEMA)
            from .flashcards import SCHEMA as CARD_SCHEMA

            conn.execute(CARD_SCHEMA)
            from .choice import SCHEMA as CHOICE_SCHEMA

            conn.execute(CHOICE_SCHEMA)
            if self.trial:
                self.trial.initialize(conn)

    def model_snapshot(self, conn, command, mode, fmt):
        if self.trial:
            self.trial.admit(conn, command, fmt)
        if mode == "real" and self.model_resolver:
            config = self.model_resolver(command.owner_id)
            return Jsonb(config) if config else None
        return None

    @staticmethod
    def _session(conn, command):
        row = conn.execute(
            """SELECT * FROM study_session WHERE session_id=%s AND owner_id=%s
                              AND course_id=%s AND revision=%s FOR UPDATE""",
            (command.session_id, command.owner_id, command.course_id, command.revision),
        ).fetchone()
        if not row:
            raise StudyError("SESSION_NOT_FOUND_OR_STALE", 404)
        return row

    @staticmethod
    def _guard_single_start(conn, command, mode, scope):
        # A new session or request key cannot reconcile an interrupted dispatch.
        # Serialize admission for this owner and course across browser tabs. The
        # hash is only a lock key, never the identity or authorization check.
        identity = (command.owner_id, command.course_id, command.revision)
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(identity),))
        rows = conn.execute(
            f"""SELECT r.status,r.error_code,
                       EXISTS(SELECT 1 FROM study_model_call m WHERE m.run_id=r.run_id
                              AND m.response IS NULL AND m.error IS NULL) AS pending
                FROM study_run r JOIN study_session s USING(session_id)
                WHERE s.owner_id=%s AND s.course_id=%s AND s.revision=%s
                  AND r.task_kind='practice' AND r.practice_format='single' AND r.model_mode=%s
                  AND btrim(r.goal)=%s AND
                    (CASE WHEN r.learning_scope->>'kind'='segments' THEN r.learning_scope END)
                    IS NOT DISTINCT FROM %s::jsonb
                  AND (r.status IN ({ACTIVE_SQL}) OR r.status IN ('failed','cancelled','budget_exceeded'))""",
            (
                *identity,
                mode,
                command.goal.strip(),
                Jsonb(scope) if scope and scope["kind"] == "segments" else None,
            ),
        ).fetchall()
        for row in rows:
            if public_status(row["status"]) in {"queued", "running", "awaiting_approval"}:
                raise StudyError("MODEL_PRACTICE_IN_PROGRESS")
            if row["pending"] or row["error_code"] in {
                "MODEL_TIMEOUT",
                "MODEL_UNAVAILABLE",
                "MODEL_OUTCOME_UNKNOWN",
            }:
                raise StudyError("MODEL_OUTCOME_UNKNOWN")

    def command(self, command, mode):
        with self.connect() as conn:
            if command.operation == "CREATE_SESSION":
                if not command.request_key:
                    raise StudyError("REQUEST_KEY_REQUIRED", 422)
                # Deterministic scoped ID makes an HTTP retry safe even if its response was lost.
                session = str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"study:{command.owner_id}:{command.course_id}:{command.revision}:{command.request_key}",
                    )
                )
                conn.execute(
                    "INSERT INTO study_session(session_id,owner_id,course_id,revision) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (session, command.owner_id, command.course_id, command.revision),
                )
                return {"session_id": session, "revision": command.revision, "mode": mode}
            if command.operation == "LIST":
                rows = conn.execute(
                    """SELECT session_id,revision,created_at FROM study_session
                    WHERE owner_id=%s AND course_id=%s AND revision=%s ORDER BY created_at DESC LIMIT 20""",
                    (command.owner_id, command.course_id, command.revision),
                ).fetchall()
                return {"sessions": rows, "mode": mode} | self.trial_status(conn, command)
            if command.operation in {"DUE_CARDS", "READ_CARD", "REVIEW_CARD"}:
                from .flashcards import card_command

                return card_command(self, conn, command)
            if command.operation in {"CHOICE_REVIEW", "REVIEW_SUMMARY"}:
                from .choice_review import choice_review

                return choice_review(conn, command)
            self._session(conn, command)
            if command.operation == "RUNS":
                rows = conn.execute(
                    "SELECT run_id,goal,status,created_at,learning_scope FROM study_run WHERE session_id=%s AND task_kind='practice' "
                    "ORDER BY created_at DESC LIMIT 20",
                    (command.session_id,),
                ).fetchall()
                return {"runs": [row | {"status": public_status(row["status"])} for row in rows]}
            if command.operation in {"START", "GENERATE_CARDS"}:
                cards = command.operation == "GENERATE_CARDS"
                if cards and (mode != "mock" or command.approval_required):
                    raise StudyError("FLASHCARDS_MOCK_ONLY")
                task_kind = "flashcards" if cards else "practice"
                practice_format = command.practice_format or "open"
                if practice_format == "choice" and (mode != "mock" or command.approval_required):
                    raise StudyError("CHOICE_MOCK_ONLY_WITHOUT_APPROVAL")
                if cards and command.goal is None:
                    command = command.model_copy(update={"goal": "从课程证据生成简短闪卡"})
                if not command.goal or not command.goal.strip() or not command.request_key:
                    raise StudyError("GOAL_AND_REQUEST_KEY_REQUIRED", 422)
                frozen_scope = (
                    command.learning_scope.model_dump() if command.learning_scope is not None else None
                )
                prior = conn.execute(
                    "SELECT * FROM study_run WHERE session_id=%s AND request_key=%s",
                    (command.session_id, command.request_key),
                ).fetchone()
                if prior:
                    if (
                        prior.get("learning_scope") != frozen_scope
                        or prior["goal"] != command.goal
                        or prior["task_kind"] != task_kind
                        or prior["practice_format"] != practice_format
                        or prior["approval_required"] != command.approval_required
                    ):
                        raise StudyError("REQUEST_KEY_CONFLICT")
                    return self._view(conn, prior)
                if conn.execute(
                    f"SELECT 1 FROM study_run WHERE session_id=%s AND status IN ({ACTIVE_SQL})",
                    (command.session_id,),
                ).fetchone():
                    raise StudyError("SESSION_BUSY")
                # Paired trials enforce their own stricter, account-wide admission before dispatch.
                if practice_format == "single" and not cards and not self.trial:
                    self._guard_single_start(conn, command, mode, frozen_scope)
                run_id = str(uuid.uuid4())
                config = self.model_snapshot(conn, command, mode, practice_format)
                row = conn.execute(
                    """INSERT INTO study_run(run_id,session_id,request_key,goal,model_mode,model_config,trial_hash,approval_required,learning_scope,status,task_kind,practice_format)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                    (
                        run_id,
                        command.session_id,
                        command.request_key,
                        command.goal,
                        mode,
                        config,
                        self.trial_hash,
                        command.approval_required,
                        Jsonb(frozen_scope) if frozen_scope is not None else None,
                        stored_status(
                            {
                                "learning_scope": frozen_scope,
                                "task_kind": task_kind,
                                "practice_format": practice_format,
                            },
                            "queued",
                        ),
                        task_kind,
                        practice_format,
                    ),
                ).fetchone()
                self._event(conn, run_id, "run_queued", {})
                return self._view(conn, row)
            if command.run_id:
                run = conn.execute(
                    "SELECT * FROM study_run WHERE run_id=%s AND session_id=%s FOR UPDATE",
                    (command.run_id, command.session_id),
                ).fetchone()
            else:
                run = conn.execute(
                    "SELECT * FROM study_run WHERE session_id=%s AND task_kind='practice' ORDER BY created_at DESC LIMIT 1 FOR UPDATE",
                    (command.session_id,),
                ).fetchone()
            if not run:
                if command.operation == "READ" and command.run_id is None:
                    return {"run": None, "mode": mode}
                raise StudyError("RUN_NOT_FOUND", 404)
            if command.operation == "DECIDE_APPROVAL":
                from .approval import decide

                decide(self, conn, run, command)
                run = conn.execute("SELECT * FROM study_run WHERE run_id=%s", (run["run_id"],)).fetchone()
                return self._view(conn, run)
            if command.operation == "START_FEEDBACK":
                question = conn.execute(
                    "SELECT content FROM study_artifact WHERE artifact_id=%s AND run_id=%s",
                    (command.artifact_id, run["run_id"]),
                ).fetchone()
                if (
                    question
                    and command.question_index < len(question["content"]["questions"])
                    and question["content"]["questions"][command.question_index].get("kind") == "choice"
                ):
                    raise StudyError("CHOICE_USES_PROGRAM_JUDGMENT", 422)
                from .feedback_store import start_feedback

                return start_feedback(self, conn, run, command, mode)
            if command.operation in {"SAVE_FEEDBACK_NOTE", "FEEDBACK_NOTES"}:
                from .feedback_store import feedback_note

                return feedback_note(self, conn, run, command)
            if command.operation in {"SAVE_ATTEMPT", "ATTEMPT_HISTORY", "MISTAKE_CARD"}:
                from .attempts import attempt_command

                return attempt_command(self, conn, run, command)
            if command.operation == "CANCEL":
                if run["status"] not in TERMINAL:
                    self._finish(conn, run["run_id"], "cancelled", "USER_CANCELLED")
                    run["status"], run["error_code"] = "cancelled", "USER_CANCELLED"
            if command.operation == "ANSWERS":
                if run["status"] != "succeeded":
                    raise StudyError("ARTIFACT_NOT_READY")
                artifact = conn.execute(
                    "SELECT content FROM study_artifact WHERE run_id=%s", (run["run_id"],)
                ).fetchone()
                if not artifact:
                    raise StudyError("ARTIFACT_NOT_READY")
                from .choice import public_question

                return {
                    "questions": [
                        public_question(q) if q.get("kind") == "choice" else q
                        for q in artifact["content"]["questions"]
                    ]
                }
            if command.operation == "EVENTS":
                rows = conn.execute(
                    "SELECT sequence,event_type,payload FROM study_event WHERE run_id=%s AND sequence>%s "
                    "AND event_type NOT IN ('node_started','node_finished','node_failed','evidence_started','evidence_finished','evidence_failed','replay_linked','read_attempt_reserved','read_attempt_succeeded') "
                    "ORDER BY sequence LIMIT 100",
                    (run["run_id"], command.after),
                ).fetchall()
                # Preserve sequence/cursor semantics; private diagnostics never enter SSE.
                for event in rows:
                    event["payload"] = {k: v for k, v in event["payload"].items() if k != "_trace"}
                return {"events": rows, "status": public_status(run["status"])}
            return self._view(conn, run) | self.trial_status(conn, command)

    def trial_status(self, conn, command):
        return {"study_trial": self.trial.summary(conn, command)} if self.trial else {}

    @staticmethod
    def _view(conn, row):
        from .approval import approval_view
        from .attempts import current_attempts
        from .feedback_store import enabled, feedback_runs, feedback_view, resend_blocked
        from .results import practice_results

        artifact = (
            conn.execute(
                "SELECT artifact_id,content FROM study_artifact WHERE run_id=%s", (row["run_id"],)
            ).fetchone()
            if row["status"] == "succeeded"
            else None
        )
        public = None
        if artifact:
            public = {**artifact["content"], "artifact_id": artifact["artifact_id"]}
            from .choice import public_question

            public["questions"] = [public_question(q) for q in public["questions"]]
        attempts = current_attempts(conn, artifact["artifact_id"]) if artifact else []
        return {
            "run": {
                k: row[k]
                for k in (
                    "run_id",
                    "session_id",
                    "goal",
                    "request_key",
                    "status",
                    "model_mode",
                    "model_calls",
                    "tool_calls",
                    "reserved_tokens",
                    "error_code",
                    "created_at",
                    "finished_at",
                    "task_kind",
                    "practice_format",
                    "approval_required",
                )
            }
            | {
                "status": public_status(row["status"]),
                **({"resend_blocked": resend_blocked(row)} if row["task_kind"] == "feedback" else {}),
                "learning_scope": row.get("learning_scope"),
                "model_selection": {
                    role: {key: config[key] for key in ("connection_id", "name", "version", "model")}
                    | {
                        "single_turn_evidence": single_turn_evidence(
                            config.get("single_turn_evidence"), config.get("version")
                        )
                    }
                    for role, config in (row.get("model_config") or {}).items()
                },
            },
            "approval": approval_view(conn, row),
            "artifact": public,
            "attempts": attempts,
            "practice_results": practice_results(
                conn, artifact["artifact_id"], len(public["questions"]), attempts
            )
            if artifact
            else [],
            "feedback_enabled": enabled(),
            "feedback": feedback_view(conn, row["run_id"]) if row["task_kind"] == "feedback" else None,
            "feedback_runs": feedback_runs(conn, artifact["artifact_id"]) if artifact else [],
        }

    @staticmethod
    def _event(conn, run_id, name, payload):
        # Caller locks the run row. Event sequence and effect commit together.
        detail = payload.get("_trace")
        public = {k: v for k, v in payload.items() if k != "_trace"}
        conn.execute(
            """INSERT INTO study_event(run_id,sequence,event_type,payload,trace_detail)
            SELECT %s,COALESCE(MAX(sequence),0)+1,%s,%s,%s FROM study_event WHERE run_id=%s
            ON CONFLICT DO NOTHING""",
            (run_id, name, Jsonb(public), Jsonb(detail) if detail is not None else None, run_id),
        )

    def recent_context(self, session_id, run_id):
        with self.connect() as conn:
            rows = conn.execute(
                """SELECT r.goal,a.artifact_id,a.content FROM study_run r
                JOIN study_artifact a USING(run_id) WHERE r.session_id=%s AND r.run_id<>%s
                AND r.status='succeeded' AND r.learning_scope IS NOT DISTINCT FROM
                    (SELECT learning_scope FROM study_run WHERE run_id=%s) ORDER BY r.created_at DESC LIMIT 2""",
                (session_id, run_id, run_id),
            ).fetchall()
            return [
                {
                    "goal": row["goal"],
                    "artifact_id": row["artifact_id"],
                    "title": row["content"]["title"],
                    "explanation": row["content"]["explanation"][:800],
                    "evidence_ids": row["content"]["evidence_ids"],
                }
                for row in reversed(rows)
            ]

    def candidates(self):
        with self.connect() as conn:
            return conn.execute(
                f"""SELECT r.*,s.owner_id,s.course_id,s.revision FROM study_run r JOIN study_session s USING(session_id)
                WHERE r.status IN ({POLL_SQL}) AND r.trial_hash IS NOT DISTINCT FROM %s
                ORDER BY r.created_at LIMIT 20""",
                (self.trial_hash,),
            ).fetchall()

    @contextmanager
    def execution_lock(self, session_id):
        # Session advisory lock is held by a dedicated *autocommit* connection, not a DB transaction.
        # A crashed process loses the connection; a merely slow worker cannot be fenced out and
        # then overwrite a newer LangGraph checkpoint after its external call returns.
        with self.connect(autocommit=True) as conn:
            acquired = conn.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s,7812251)) AS acquired", (session_id,)
            ).fetchone()["acquired"]
            try:
                yield acquired
            finally:
                if acquired:
                    conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s,7812251))", (session_id,))

    def claim(self, run_id, token, seconds):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM study_run WHERE run_id=%s FOR UPDATE", (run_id,)).fetchone()
            if (
                not row
                or row["trial_hash"] != self.trial_hash
                or row["status"] in TERMINAL
                or public_status(row["status"]) == "awaiting_approval"
            ):
                raise RunStopped()
            conn.execute(
                """UPDATE study_run SET status=%s,worker_token=%s,
                deadline=COALESCE(deadline,now()+(COALESCE(approval_seconds,%s) * interval '1 second')) WHERE run_id=%s""",
                (stored_status(row, "running"), token, seconds, run_id),
            )
            self._event(
                conn, run_id, "run_started" if public_status(row["status"]) == "queued" else "run_resumed", {}
            )

    @staticmethod
    def _active(conn, run_id, token):
        row = conn.execute("SELECT * FROM study_run WHERE run_id=%s FOR UPDATE", (run_id,)).fetchone()
        if not row or public_status(row["status"]) != "running" or row["worker_token"] != token:
            raise RunStopped()
        if row["deadline"] and datetime.now(timezone.utc) >= row["deadline"]:
            raise BudgetExceeded("deadline", deadline=row["deadline"].isoformat())
        return row

    def guard(self, run_id, token):
        with self.connect() as conn:
            return self._active(conn, run_id, token)

    def reserve(self, run_id, token, kind, tokens=0, *, key=None):
        with self.connect() as conn:
            row = self._active(conn, run_id, token)
            if (
                key
                and conn.execute(
                    "SELECT 1 FROM study_reservation WHERE run_id=%s AND kind=%s AND operation_key=%s",
                    (run_id, kind, key),
                ).fetchone()
            ):
                return
            if (
                key
                and conn.execute(
                    "SELECT 1 FROM study_event WHERE run_id=%s AND event_type='tool_started' "
                    "AND payload->>'call_id'=%s",
                    (run_id, key),
                ).fetchone()
            ):
                # Legacy checkpoints already charged the logical tool before journal keys existed.
                conn.execute("INSERT INTO study_reservation VALUES (%s,%s,%s)", (run_id, kind, key))
                return
            error = reservation_error(row, kind, tokens)
            if error:
                raise error
            column = "model_calls" if kind == "model" else "tool_calls"
            conn.execute(
                f"UPDATE study_run SET {column}={column}+1,reserved_tokens=reserved_tokens+%s WHERE run_id=%s",
                (tokens, run_id),
            )

            if key:
                conn.execute("INSERT INTO study_reservation VALUES (%s,%s,%s)", (run_id, kind, key))

    def tool_result(self, run_id, call_id):
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM study_tool_result WHERE run_id=%s AND call_id=%s", (run_id, call_id)
            ).fetchone()

    def reserve_read_attempt(self, run_id, token, key, metadata):
        # The journal and retry charge commit together. Re-entering an unfinished
        # checkpoint cannot reset the per-read cap or obtain a free retry.
        with self.connect() as conn:
            row = self._active(conn, run_id, token)
            completed = conn.execute(
                "SELECT COALESCE(max(sequence),0) AS sequence FROM study_event WHERE run_id=%s "
                "AND event_type='read_attempt_succeeded' AND payload->>'operation_key'=%s",
                (run_id, key),
            ).fetchone()["sequence"]
            count = conn.execute(
                "SELECT count(*) AS n FROM study_event WHERE run_id=%s "
                "AND event_type='read_attempt_reserved' AND payload->>'operation_key'=%s AND sequence>%s",
                (run_id, key, completed),
            ).fetchone()["n"]
            failed = conn.execute(
                "SELECT payload->>'error_code' AS code FROM study_event WHERE run_id=%s "
                "AND event_type='tool_read_failed' AND payload->>'operation_key'=%s AND sequence>%s "
                "ORDER BY sequence DESC LIMIT 1",
                (run_id, key, completed),
            ).fetchone()
            # Successful reads can be freshly authorized on replay. A reservation
            # precedes even that fresh call, fencing crashes before failure logging.
            code = (failed or {}).get("code") or ("READ_CHECKPOINT_REPLAY" if count else None)
            if count >= 3:
                raise StudyError(code or "READ_RETRY_EXHAUSTED", 503)
            if count:
                if row["tool_calls"] >= RUN_TOOL_CALL_LIMIT:
                    raise reservation_error(row, "tool")
                conn.execute("UPDATE study_run SET tool_calls=tool_calls+1 WHERE run_id=%s", (run_id,))
            payload = {
                **metadata,
                "operation_key": key,
                "attempt": count + 1,
                "reservation_id": str(uuid.uuid4()),
            }
            if code:
                payload["error_code"] = code
                payload["failure_category"] = failure_category(code)
            self._event(conn, run_id, "read_attempt_reserved", payload)
            if count:
                self._event(conn, run_id, "tool_retry_started", payload)
            return count + 1, code

    def event(self, run_id, token, name, payload):
        with self.connect() as conn:
            self._active(conn, run_id, token)
            self._event(conn, run_id, name, payload)

    def save_tool(
        self, run_id, token, call_id, name, arguments, result, artifact=None, feedback=None, cards=None
    ):
        with self.connect() as conn:
            run = self._active(conn, run_id, token)
            prior = conn.execute(
                "SELECT * FROM study_tool_result WHERE run_id=%s AND call_id=%s", (run_id, call_id)
            ).fetchone()
            if prior:
                if prior["tool_name"] != name or prior["arguments"] != arguments:
                    raise StudyError("TOOL_ID_CONFLICT")
                return prior["result"]
            if "quality" in result:
                # Never expose critique prose, draft answers or evidence in the public event stream.
                self._event(
                    conn,
                    run_id,
                    "quality_checked",
                    {
                        "call_id": call_id,
                        "accepted": result["quality"]["accepted"],
                        "issues": result["quality"]["issues"],
                        "source": result["quality"].get("source", "model_review"),
                    },
                )
            if run["approval_required"] and (artifact is not None or feedback is not None):
                from .approval import stage

                result = stage(self, conn, run, call_id, result, artifact, feedback)
                artifact = feedback = None
            if artifact:
                artifact_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{run_id}:{call_id}"))
                conn.execute(
                    "INSERT INTO study_artifact VALUES (%s,%s,%s,%s,now()) ON CONFLICT (run_id) DO NOTHING",
                    (artifact_id, run_id, call_id, Jsonb(artifact)),
                )
                public = {"artifact_id": artifact_id, "question_count": len(artifact["questions"])}
                self._event(conn, run_id, "artifact_created", public)
                # Keep accepted checks available for private audit and checkpoint recovery too.
                result = {**result, **public}
            if cards is not None:
                from .flashcards import publish

                result = {**result, "deck_id": publish(conn, run, cards)}
                self._event(
                    conn, run_id, "deck_created", {"deck_id": result["deck_id"], "card_count": len(cards)}
                )
            if feedback is not None:
                from .feedback_store import save_feedback

                feedback_id = save_feedback(conn, run, feedback)
                self._event(conn, run_id, "feedback_created", {"feedback_id": feedback_id})
                result = {**result, "feedback_id": feedback_id}
            conn.execute(
                "INSERT INTO study_tool_result VALUES (%s,%s,%s,%s,%s)",
                (run_id, call_id, name, Jsonb(arguments), Jsonb(result)),
            )
            self._event(conn, run_id, "tool_finished", {"call_id": call_id, "tool": name})
            return result

    @classmethod
    def _finish(cls, conn, run_id, status, error=None):
        conn.execute(
            "UPDATE study_run SET status=%s,error_code=%s,finished_at=now() WHERE run_id=%s",
            (status, error, run_id),
        )
        cls._event(
            conn,
            run_id,
            "run_finished",
            {
                "status": status,
                "error_code": error,
                "failure_category": failure_category(error) if error else None,
            },
        )

    def finish(self, run_id, token, status, error=None, *, budget_diagnostics=None):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM study_run WHERE run_id=%s FOR UPDATE", (run_id,)).fetchone()
            if row and public_status(row["status"]) == "running" and row["worker_token"] == token:
                if status == "succeeded" and row["deadline"] <= datetime.now(timezone.utc):
                    status, error = "budget_exceeded", "DEADLINE_EXCEEDED"
                    budget_diagnostics = {"reason": "deadline", "deadline": row["deadline"].isoformat()}
                if budget_diagnostics:
                    # The rejecting reservation transaction rolls back. Commit
                    # its payload-free reason atomically with the fenced terminal.
                    self._event(conn, run_id, "budget_rejected", budget_diagnostics)
                self._finish(conn, run_id, status, error)
