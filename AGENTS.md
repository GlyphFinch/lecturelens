# Project direction

LectureLens is a course-grounded Study Agent project, currently experimental. The user's priority is Agent application engineering. Use [current product evidence](docs/ll2/feedback.md) and the [ownership contract](docs/AGENT_PRODUCT_CONTRACT.md) when choosing the next implementation step.

## Ownership

- Put learning-task decisions, tool orchestration, context selection, Session/Run state, learning artifacts and future feedback/memory in `agent-service/` (Python).
- Keep Java responsible for authentication, course/media ingestion, authoritative Evidence/version/deletion checks, and the authenticated browser gateway. Change Java when an Agent capability or a concrete reliability defect requires it.
- PostgreSQL owns Agent execution state and derived indexes. MySQL owns course/business facts. Preserve ownership checks at tool boundaries; do not introduce cross-service writes to the other service's tables.
- The course Tutor is experimental and lives in `agent-service/src/lecturelens_real_eval/tutor/`.
- Treat media ingestion as a deterministic preparation workflow. Treat ordinary course QA as a separate RAG path. Neither proves model-directed Agent behavior by itself.

## Feature acceptance

- Use the simplest workflow that fits the learner goal. Single exercises use a fixed problem/solution sequence. Assess only the saved attempt the learner selected. Keep grading keys out of the coaching request and check whether guidance leaves the next inference to the learner. Require evidence that a model-selected action changes the outcome before adding a planning loop.
- For an Agent capability, identify the learner goal, model-selected tools, observations that affect the next decision, stored outcome, and failure/stop conditions.
- Keep tool calls bounded, authorized and replayable. Preserve cancellation, persistent budgets, version fences, idempotency and checkpoint recovery.
- Report execution/protocol tests separately from real-model task quality. Deterministic providers verify mechanics, not model intelligence.
- Preserve failed evaluation trials, frozen candidate identity and held-out data boundaries. Do not relabel evaluated incorrect outputs as successes to pass a gate.
- Frozen evaluation candidates (AU, Phase 1-E/E3) are historical evidence: never edit them. A product behavior change creates a new candidate with independent fresh holdout data. A frozen trial's protocol limits bind only that trial. Historical Study Agent status in [FINAL_AU](eval/phase-completion/FINAL_AU.md).
- Every length, count or deadline limit needs a product, UI, cost or safety reason. Define it once and share it across schema, prompt and tests. Do not fit output to a limit with compression prompts, truncation or repair loops.
- For Study identity run `.venv/bin/python -c "from lecturelens_agent.study.acceptance_cost import DEVELOPMENT_AGENT, verify_development_agent; print(DEVELOPMENT_AGENT, verify_development_agent())"` in `agent-service/`. For Tutor record the Git commit and `flash_ledger.build_digest()`. Preserve earlier manifests and their verification fixtures.
- Use [the latest trial report](docs/ll2/feedback.md) to separate exploratory comparisons from independent evaluations. Report every assigned item, including non-delivery. Score retrieval, factual support, learning goals and execution separately. Do not use a known goal as fresh holdout evidence.
- Prefer changes that improve the Agent learning flow, observations, context, tools or measured task outcomes. Backend-only platform expansion needs a concrete dependency in that flow.

## Verification and communication

- For Agent runtime changes, use meaningful Python tests and a separate PostgreSQL test database. Skipped database tests are not a complete pass. For new exercise trials, freeze the candidate and course materials before execution. Use the offline reconciliation instructions in the latest trial report.
- Each worktree uses its own `agent-service/.venv` (`uv sync --frozen --offline`); another worktree's venv imports that worktree's code. The test database must be named `lecturelens_agent_test`. Report failures caused by missing frozen fixtures (`PHASE1D_FAILURE_ZIP`, the acceptance database) separately from regressions.
- Run checks appropriate to the changed layer; documentation-only edits do not require starting the service stack.
- For long local development checks, use `scripts/dev/run_check.py` and [the process execution guide](docs/LOCAL_CHECK_EXECUTION.md). Cancel the new supervisor and wait for its terminal record; do not suspend a sudo child or use broad process-name matching. Keep frozen evaluation runners and evidence unchanged.
- Keep README, architecture and deployment instructions consistent with actual code. State implemented, experimental and planned capabilities separately. Current quality limitations remain visible when presenting the project as a Study Agent.
- Preserve existing uncommitted work. Keep provider credentials, downloaded media and private evaluation records out of Git.

## CI triggers

- CI skips changes limited to root-level Markdown, `docs/`, `agent-service/README.md` or `LICENSE`. Every `eval/` PR runs change detection, and edits to eval fixtures run the tests that read them. Backend resources, scripts and mixed changes run full CI. See [CI routing](docs/CI.md).
- A small code change may carry `[skip ci]` in the commit message: one module, roughly 30 lines or fewer, no dependency, `.github/`, database migration, security or `agent-service/src/lecturelens_agent/study/` change. Run the targeted local tests first and report the command and pass count.
- Every other change and every phase's final candidate commit run the full CI. For a code change, the last push before a merge must not use `[skip ci]`. Use `workflow_dispatch` for a manual full run.
- The frontend audit step fails on any npm advisory of low, moderate, high or critical severity via `scripts/ci/npm_audit_gate.py`. Add an entry to `frontend/audit-allowlist.json` only for an advisory with no fixed release; each entry names the package, reason, owner, added date and an expiry no more than 30 days later (the script enforces the window). Renew only after re-checking upstream, and delete the entry when the gate warns it is no longer reported.

## Documentation and comments

- Comments explain invariants, constraints, races, failure semantics or non-obvious trade-offs; preserve authority, idempotency, privacy and recovery explanations.
- Do not narrate obvious code execution.
- Public docs describe current behavior and link to evidence; experiment chronology belongs in `eval/` or history documents.
- Prefer concise engineering statements over tutorial-style prose and repeated caveats.

## Paid execution

- Follow the owner's current execution policy. On the project host read `~/.agents/policies/PAID_EXECUTION_POLICY.md` before running work. Authorization is scoped to the owner and environment. A clone grants no spending permission.
- Before sending requests, record the batch ID, purpose, destination for evidence, maximum sends, concurrency, deadline and stop conditions. Count across tools and delegated work. Keep one writer per worktree.
- Deduplicate by intent and input fingerprint. Reconcile uncertain outcomes without resending. Stop after two attempts without new evidence or progress, and on authorization, payment or quota failures.
- Report sends, retries, unknown outcomes and available usage or cost. Mark unavailable figures UNKNOWN. Preserve historical budgets and frozen experiments.
