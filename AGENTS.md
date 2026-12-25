# Project direction

LectureLens is a course-grounded Study Agent project, currently experimental. The user's priority is Agent application engineering. Use [the product and architecture contract](docs/AGENT_PRODUCT_CONTRACT.md) when choosing the next implementation step.

## Ownership

- Put learning-task decisions, tool orchestration, context selection, Session/Run state, learning artifacts and future feedback/memory in `agent-service/` (Python).
- Keep Java responsible for authentication, course/media ingestion, authoritative Evidence/version/deletion checks, and the authenticated browser gateway. Change Java when an Agent capability or a concrete reliability defect requires it.
- PostgreSQL owns Agent execution state and derived indexes. MySQL owns course/business facts. Preserve ownership checks at tool boundaries; do not introduce cross-service writes to the other service's tables.
- The course Tutor is experimental and lives in `agent-service/src/lecturelens_real_eval/tutor/`.
- Treat media ingestion as a deterministic preparation workflow. Treat ordinary course QA as a separate RAG path. Neither proves model-directed Agent behavior by itself.

## Feature acceptance

- For an Agent capability, identify the learner goal, model-selected tools, observations that affect the next decision, stored outcome, and failure/stop conditions.
- Keep tool calls bounded, authorized and replayable. Preserve cancellation, persistent budgets, version fences, idempotency and checkpoint recovery.
- Report execution/protocol tests separately from real-model task quality. Deterministic providers verify mechanics, not model intelligence.
- Preserve failed evaluation trials, frozen candidate identity and held-out data boundaries. Do not relabel evaluated incorrect outputs as successes to pass a gate.
- Frozen evaluation candidates (AU, Phase 1-E/E3) are historical evidence: never edit them. A product behavior change creates a new candidate with independent fresh holdout data. A frozen trial's protocol limits bind only that trial. Current Study Agent status: [FINAL_AU](eval/phase-completion/FINAL_AU.md).
- Every length, count or deadline limit needs a product, UI, cost or safety reason. Define it once and share it across schema, prompt and tests. Do not fit output to a limit with compression prompts, truncation or repair loops.
- Before assessing quality, check the [maintenance probes](eval/study-development-20261115.md), [L4 benchmark](eval/l4-benchmark/README.md) and [paired Tutor holdout](eval/ll-p16-holdout/RESULTS.md). The [2.0 plan](docs/ll2/README.md) separates open failures from current protocol checks.
- The baseline at `70fbe1c` uses development source identity `study-content-fce4d4e7cf91a757`. For later commits, verify `DEVELOPMENT_AGENT` in [acceptance_cost.py](agent-service/src/lecturelens_agent/study/acceptance_cost.py) against [the decision agent manifest](agent-service/src/lecturelens_agent/study/study_decision_agent_manifest.json) and attach real-model evidence for that identity when making a quality claim. Phase 0 and the L1 cleanup scope are tracked in [the product stages](docs/PRODUCT_STAGES.md).
- Prefer changes that improve the Agent learning flow, observations, context, tools or measured task outcomes. Backend-only platform expansion needs a concrete dependency in that flow.

## Verification and communication

- For Agent runtime changes, use meaningful Python tests and a separate PostgreSQL test database. Skipped database tests are not a complete pass. Follow the linked L2 documents for real-provider evaluation.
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
