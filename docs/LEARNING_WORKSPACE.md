# Course learning workspace

[2.0 candidate and verification](ll2/verification.md) · [Earlier PR4 verification](verification/vnext-pr4/README.md)

The default lesson keeps video and transcript next to the learning tools on desktop. At 1024px and below, switch between transcript and learning panels. Opening a Tutor source checks the course revision. Reviewing text or starting a note keeps playback in place. Use replay to move the player. The older continuous and classic views remain available.

On a capable Light Tutor server, choose a subtitle or attach the current playhead to a question. The time stays fixed while playback advances. Remove the chip to send a course-wide question. The previous explicit focus may supply context for one follow-up. It does not seek the player or authorize any other source. If no subtitle covers the selected time, recover the draft and choose a different time. [Trial results](ll2/ai-round.md).

Tutor uses course context. The strict scope picker belongs to QA and Study, not Tutor. Switching to notes and back within the same course preserves the next scope in memory. A saved Run retains its original scope. Only explicit learning actions start new work. Saved answer revisions remain immutable. Feedback can abstain or refer to a previous revision.

## State and recovery

| State | Storage and recovery |
| --- | --- |
| Session, Run, artifact, answer revisions, feedback and feedback notes | Existing authorized server APIs; opening the Agent reads saved history. Reload restores the selected session's latest saved Run by the existing rules. History selectors still allow older records. |
| Course view, transcript view, playback coordinate and layout | Validated `view`, `text`, integer millisecond `at`, and optional `layout=classic` or `layout=continuous` query parameters. Reload starts paused. The URL does not identify a saved question or persist the active question number. |
| Unsaved Tutor input, next goal, answer draft and feedback-note draft | Component memory for this page and course only. Evidence review and same-course panel/layout changes retain it. Reload, navigation away or course switch discards it. `KeepAlive` is not server persistence. |
| Personal notes and recall | Browser local storage under `lecturelens.courseNotes.v1`, keyed by user and course. Optional question and self-rating share the note's anchor. Reopening an evidence anchor requires validation. |

Switching to another saved Session/Run or feedback record reads that record anew; save current answers and notes before changing records. Unsaved drafts are not a cross-record recovery mechanism.

Personal notes do not sync across browsers. Signing out does not clear storage. Anyone with access to the browser profile may read it. Clearing site data loses these notes. Downgrading and saving again in an older client may drop the optional fields. Server-side answers and feedback notes stay out of URLs and local storage.

Read-only page entry, source review and history reads do not create a Session, start a Run or save an answer. A subordinate record error triggers an owning-course recheck. Confirmed 401/403/404 on that course read clears the cached panes and player; a missing individual record or transient error does not independently revoke the entire course. Old-course responses are fenced by request generations and component keys. The page cannot detect a server-side permission change before a subsequent read/event exposes it.

Changing layouts preserves the resolved transcript view and writes it into the URL. A failed source check keeps unverified text hidden and makes the task and notice available on narrow screens.

Engineering details remain available in **更多课程工具**, Trace, **模型设置与执行说明** and **保存、恢复与课程记录**. Model records remain lazy, owner-scoped and read-only.

## Compatibility and rollback

Existing view names, routes, scoped commands, signed media and Evidence contracts remain in use. Omit the layout parameter for the default lesson. Use `layout=classic` or `layout=continuous` for the earlier views. This provides a per-URL layout fallback without creating business state. Restoring the previous frontend artifact is the code rollback; the changes here need no server schema rollback. PR3's final repeatable migration and all earlier release constraints still apply independently. Do not delete or edit that migration as part of a frontend rollback.
