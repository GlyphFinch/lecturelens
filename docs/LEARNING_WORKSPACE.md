# Course learning workspace

[2.0 candidate and verification](ll2/verification.md) · [Earlier PR4 verification](verification/vnext-pr4/README.md)

The default lesson keeps video and transcript next to the learning tools on desktop. At 1024px and below, switch between transcript and learning panels. Opening a Tutor source checks the course revision. A citation lookup checks ownership, course version and source identity. If a subtitle has a unique translation with matching times, the preview offers both languages. Reviewing text or starting a note keeps playback in place. Use replay to move the player. The older continuous and classic views remain available.

The conversation opens when the course is learnable. A temporary service startup error triggers bounded reads of the session list. Learner messages are never automatically resubmitted. A stopped or expired paired trial leaves verified answers and notes accessible. Exhausting only the Tutor allowance still permits separately authorized practice.

If no embedded text track is available, CC in the lesson player follows the reader language. Generated display pages stay within each subtitle interval. Estimated times are labeled in the reader and may differ from speech onset. New imports expose `estimatedTiming` on subtitle rows. If the full summary fails validation, `excerptOnly` identifies a labeled extract without generated terms or questions. Existing courses retain their saved materials.

For estimated speech, the standard aligned translator can read the preceding or following row if a sentence appears to continue across batches. Only complete neighboring rows within the authorized input and remaining character budget are eligible. They add no output indexes. Pinned v2 requests retain their own prompt contract.

In single-exercise coaching the learner chooses a saved attempt. When a step is wrong or missing, the tutor is asked to elicit one observation or trace before showing the correction. For a complete answer it asks for one prediction. This is a prompt objective, not a guarantee about the model's reply. The separate solution remains available.

On a Light Tutor server with `supports_passage`, selecting “问这句” attaches the subtitle time and defaults to “只看本段” for this question. The separate `passage-turns` request requires a matching course revision. The server reads the active original subtitle and its immediate context. It may read one adjacent window to finish a sentence. It omits dialogue history and course search. If the excerpts are insufficient, “改用整课资料” restores an editable question without sending. An incompatible server cannot silently broaden a saved passage request.

Attaching the current playhead directly defaults to whole-course context. The time stays fixed while playback advances. Remove the chip to send a course-wide question. The previous explicit focus may supply context for one follow-up. It does not seek the player or authorize any other source. If no subtitle covers the selected time, recover the draft and choose a different time. [Trial results](ll2/ai-round.md).

QA and Study have their own multi-segment scope picker. The Tutor switch affects one question only. Switching to notes and back within the same course preserves the next scope in memory. A saved Run retains its original scope. Only explicit learning actions start new work. Saved answer revisions remain immutable. Feedback can abstain or refer to a previous revision.

## State and recovery

| State | Storage and recovery |
| --- | --- |
| Session, Run, artifact, answer revisions, feedback and feedback notes | Existing authorized server APIs; opening the Agent reads saved history. Reload restores the selected session's latest saved Run by the existing rules. History selectors still allow older records. |
| Course view, transcript view, playback coordinate and layout | Validated `view`, `text`, integer millisecond `at`, and optional `layout=classic` or `layout=continuous` query parameters. Reload starts paused. The URL does not identify a saved question or persist the active question number. |
| Tutor drafts, pending Tutor requests, answer drafts and question position | The current tab can restore session storage scoped by account, course, revision and conversation or exercise. Reopening a pending request checks the saved outcome. Browser storage may be unavailable. |
| Pending answer and later edits | Reconciliation matches the original request key, version and submitted answer. Later edits stay in the editor. The results panel separates pending submissions, drafts, saved attempts and unanswered questions. |
| Flashcards | The server owns scheduling and ratings. Pending ratings and mock deck-generation keys are scoped to the current tab, account, course and revision. A lost rating response triggers a read of the queue or individual card. An advanced version confirms progress without attributing it to the current tab. |
| Personal note draft | Session storage for this tab, account and course keeps the unfinished text, optional question, anchor and original snapshot for edits. Cancel or save clears the draft. |
| Next goal and unsaved feedback note | Component memory for the active learning task. Save the note before leaving the course. |
| Personal notes and recall | Browser local storage under `lecturelens.courseNotes.v1`, keyed by user and course. Optional question and self-rating share the note's anchor. Preview and replay resolve the saved evidence ID, start and revision against the course. An outdated reference leaves the note and self-rating intact. Playback-only notes link directly to their time. |

Switching to another saved Session, Run or feedback record loads its own state. The server only receives a new answer revision on explicit submission.

The library groups unconfirmed submissions, mistakes, local recall and due cards in that order. It fetches the featured course's summary and loads other counts on request. Changes to saved notes in another tab refresh the local count. Returning focus or manually refreshing the list rechecks the active summaries.

Editing a recall question or answer returns it to pending review. Edits, ratings and deletions compare the original record against the current one before writing. Browsers supporting Web Locks also serialize writes for the same account and course. Elsewhere simultaneous writes can still race. A conflicting edit can be saved as a separate note. TXT export includes all saved notes and self-test answers for this course. It excludes drafts, internal IDs, media links and transcript copies.

Personal notes do not sync across browsers. Signing out clears the tab's lesson drafts but retains saved local notes. Anyone with access to the browser profile may read them. Clearing site data loses these notes. Downgrading and saving again in an older client may drop the optional fields. Server-side answers and feedback notes stay out of URLs and local storage.

Read-only page entry, source review and history reads do not create a Session, start a Run or save an answer. A subordinate record error triggers an owning-course recheck. Confirmed 401/403/404 on that course read clears the cached panes and player; a missing individual record or transient error does not independently revoke the entire course. Old-course responses are fenced by request generations and component keys. The page cannot detect a server-side permission change before a subsequent read/event exposes it.

Changing layouts preserves the resolved transcript view and writes it into the URL. A failed source check keeps unverified text hidden and makes the task and notice available on narrow screens.

Engineering details remain available in **更多课程工具**, Trace, **模型设置与执行说明** and **保存、恢复与课程记录**. Model records remain lazy, owner-scoped and read-only.

## Compatibility and rollback

Existing view names, routes, scoped commands, signed media and Evidence contracts remain in use. Omit the layout parameter for the default lesson. Use `layout=classic` or `layout=continuous` for the earlier views. This provides a per-URL layout fallback without creating business state. Restoring the previous frontend artifact is the code rollback; the changes here need no server schema rollback. PR3's final repeatable migration and all earlier release constraints still apply independently. Do not delete or edit that migration as part of a frontend rollback.
