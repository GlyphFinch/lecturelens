"""Course memory from explicit, reversible observations. No implicit transcript mining."""

import hashlib
import json
import uuid
from datetime import datetime

from psycopg.types.json import Jsonb

from lecturelens_agent.study.errors import StudyError
from lecturelens_agent.study.scheduling import new_state, schedule

from .course_sections import sections
from .learning_contract import ENROLL, READS
from .teaching import path_for

# A page matches the saved-attempt history view. The cursor can reach every row.
PAGE = 20
SCHEMA = """
CREATE TABLE IF NOT EXISTS tutor_topic (
    topic_id text PRIMARY KEY,
    owner_id bigint NOT NULL, course_id text NOT NULL, revision bigint NOT NULL,
    turn_id text REFERENCES tutor_turn ON DELETE CASCADE,
    attempt_id text UNIQUE REFERENCES study_attempt ON DELETE CASCADE,
    CHECK (num_nonnulls(turn_id,attempt_id)=1),
    version integer NOT NULL CHECK(version>0),
    due timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
-- Keep all previous whole-turn enrollments unique. Under the startup
-- transaction, install the replacement before relaxing the original key.
ALTER TABLE tutor_topic ADD COLUMN IF NOT EXISTS section_id text
    CHECK (section_id IS NULL OR (turn_id IS NOT NULL AND section_id ~ '^[0-9a-f]{64}$'));
ALTER TABLE tutor_topic ADD COLUMN IF NOT EXISTS section_title text
    CHECK ((section_title IS NULL) = (section_id IS NULL));
CREATE UNIQUE INDEX IF NOT EXISTS tutor_topic_turn_section
    ON tutor_topic(turn_id, coalesce(section_id,''));
ALTER TABLE tutor_topic DROP CONSTRAINT IF EXISTS tutor_topic_turn_id_key;
CREATE INDEX IF NOT EXISTS tutor_topic_due ON tutor_topic(owner_id,course_id,revision,due,topic_id);
-- Opening one review must not decompress the course's entire prompt history.
CREATE INDEX IF NOT EXISTS tutor_guidance_topic ON tutor_turn ((checkpoint->'guided'->>'topic_id'))
    WHERE status='completed' AND outcome='answered' AND checkpoint->'guided'->>'topic_id' IS NOT NULL;
CREATE TABLE IF NOT EXISTS tutor_reflection (
    topic_id text NOT NULL REFERENCES tutor_topic ON DELETE CASCADE,
    version integer NOT NULL,
    rating text NOT NULL CHECK(rating IN ('Again','Hard','Good','Easy')),
    reflection text NOT NULL, observed_at timestamptz NOT NULL, scheduler jsonb NOT NULL,
    PRIMARY KEY(topic_id,version)
);
-- A late replay of "remember" after "forget" must not resurrect learner data.
-- The receipt stores no words from the answer, reflection or question.
CREATE TABLE IF NOT EXISTS tutor_plan_receipt (
    owner_id bigint NOT NULL, course_id text NOT NULL, revision bigint NOT NULL,
    request_key text NOT NULL, digest text NOT NULL, topic_id text NOT NULL,
    PRIMARY KEY(owner_id,course_id,revision,request_key)
);
"""


def scope_args(scope):
    return scope["owner_id"], scope["course_id"], scope["revision"]


def missing():
    return StudyError("LEARNING_SOURCE_UNAVAILABLE", 404)


def source(conn, scope, *, turn_id=None, attempt_id=None, section_id=None):
    """Resolve a single immutable learner selection. Never select a key or another attempt."""
    args = scope_args(scope)
    if turn_id:
        row = conn.execute(
            """SELECT t.learner_text AS question, t.citations AS sources, t.created_at,
                      t.answer AS explanation, t.checkpoint->>'lesson_map'='true' AS lesson_map
               FROM tutor_turn t JOIN tutor_session s USING(session_id)
               WHERE s.owner_id=%s AND s.course_id=%s AND s.revision=%s
                 AND s.experiment=%s AND s.status='active' AND t.turn_id=%s
                 AND t.status='completed' AND t.outcome IN ('answered','socratic_prompt')""",
            (*args, scope["experiment"], turn_id),
        ).fetchone()
        if row:
            is_map = row.pop("lesson_map")
            if section_id:
                parts = sections(turn_id, row["explanation"], row["sources"]) if is_map else []
                part = next((item for item in parts if item.key == section_id), None)
                if not part:
                    raise missing()
                row.update(question=part.heading, explanation=part.text, sources=part.sources)
    else:
        # Deliberately project the student-facing fields in SQL. The problem's
        # solution, rubric, grading key and feedback can never enter a coach call.
        row = conn.execute(
            """SELECT q->>'question' AS question, q->'evidence_ids' AS ids,
                      ar.content->'citations' AS sources, a.answer_text, a.version AS answer_version,
                      a.created_at, a.choice_result->'is_correct' AS choice_correct,
                      a.selected_option_id, q->'options' AS options
               FROM study_session s JOIN study_run r USING(session_id)
               JOIN study_artifact ar USING(run_id) JOIN study_attempt a USING(artifact_id)
               CROSS JOIN LATERAL (SELECT ar.content->'questions'->a.question_index AS q) question
               WHERE s.owner_id=%s AND s.course_id=%s AND s.revision=%s AND r.status='succeeded'
                 AND r.model_mode='real' AND a.attempt_id=%s""",
            (*args, attempt_id),
        ).fetchone()
        if row:
            ids = row.pop("ids") or []
            allowed = {e["evidence_id"]: e for e in row["sources"] or []}
            if not set(ids) <= allowed.keys():
                raise missing()
            row["sources"] = [allowed[eid] for eid in dict.fromkeys(ids)]
    if not row or not row["question"] or not row["sources"]:
        raise missing()
    return row


def topic_at(conn, scope, topic_id, version=None, *, lock=False):
    row = conn.execute(
        """SELECT * FROM tutor_topic WHERE owner_id=%s AND course_id=%s
           AND revision=%s AND topic_id=%s"""
        + (" FOR UPDATE" if lock else ""),
        (*scope_args(scope), topic_id),
    ).fetchone()
    if not row:
        raise missing()
    if version is not None and row["version"] != version:
        raise StudyError("LEARNING_VERSION_CONFLICT", 409)
    return row


def origin(conn, scope, topic):
    return source(
        conn, scope, turn_id=topic["turn_id"], attempt_id=topic["attempt_id"], section_id=topic["section_id"]
    )


def recent(conn, topic_id):
    return conn.execute(
        """SELECT rating, reflection, observed_at, scheduler FROM tutor_reflection
           WHERE topic_id=%s ORDER BY version DESC LIMIT 1""",
        (topic_id,),
    ).fetchone()


# Only the due date that was in force *before* this review can establish
# spacing. Corrections remove a version, so version-1 is not a reliable join.
PRIOR_DUE = "lag((scheduler->>'due')::timestamptz) OVER (ORDER BY version)"
RECALL_STATS = f"""
    SELECT count(*) AS observations, count(*) FILTER (WHERE rating='Again') AS again_count,
           count(*) FILTER (WHERE independent) AS recalled_count,
           count(*) FILTER (WHERE scheduled) AS scheduled_count,
           count(*) FILTER (WHERE scheduled AND independent) AS scheduled_recalled,
           coalesce(max(version) FILTER (WHERE scheduled AND independent),0)
             > coalesce(max(version) FILTER (WHERE NOT independent),0) AS recalled_after_gap,
           max(previous) FILTER (WHERE version=p.version) AS previous_rating,
           bool_or(scheduled) FILTER (WHERE version=p.version) AS last_scheduled
    FROM (
        SELECT version, rating, rating IN ('Good','Easy') AS independent,
               lag(rating) OVER (ORDER BY version) AS previous, observed_at >= {PRIOR_DUE} AS scheduled
        FROM tutor_reflection WHERE topic_id=p.topic_id
    ) reviews
"""

# The last explicit learner decision on this exact answer takes precedence.
# Never filter to 'revisit' before LIMIT: withdrawing a reminder must hide it.
# A correction keeps the original observation time and is not another review.
FIRST_OBSERVATION = """NOT EXISTS (SELECT 1 FROM tutor_reflection old
    WHERE old.topic_id=p.topic_id AND old.version<p.version)"""
PLAN_SIGNALS = f"""
    JOIN tutor_reflection c USING(topic_id,version)
    LEFT JOIN LATERAL (
        SELECT latest.note_id AS reminder_id FROM (
            SELECT n.note_id, n.created_at, n.disposition
            FROM study_feedback f JOIN study_run r USING(run_id) JOIN study_session s USING(session_id)
            JOIN study_feedback_note n USING(feedback_id)
            WHERE f.attempt_id=p.attempt_id AND r.source_attempt_id=p.attempt_id
                AND (s.owner_id,s.course_id,s.revision)=(p.owner_id,p.course_id,p.revision)
                AND r.task_kind='feedback' AND r.status='succeeded' AND r.model_mode='real'
                AND f.content->>'mode'='real' AND f.content->>'kind'='guidance'
            ORDER BY n.created_at DESC, n.version DESC, n.note_id DESC LIMIT 1
        ) latest
        WHERE latest.disposition='revisit'
          AND (latest.created_at > c.observed_at OR {FIRST_OBSERVATION})
    ) reminder ON true
"""
# An incorrect choice and a confident first rating can coexist. Never load a
# choice key, model assessment or feedback text into the dashboard.
NEEDS_HELP = f"""(c.rating IN ('Again','Hard') OR reminder_id IS NOT NULL OR (p.attempt_id IS NOT NULL
    AND EXISTS (SELECT 1 FROM study_attempt a WHERE a.attempt_id=p.attempt_id
                AND a.choice_result->'is_correct'='false'::jsonb)
    AND {FIRST_OBSERVATION}))"""


def summaries(conn, scope, now, *, offset=0, topic_id=None, help_only=False):
    # A single page query reads just the question and summary facts. No answer
    # text, notes, grading keys or per-item round trips on the dashboard.
    selected = " AND topic_id=%s" if topic_id else ""
    if help_only:
        # Filter before paging. In particular, a difficult item must remain
        # discoverable even if many other items are already due.
        selected += f" AND {NEEDS_HELP}"
    rows = conn.execute(
        f"""WITH page AS (
               SELECT p.*, c.rating AS last_rating, c.observed_at AS last_reviewed_at,
                      reminder_id, {NEEDS_HELP} AS needs_help
               FROM tutor_topic p {PLAN_SIGNALS}
               WHERE owner_id=%s AND course_id=%s AND revision=%s"""
        + selected
        + f"""
               ORDER BY due,topic_id LIMIT %s OFFSET %s
           )
           SELECT p.*, stats.*, COALESCE(p.section_title,t.learner_text,
                     ar.content->'questions'->a.question_index->>'question') AS question,
                  a.version AS answer_version, a.choice_result->'is_correct' AS choice_correct
           FROM page p
           JOIN LATERAL ({RECALL_STATS}) stats ON true
           LEFT JOIN tutor_turn t ON t.turn_id=p.turn_id
           LEFT JOIN study_attempt a ON a.attempt_id=p.attempt_id
           LEFT JOIN study_artifact ar USING(artifact_id)
           ORDER BY p.due,p.topic_id""",
        (*scope_args(scope), *((topic_id,) if topic_id else ()), PAGE + 1, offset),
    ).fetchall()
    for row in rows:
        row["due_now"] = row["due"] <= now
        row["recommended"] = "recall" if row["due_now"] else "explain" if row["needs_help"] else "vary"
    return rows


def review_marks(conn, scope, now):
    """Offer a return to a saved question at its first cited source.

    Use the entire active queue, independent of the page being read. Only
    publish the earliest reminder per source. Neither seeing the marker nor
    following it is a review, and no other topic enters a model request.
    """
    rows = conn.execute(
        f"""WITH pending AS (
               SELECT p.* FROM tutor_topic p {PLAN_SIGNALS}
               WHERE owner_id=%s AND course_id=%s AND revision=%s AND (due<=%s OR {NEEDS_HELP})
           )
           SELECT p.topic_id,p.due,p.turn_id,p.section_id,t.citations AS sources,
                  CASE WHEN p.section_id IS NOT NULL THEN t.answer END AS outline
           FROM pending p JOIN tutor_turn t USING(turn_id) JOIN tutor_session s USING(session_id)
           WHERE (s.owner_id,s.course_id,s.revision)=(p.owner_id,p.course_id,p.revision)
             AND s.experiment=%s AND s.status='active' AND t.status='completed'
             AND t.outcome IN ('answered','socratic_prompt')
           UNION ALL
           SELECT p.topic_id,p.due,NULL,NULL,jsonb_build_array(src),NULL
           FROM pending p JOIN study_attempt a USING(attempt_id)
           JOIN study_artifact ar USING(artifact_id) JOIN study_run r USING(run_id)
           JOIN study_session s USING(session_id)
           CROSS JOIN LATERAL jsonb_array_elements(ar.content->'citations') src
           WHERE (s.owner_id,s.course_id,s.revision)=(p.owner_id,p.course_id,p.revision)
             AND r.model_mode='real' AND r.status='succeeded'
             AND src->>'evidence_id'=ar.content->'questions'->a.question_index->'evidence_ids'->>0
           ORDER BY due,topic_id""",
        (*scope_args(scope), now, scope["experiment"]),
    )
    marks = {}
    for row in rows:
        sources = row["sources"]
        if key := row["section_id"]:
            parts = sections(row["turn_id"], row["outline"], sources)
            sources = next((item.sources for item in parts if item.key == key), [])
        if not sources:
            continue
        link = sources[0]
        # A crop and a whole frame share an id but show different things.
        # Never imply that they are the same observation.
        if link.get("region") or link["source_type"] not in {"SUBTITLE", "FRAME"}:
            continue
        marks.setdefault(
            link["evidence_id"],
            {
                "topic_id": row["topic_id"],
                "due_now": row["due"] <= now,
                **{k: link[k] for k in ("evidence_id", "source_type", "start_ms", "end_ms")},
            },
        )
    return list(marks.values())


def attach_guidance(conn, scope, topic_id, history):
    """Return pointers to the last published step in each independent discussion."""
    if not history:
        return
    by_version = {str(item["version"]): item for item in history}
    rows = conn.execute(
        """SELECT DISTINCT ON (review, focus)
                  t.checkpoint->'guided'->>'expected_version' AS review,
                  t.checkpoint->'guided'->>'focus' AS focus, t.session_id, t.turn_id
           FROM tutor_turn t JOIN tutor_session s USING(session_id)
           WHERE t.status='completed' AND t.outcome='answered'
             AND t.checkpoint->'guided'->>'topic_id'=%s
             AND t.checkpoint->'guided'->>'expected_version'=ANY(%s)
             AND s.owner_id=%s AND s.course_id=%s AND s.revision=%s
             AND s.engine=%s AND s.experiment=%s AND s.status='active'
           ORDER BY review, focus, t.created_at DESC, t.turn_id DESC""",
        (topic_id, list(by_version), *scope_args(scope), scope["engine"], scope["experiment"]),
    ).fetchall()
    for pointer in rows:
        # Correcting the rating removes the original observation. Never reattach
        # its advice to a later version, even when the wording is identical.
        item = by_version[pointer.pop("review")]
        item.setdefault("guidance", []).append(pointer)


def prior_coaching(conn, scope, topic_id, version):
    """One previous decision, with the reply only if we can pair it with its prompt.

    The old tutor's explanation is neither course evidence nor a student claim.
    A related-search discussion may have changed subjects and source boundaries.
    """
    prior = conn.execute(
        """WITH steps AS (
            SELECT t.turn_id, t.created_at, t.learner_text,
                   t.checkpoint->'guided'->>'focus' AS focus,
                   t.checkpoint->'next_action'->>'kind' AS activity,
                   t.checkpoint->'next_action'->>'text' AS challenge,
                   lag(t.checkpoint->'next_action'->>'text') OVER
                       (PARTITION BY t.session_id,t.checkpoint->'guided' ORDER BY t.ordinal) AS prompt
            FROM tutor_turn t JOIN tutor_session s USING(session_id)
            WHERE t.status='completed' AND t.outcome='answered'
              AND t.checkpoint->'guided'->>'topic_id'=%s
              AND t.checkpoint->'guided'->>'expected_version'=%s
              AND t.checkpoint->'guided'->>'focus' IS DISTINCT FROM 'related'
              AND s.owner_id=%s AND s.course_id=%s AND s.revision=%s
              AND s.engine=%s AND s.experiment=%s AND s.status='active'
        )
        SELECT focus,turn_id,activity,challenge,prompt,CASE WHEN prompt IS NOT NULL THEN learner_text END AS reply
        FROM steps WHERE challenge IS NOT NULL ORDER BY created_at DESC,turn_id DESC LIMIT 1""",
        (topic_id, str(version), *scope_args(scope), scope["engine"], scope["experiment"]),
    ).fetchone()
    # Adaptive dialogue can contain a different exercise. Carry its abstract
    # learning signals only, even if its last action was an intermediate hint.
    if prior and prior.pop("focus") != "adaptive":
        return prior
    return None


def can_find_related(original, reflection):
    # Additional speech must never widen a frame-only or cropped selection.
    return bool(reflection.strip() and original["sources"]) and all(
        row["source_type"] == "SUBTITLE" for row in original["sources"]
    )


def view(conn, scope, request):
    args = scope_args(scope)
    if request.action == "FIND":
        # The visible plan is paged by due time. A saved item can be on
        # any page. Check one explicit selection without reading its notes.
        row = conn.execute(
            """SELECT topic_id,section_id FROM tutor_topic WHERE owner_id=%s AND course_id=%s AND revision=%s
               AND turn_id IS NOT DISTINCT FROM %s AND attempt_id IS NOT DISTINCT FROM %s
               AND section_id IS NOT DISTINCT FROM %s""",
            (*args, request.turn_id, request.attempt_id, request.section_id),
        ).fetchone()
        return {"saved": row}
    now = conn.execute("SELECT clock_timestamp() AS current").fetchone()["current"]
    if request.action == "GET":
        rows = summaries(conn, scope, now, topic_id=request.topic_id)
        if not rows:
            raise missing()
        topic = rows[0]
        topic["origin"] = origin(conn, scope, topic)
        if topic["reminder_id"]:
            # Only the selected topic detail can show the learner's words.
            # coaching_context resolves its own input without this projection.
            topic["review_note"] = conn.execute(
                "SELECT note_text,created_at FROM study_feedback_note WHERE note_id=%s",
                (topic["reminder_id"],),
            ).fetchone()
        history = conn.execute(
            f"""SELECT version,observed_at,rating,reflection, {PRIOR_DUE} AS scheduled_for FROM tutor_reflection
               WHERE topic_id=%s ORDER BY version DESC LIMIT %s OFFSET %s""",
            (request.topic_id, PAGE + 1, request.after),
        ).fetchall()
        if topic["attempt_id"]:
            topic["supports_reflection_focus"] = True
        if not request.after and history and can_find_related(topic["origin"], history[0]["reflection"]):
            topic["supports_related"] = True
        if not request.after and len(history) > 1 and all(row["reflection"].strip() for row in history[:2]):
            topic["supports_comparison"] = True
            topic["supports_adaptive"] = True
            topic["learning_path"] = path_for(conn, scope, topic, include_current=True)
            # The visible trend may include today's replies. Preview precisely
            # the older aggregate used alongside this session's dialogue.
            topic["prior_path"] = path_for(conn, scope, topic)
            topic["prior_coaching"] = prior_coaching(conn, scope, request.topic_id, history[1]["version"])
        attach_guidance(conn, scope, request.topic_id, history[:PAGE])
        return {
            "topic": topic,
            "history": history[:PAGE],
            "more": len(history) > PAGE,
        }
    counts = conn.execute(
        f"""SELECT count(*) AS total, count(*) FILTER (WHERE due<=%s) AS ready,
                  count(*) FILTER (WHERE {NEEDS_HELP}) AS needs_help,
                  count(*) FILTER (WHERE stats.recalled_after_gap AND NOT {NEEDS_HELP}) AS recalled_after_gap,
                  min(due) FILTER (WHERE due>%s) AS next_due
           FROM tutor_topic p {PLAN_SIGNALS}
           JOIN LATERAL ({RECALL_STATS}) stats ON true
           WHERE owner_id=%s AND course_id=%s AND revision=%s""",
        (now, now, *args),
    ).fetchone()
    topics = summaries(conn, scope, now, offset=request.after, help_only=request.action == "LIST_HELP")
    marks = {}
    if request.action == "LIST" and not request.after:
        # Surface one unfinished check even if its topic is beyond the due page.
        # Rank the latest suggestion *per current review* before filtering. A
        # later transfer check retires the earlier gap without changing FSRS.
        pending = conn.execute(
            """WITH latest AS (
                SELECT DISTINCT ON (p.topic_id) p.topic_id,p.version,p.due,t.created_at,
                       t.checkpoint->'observation'->>'assessment' AS assessment
                FROM tutor_topic p JOIN tutor_turn t ON t.checkpoint->'guided'->>'topic_id'=p.topic_id
                JOIN tutor_session s ON s.session_id=t.session_id
                WHERE p.owner_id=%s AND p.course_id=%s AND p.revision=%s
                  AND (s.owner_id,s.course_id,s.revision)=(p.owner_id,p.course_id,p.revision)
                  AND s.engine=%s AND s.experiment=%s AND s.status='active'
                  AND t.checkpoint->'guided'->>'focus'='adaptive'
                  AND t.checkpoint->'guided'->>'expected_version'=p.version::text
                  AND t.status='completed' AND t.outcome='answered'
                ORDER BY p.topic_id,t.created_at DESC,t.turn_id DESC
            )
            SELECT topic_id,version,assessment FROM latest WHERE assessment IN ('gap','clarify')
            ORDER BY due,topic_id LIMIT 1""",
            (*args, scope["engine"], scope["experiment"]),
        ).fetchone()
        if pending:
            marks["unfinished"] = pending
    if request.action == "LIST":
        marks["review_marks"] = (
            review_marks(conn, scope, now) if counts["ready"] or counts["needs_help"] else []
        )
    return {
        **counts,
        **marks,
        "revision": scope["revision"],
        "now": now,
        "topics": topics[:PAGE],
        "more": len(topics) > PAGE,
    }


def mutate(conn, scope, request):
    args = scope_args(scope)
    topic_id = request.topic_id or str(uuid.uuid4())
    # Preserve old request receipts byte-for-byte, including explicit nulls.
    omit = {"section_id"} if request.section_id is None else set()
    fingerprint = hashlib.sha256(request.model_dump_json(exclude=omit).encode()).hexdigest()
    inserted = conn.execute(
        """INSERT INTO tutor_plan_receipt VALUES (%s,%s,%s,%s,%s,%s)
           ON CONFLICT DO NOTHING""",
        (*args, request.request_key, fingerprint, topic_id),
    )
    if inserted.rowcount == 0:
        receipt = conn.execute(
            """SELECT digest,topic_id FROM tutor_plan_receipt
               WHERE owner_id=%s AND course_id=%s AND revision=%s AND request_key=%s""",
            (*args, request.request_key),
        ).fetchone()
        if receipt["digest"] != fingerprint:
            raise StudyError("REQUEST_KEY_CONFLICT", 409)
        return {"topic_id": receipt["topic_id"], "replayed": True}
    result = {"topic_id": topic_id, "replayed": False}
    if request.action in ENROLL:
        original = source(
            conn, scope, turn_id=request.turn_id, attempt_id=request.attempt_id, section_id=request.section_id
        )
        row = conn.execute(
            """INSERT INTO tutor_topic(topic_id,owner_id,course_id,revision,turn_id,attempt_id,
                                       section_id,section_title,version,due)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1,clock_timestamp())
               ON CONFLICT DO NOTHING RETURNING topic_id""",
            (
                topic_id,
                *args,
                request.turn_id,
                request.attempt_id,
                request.section_id,
                original["question"] if request.section_id else None,
            ),
        ).fetchone()
        if not row:
            raise StudyError("LEARNING_ALREADY_SAVED", 409)
        version = 1
    else:
        topic = topic_at(conn, scope, topic_id, request.expected_version, lock=True)
        if request.action == "FORGET":
            conn.execute("DELETE FROM tutor_topic WHERE topic_id=%s", (topic_id,))
            return result
        version = topic["version"] + 1
    now = conn.execute("SELECT clock_timestamp() AS current").fetchone()["current"]
    if request.action == "CORRECT":
        # Recompute from the previous state at the original instant. A correction
        # must not count as a second successful retrieval or preserve the old note.
        now = conn.execute(
            "DELETE FROM tutor_reflection WHERE topic_id=%s AND version=%s RETURNING observed_at",
            (topic_id, request.expected_version),
        ).fetchone()["observed_at"]
    previous = recent(conn, topic_id)
    state = schedule(previous["scheduler"] if previous else new_state(now), request.rating, now)
    due = datetime.fromisoformat(state["due"])
    conn.execute(
        """INSERT INTO tutor_reflection(topic_id,version,rating,reflection,observed_at,scheduler)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (topic_id, version, request.rating, (request.reflection or "").strip(), now, Jsonb(state)),
    )
    conn.execute("UPDATE tutor_topic SET due=%s,version=%s WHERE topic_id=%s", (due, version, topic_id))
    return {**result, "due": due, "version": version}


def command(store, command):
    scope = {**command.model_dump(), "experiment": store.experiment, "engine": store.engine}
    request = command.plan
    with store.connect() as conn:
        # Course-local ordering gives LIST, the selected origin and its history
        # one consistent version even across browser tabs.
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,10))", (json.dumps(scope_args(scope)),)
        )
        store.fence(conn, scope)
        if request.action in READS:
            return view(conn, scope, request)
        return mutate(conn, scope, request)


def coaching_context(conn, scope, guided):
    # The topic row serializes REVIEW, CORRECT and FORGET. Without this lock a
    # new note could enter the consented pair between checking and reading it.
    topic = topic_at(conn, scope, guided["topic_id"], guided["expected_version"], lock=True)
    original = origin(conn, scope, topic)
    pattern = conn.execute(
        f"""SELECT stats.* FROM tutor_topic p JOIN LATERAL ({RECALL_STATS}) stats ON true
             WHERE p.topic_id=%s""",
        (topic["topic_id"],),
    ).fetchone()
    current = recent(conn, topic["topic_id"])
    if not current:
        raise missing()
    # Prior generated explanations are for the learner only. A section
    # title identifies the topic, never a proof or grading reference.
    # Self-assessments inform teaching strategy. They do not turn an open
    # response into a grade. A choice key never leaves the Study grader.
    record = {
        "task": original["question"],
        "current_self_rating": current["rating"],
        "student_reflection": current["reflection"],
        "self_rating_history": pattern,
    }
    if topic["attempt_id"] and original["options"]:
        record["options"] = original["options"]
    if guided.get("focus") in {"comparison", "adaptive"}:
        # Consent covers this pair of consecutive notes on this topic only.
        # Don't scan past a blank entry or include the original answer.
        # A corrected review may leave a gap in the version sequence.
        previous = conn.execute(
            """SELECT version, rating, reflection FROM tutor_reflection
               WHERE topic_id=%s AND version<%s ORDER BY version DESC LIMIT 1""",
            (topic["topic_id"], topic["version"]),
        ).fetchone()
        if not previous or not previous["reflection"].strip() or not current["reflection"].strip():
            raise missing()
        version = previous.pop("version")
        if guided["focus"] == "adaptive":
            step = prior_coaching(conn, scope, topic["topic_id"], version)
            if (step or {}).get("turn_id") != guided.get("previous_turn_id"):
                raise StudyError("LEARNING_VERSION_CONFLICT", 409)
            record["prior_note"] = previous
            record["learning_path"] = path_for(conn, scope, topic)
            if step:
                step.pop("turn_id")
                record["prior_coaching"] = step
        else:
            record["previous_review"] = previous
    elif guided.get("focus") == "related":
        if not can_find_related(original, current["reflection"]):
            raise missing()
    elif guided.get("focus") == "reflection":
        # A later explanation may supersede the saved attempt. Selecting it
        # authorizes the current reflection and question, never the old answer
        # or the option the learner chose. Empty text cannot widen that scope.
        if not topic["attempt_id"] or not current["reflection"].strip():
            raise missing()
    elif topic["attempt_id"]:
        record.update(selected_answer=original["answer_text"], answer_version=original["answer_version"])
        if original["options"]:
            record["selected_option"] = original["selected_option_id"]
    return original["sources"], record


def agenda(store, request):
    """One snapshot for the entire page, without transmitting any learning material."""
    with store.connect() as conn:
        rows = conn.execute(
            f"""WITH scope AS (
                   SELECT * FROM unnest(%s::text[], %s::bigint[]) AS c(course_id,revision)
               )
               SELECT p.course_id, p.revision, count(*) AS total,
                      count(*) FILTER (WHERE due <= statement_timestamp()) AS ready,
                      count(*) FILTER (WHERE {NEEDS_HELP}) AS needs_help,
                      min(due) AS first_due,
                      min(due) FILTER (WHERE due > statement_timestamp()) AS next_due,
                      statement_timestamp() AS observed
               FROM scope JOIN tutor_topic p USING(course_id,revision)
               {PLAN_SIGNALS}
               WHERE p.owner_id=%s AND NOT EXISTS (
                   SELECT 1 FROM evidence_index i
                   WHERE i.owner_id=p.owner_id AND i.course_id=p.course_id AND i.state='DELETED'
               )
               GROUP BY p.course_id,p.revision ORDER BY first_due,p.course_id""",
            (list(request.courses), list(request.courses.values()), request.owner_id),
        ).fetchall()
    return {"owner_id": request.owner_id, "items": rows}
