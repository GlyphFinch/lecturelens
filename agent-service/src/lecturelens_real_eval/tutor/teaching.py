"""Reconstruct topic-local learning signals from published turns, never from proposed steps."""

from typing import Literal, get_args

Skill = Literal["meaning", "condition", "order", "operation", "boundary"]
Finding = Literal["stuck", "error", "uncertain", "partial", "reasoned"]
Technique = Literal["trace", "contrast", "example", "probe"]
MOVES = (*get_args(Technique), "practice", "replay")


def path_for(conn, scope, topic, *, include_current=False):
    # The join drops corrected versions. A blank note is a deliberate break in
    # continuity. Only the closed vocabulary below may travel to a later task.
    rows = conn.execute(
        """SELECT r.version,t.session_id,t.turn_id,
                  t.checkpoint->'observation' AS observation
           FROM tutor_turn t JOIN tutor_session s USING(session_id)
           JOIN tutor_reflection r ON r.topic_id=t.checkpoint->'guided'->>'topic_id'
             AND r.version::text=t.checkpoint->'guided'->>'expected_version'
           WHERE t.checkpoint->'guided'->>'topic_id'=%s
             AND t.checkpoint->'guided'->>'focus'='adaptive'
             AND t.status='completed' AND t.outcome='answered'
             AND t.checkpoint->'observation' ? 'finding'
             AND r.version<=%s AND r.version>coalesce((
               SELECT max(version) FROM tutor_reflection WHERE topic_id=%s AND reflection=''),0)
             AND s.owner_id=%s AND s.course_id=%s AND s.revision=%s
             AND s.engine=%s AND s.experiment=%s AND s.status='active'
           ORDER BY r.version,t.created_at,t.ordinal,t.turn_id""",
        (
            topic["topic_id"],
            topic["version"] - int(not include_current),
            topic["topic_id"],
            scope["owner_id"],
            scope["course_id"],
            scope["revision"],
            scope["engine"],
            scope["experiment"],
        ),
    ).fetchall()
    return summarize(rows, links=include_current)


def summarize(rows, *, links):
    """One evolving state per reasoning skill. Count each intervention only on response."""
    skills = {}
    # Prefer a method only while its most recent observed response supports it.
    # A change of evidence can reverse either recommendation on the next review.
    recent = {}
    for row in rows:
        obs = row["observation"]
        skill, finding = obs.get("skill"), obs.get("finding")
        if skill not in get_args(Skill) or finding not in get_args(Finding):
            continue
        item = skills.setdefault(skill, dict(skill=skill, observations=0, responses={}))
        item["observations"] += 1
        item["latest"] = finding
        item["review"] = row["version"]
        if finding == "reasoned":
            item["last_reasoned"] = row["version"]
        elif finding in ("error", "stuck"):
            item["last_difficulty"] = row["version"]
        # A new topic/version or a request for help is not a response to an
        # earlier session's last suggestion. The address was bound at dispatch.
        if (move := obs.get("responded_to")) in MOVES and finding != "uncertain":
            outcomes = item["responses"].setdefault(move, {})
            outcomes[finding] = outcomes.get(finding, 0) + 1
            if move in get_args(Technique):
                attempts = recent.setdefault(skill, {})
                attempts.pop(move, None)
                attempts[move] = finding
        if links:
            item.update(turn_id=row["turn_id"], session_id=row["session_id"], focus="adaptive")
    for skill, history in recent.items():
        item = skills[skill]
        if avoid := [m for m, result in history.items() if result in ("stuck", "error")]:
            item["change_from"] = avoid
        for move in reversed(history):
            if history[move] == "reasoned":
                item["try_first"] = move
                break
    return sorted(skills.values(), key=lambda s: s["review"], reverse=True)
