# Course video and transcript position

Local development candidate. These checks cover navigation and continuity. Model quality is evaluated separately.

## Behavior

- The player reports milliseconds at most four times per second during playback, with immediate final seek/pause positions. The timeline highlights the active subtitle interval. Ranges are `[start, end)`. Gaps and empty intervals have no active row. Overlaps select the latest start, then the first input row for equal starts.
- The reader, controls and inline captions round the media clock to the same millisecond. A browser may report a completed seek a few microseconds before the requested time. Keep the raw position for media refresh. When testing a boundary, wait for decoding to settle and check the actual caption text as well as the highlighted row.
- Time lookup is indexed once per transcript, with binary lookup during playback. Embedded VTT subtitles have an independent index. Translations require matching segment IDs **and** identical time bounds. Full translations remain full text.
- The lesson player remembers speed, mute and CC settings per signed-in account and course in the current tab. A reload stays paused. Inline captions follow the same half-open intervals as the reader. CC paginates the active interval on demand. At phone widths up to 600px, the expanded player places captions and controls below the picture. Short landscape layouts place captions alongside the picture with playback controls underneath. Native video fullscreen and picture-in-picture use the embedded track where supported.
- On the default lesson page a moving window renders the visible transcript with extra rows for scrolling and keyboard navigation. Row heights are measured as lines appear. Resizing or changing languages preserves the top line for manual reading. Course search covers the complete transcript. Browser Find sees only mounted text. Restoring a saved position checks the original text and both timestamps.
- At desktop widths the video and assistant divider supports dragging and keyboard adjustments. At 1024px or below the learner can collapse the video, keep its transport controls, and switch panels. Replaying a citation offers a return to reading or answering. Both the early evidence lookup and the final revision checks yield to a newer seek or panel change.
- Timeline following is initially enabled. Wheel, touch, pointer or navigation-key interaction and search pause it. The resume button clears search and returns to the playing passage. Automatic scrolling is confined to the transcript container and stops while the panel is hidden.
- Transcript, chapter, Tutor and practice evidence actions use one player. A requested seek waits for metadata and clamps to duration. Source navigation in the continuous workspace pauses at the requested position. Link refresh preserves position and resumes only a previously playing video. A document reload starts paused.
- Evidence review opens the source timeline beside the task in the continuous desktop workspace, or in a reading view on narrow screens. `layout=classic` retains the source-above-task arrangement. It does not replace the question, input, saved answer, answer revision, feedback or feedback-note editor. The return button restores focus and page position. Tutor, explanation and feedback links retain the canonical Evidence ID and frozen course revision. Before navigating, the frontend brackets a fresh transcript read with two authorized revision reads through the existing Evidence index-status endpoint, without requiring Study readiness for already available course sources. It publishes the checked transcript and position together, superseding older pending result loads. Changed/missing revisions or an unavailable check stop navigation with a notice and preserve learning state; late responses are ignored after another seek, manual player seeking, a view change or a course change. Artifact edit revisions are never used as source revisions. Canonical Evidence identifiers, ranges, revisions and server authorization remain under existing contracts; a URL time coordinate is not an Evidence identity or a new authorization.
- The task URL accepts `view`, `text`, optional `layout=classic` or `layout=continuous`, and integer millisecond `at` (0–604800000). A materials view can carry the last learning mode in `learn`, which is also saved with the browser's per-course resume location. A library shortcut can open a `review` category. On a narrow screen, the return control restores the original learning mode and its page position and focus when still available. Unknown or duplicate view parameters and invalid times fall back safely. Explicit workspace changes create history. Playback replaces the current entry approximately every 1.5 seconds, so a reload can lag playback by this interval.
- Each course owns a fresh component cache and player. Back/forward applies that history entry's coordinate. A bare course URL starts at zero except when a demo supplies its own starting point. The current tab can recover personal note, Tutor and practice drafts from session storage. [State and recovery](LEARNING_WORKSPACE.md#state-and-recovery) describes the different storage scopes. Navigation never starts a Run.
- No subtitles and media errors leave other course material readable. The upload preview is keyed by upload identity, so position is retained only across link refresh for the same upload.

## Verification

Unit tests cover interval boundaries, nested overlaps, invalid/empty ranges, a 10,000-range oracle comparison, pending seeks, throttling, duration clamping, follow control, hidden views and translation alignment. Existing Agent, feedback and other frontend tests remain part of the full suite.

`frontend/tests/browser/coursePosition.mjs` serves an isolated production build on a random loopback port. Business APIs, Tutor answers and saved learning records are **fixtures**. Only local requests are allowed; unknown study commands fail. Video decode, playback, seeking, DOM layout, scrolling, history, refresh, focus and viewport behavior use real Chromium and real H.264 files. These checks do not establish backend authorization, real-provider quality, production media compatibility or real long-course acceptance.

Build into a directory that is not mounted by a running gateway. Wrap long checks with `scripts/dev/run_check.py` where that supervisor is available in the development checkout. A disk-gated checkout can be copied with the unchanged supervisor to a separate filesystem and checked there; keep sources, dependencies, media, logs and build output together on that filesystem.

Example commands from `frontend/` (run under the supervisor):

```bash
npm ci
npm run test:unit
npm run type-check
npm audit
npm run build -- --outDir /isolated/pr1/dist

ffmpeg -nostdin -f lavfi -i testsrc2=size=320x180:rate=12 -t 12 \
  -c:v libx264 -pix_fmt yuv420p -movflags +faststart /isolated/pr1/short.mp4
ffmpeg -nostdin -f lavfi -i testsrc2=size=64x64:rate=1 -t 3900 \
  -c:v libx264 -g 10 -pix_fmt yuv420p -movflags +faststart /isolated/pr1/long.mp4

npm run test:browser -- --dist /isolated/pr1/dist \
  --media /isolated/pr1/short.mp4 --long /isolated/pr1/long.mp4 \
  --chromium /path/to/chrome --output /isolated/pr1/browser-results
```

`--chromium` is optional if a Playwright Chromium installation is available. Keep generated media, screenshots and browser output out of Git.

| Flags for `coursePosition.mjs` | Browser coverage |
| --- | --- |
| No layout flags | Default lesson and classic compatibility cases |
| `--lesson` | Default lesson, including 10,000 cues over a 65-minute decoded synthetic video, bilingual reflow and keyboard jumps |
| `--classic` or `--continuous` | Earlier layouts, including seeking and browser history |
| `--review --classic` or `--review --continuous` | Course version checks, focus, failures and navigation races |
| `--models` | Display and recovery of saved model selections |
| `--baseline` or `--only <substring>` | Capture initial state or select one named scenario |

For the short decoded lesson, run `node tests/browser/lessonExperience.mjs --dist /isolated/pr1/dist --output /isolated/pr1/lesson` from `frontend/`. Add `--sources` for the focused bilingual source suite. It exercises the ten sample cues in Tutor answers, notes, solution steps and flashcards. Business records come from browser fixtures. The distinct service-backed demo and its limits are described in the [web experience notes](ll2/web-experience-plan.md).

## Release and rollback

The transcript window requires no migration. The passage-only Tutor and direct bilingual lookup depend on their compatible server capabilities. Before a separately authorized release, verify a complete real long course, authenticated backend evidence access/version changes, expired authorization and supported desktop/mobile browsers. Restore the prior frontend artifact through the normal release process to roll back the UI. Existing learning records require no conversion.
