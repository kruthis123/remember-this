# Build plan

Status index for implementation. Design is finished and lives in `docs/design/` (start at
`docs/design/README.md`); this file tracks *building* it.

Each step below has a detailed write-up in `docs/build/step-NN-*.md`, written once you reach that step —
they are teaching documents assuming no prior familiarity with the libraries involved, not just checklists.

## Steps

| # | Step | Status | Doc |
|---|---|---|---|
| 1 | Repo skeleton, uv setup, dependencies, `config.py` | done | `docs/build/step-01-skeleton.md` |
| 2 | Data layer — Postgres schema, pgvector, `repository.py` | done | `docs/build/step-02-data-layer.md` |
| 3 | Extraction — raw message to atomic facts, structured LLM output | done | `docs/build/step-03-extraction.md` |
| 4 | Retrieval — embeddings, vector search, strict/relaxed thresholds | done | `docs/build/step-04-retrieval.md` |
| 5 | Answer generation — citation, abstention | done | `docs/build/step-05-answer-generation.md` |
| 6 | Agent wiring — Pydantic AI, the two tools, loop bounds | done (clarification tool deferred, see ADR-002 amendment) | `docs/build/step-06-agent-wiring.md` |
| 7 | Observability — Langfuse tracing across every step | done (see note below) | `docs/build/step-07-observability.md` |
| 8 | Eval dataset generation and harness | done | `docs/build/step-08-eval-harness.md`, `step-08-metrics.md`, `step-08-hand-labelling.md`, `step-08-threshold-sweep.md` |
| 9 | Telegram bot — webhook, handlers, inline keyboards, idempotency | done — real end-to-end Telegram check passed against the live AWS deployment | `docs/build/step-09-telegram-bot.md` |
| 10 | Deploy — AWS Lambda zip package (swapped from Cloud Run and from a container image, see ADR-006 amendment), GitHub Actions on tag | done | `docs/build/step-10-deploy.md` |
| 11 | Public eval datasets — LongMemEval + STALE adapted into case files | in progress (cases generated; judges, harness ingest and baseline next) | `docs/build/step-11-public-eval-datasets.md` |

Steps 1–8 produce a working, measured agent with no Telegram involved at all — deliberate, per ADR-001's
eval-before-bot commitment. Telegram is wired in at step 9, after the eval loop already exists.

**Step 7 known limitation:** only `user_id` reliably surfaces as trace-level metadata in the Langfuse UI.
Config metadata (`llm_model`, `embedding_model`, `prompt_version`, thresholds) is confirmed sent correctly
via `propagate_attributes` (verified with `LANGFUSE_DEBUG=1` — the attributes are present in the exported
OTel span under `langfuse.trace.metadata.*`) but does not render visibly in the UI. Accepted for now since
these config values are currently static; if any of them change, note the change manually until the UI
surfacing is resolved or a workaround is found. See `docs/build/agent-manual-test-findings.md` for the
full investigation.

**Step 10 known deviation:** the original design (ADR-006) specified Cloud Run. GCP required a billing
account to be linked even for free-tier usage, which was declined, and AWS App Runner (the direct Cloud
Run equivalent) stopped accepting new customers before this project reached step 10. The service now runs
on AWS Lambda behind a Lambda Function URL instead — see ADR-006's amendment for the full reasoning and
what changed in `remember_this/bot/webhook.py` as a result. `USER_ID_SALT` is still a placeholder value in
the live deployment; it must be a real random secret before this is treated as more than a scratch
deployment, since it's what keeps hashed user ids in Langfuse non-reversible.

## Time expectation

The original four-weekend estimate (ADR-001/`constraints.md`) was soft even at the time, and steps 1–2 alone
took several review cycles each with real bugs caught along the way. A more realistic expectation, writing the
code yourself with review at each step, is **6–8 focused sessions**, front-loaded on steps 3–6 (extraction,
retrieval, answering, agent wiring), which are both the most novel material and the ones with no established
pattern to lean on yet. Step 8's dataset generation is partly delegated, so it costs less of your time than its
scope suggests. Step 10 is short in code but often has real-world friction (cloud auth, first-deploy debugging)
that doesn't show up in a line count.

## Working agreement

See `.kiro/steering/collaboration.md`. Default is: the user writes the code, gets a detailed write-up per step,
and review after. Code is written for the user only when explicitly asked.
