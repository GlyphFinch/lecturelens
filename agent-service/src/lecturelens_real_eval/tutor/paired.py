"""Optional Study authorization for a single, isolated Light Tutor trial."""

from lecturelens_agent.study.errors import StudyError
from lecturelens_agent.study.learning_scope import ACTIVE_SQL

from .flash_phase import mark_dispatch, verify_dispatch_markers
from .flash_provider import digest

# Keep the debit after course deletion, without copying course, answer or prompt data.
# A committed reservation without a successful observation blocks all further Study sends.
SCHEMA = """
CREATE TABLE IF NOT EXISTS trial_study_call (
    slot integer UNIQUE NOT NULL, request_sha256 text NOT NULL,
    run_id text NOT NULL, operation_key text NOT NULL,
    reserved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    PRIMARY KEY(run_id,operation_key)
);
"""

# Reserve room for the independent solution before spending on a problem.
STAGES = {"practice": ("set_problem", "solve_problem"), "feedback": ("guide_answer",)}


class PairedStudy:
    def __init__(self, store):
        self.store = store
        self.grant_hash = store.grant_hash
        self.markers = store.dispatch_dir.with_suffix(".study")

    def initialize(self, conn):
        self.store.lock_trial(conn)
        conn.execute(SCHEMA)

    def _remaining(self, conn, scope):
        if not self.store.in_scope(scope):
            raise StudyError("MODEL_TRIAL_SCOPE")
        # The operator's stop, admission in another tab, and each new reservation
        # serialize on the same grant. Never hold this lock over a provider call.
        trial = self.store.lock_trial(conn)
        grant = self.store.grant
        now = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
        if trial["stop_code"] or not (
            max(trial["issued_at"], grant.issued_at) <= now < min(trial["expires_at"], grant.expires_at)
        ):
            raise StudyError("MODEL_TRIAL_CLOSED")
        calls = conn.execute(
            "SELECT slot, request_sha256, completed_at, 'study' AS run_kind FROM trial_study_call"
        ).fetchall()
        try:
            verify_dispatch_markers(self.markers, calls)
        except (StudyError, OSError, UnicodeError):
            raise StudyError("MODEL_TRIAL_PENDING") from None
        if any(row["completed_at"] is None for row in calls):
            raise StudyError("MODEL_TRIAL_PENDING")
        return grant.study_request_limit - len(calls)

    def summary(self, conn, command):
        try:
            left = self._remaining(conn, command.model_dump())
        except StudyError as error:
            return {"blocked": error.code}
        return {
            "calls_left": left,
            "practice_calls": len(STAGES["practice"]),
            "feedback_calls": len(STAGES["feedback"]),
        }

    def admit(self, conn, command, fmt):
        if fmt != "single":
            raise StudyError("MODEL_TRIAL_SINGLE_ONLY")
        kind = "feedback" if command.operation == "START_FEEDBACK" else "practice"
        if self._remaining(conn, command.model_dump()) < len(STAGES[kind]):
            raise StudyError("MODEL_TRIAL_LIMIT")
        if conn.execute(
            f"SELECT 1 FROM study_run WHERE trial_hash=%s AND status IN ({ACTIVE_SQL}) LIMIT 1",
            (self.grant_hash,),
        ).fetchone():
            raise StudyError("MODEL_TRIAL_BUSY")

    def reserve(self, conn, run, key, stage, fingerprint):
        stages = STAGES.get(run["task_kind"], ())
        index = run["model_calls"]
        if (
            run["trial_hash"] != self.grant_hash
            or run["practice_format"] != "single"
            or run["model_mode"] != "real"
            or index >= len(stages)
            or stages[index] != stage
        ):
            raise StudyError("MODEL_TRIAL_SCOPE")
        scope = conn.execute(
            "SELECT owner_id,course_id,revision FROM study_session WHERE session_id=%s",
            (run["session_id"],),
        ).fetchone()
        left = self._remaining(conn, scope)
        if left < len(stages) - index:
            raise StudyError("MODEL_TRIAL_LIMIT")
        slot = self.store.grant.study_request_limit - left + 1
        intent = digest(f"{self.grant_hash}:{run['run_id']}:{key}:{fingerprint}".encode())
        conn.execute(
            "INSERT INTO trial_study_call(slot,request_sha256,run_id,operation_key) VALUES (%s,%s,%s,%s)",
            (slot, intent, run["run_id"], key),
        )
        # Fail closed even if the SQL transaction rolls back after this write.
        # A previous database snapshot alone must never replenish the allowance.
        try:
            mark_dispatch(self.markers, "study", slot, intent)
        except OSError:
            raise StudyError("MODEL_TRIAL_PENDING") from None

    def complete(self, conn, run_id, key):
        if not conn.execute(
            """UPDATE trial_study_call SET completed_at=clock_timestamp()
               WHERE run_id=%s AND operation_key=%s AND completed_at IS NULL""",
            (run_id, key),
        ).rowcount:
            raise StudyError("MODEL_TRIAL_PENDING")
