# Step 11 — Public eval datasets (LongMemEval + STALE)

Scope is being widened to latest-value, aggregation and timeline questions (see the upcoming
ADR-001/003/004 amendments). Instead of hand-writing cases for those again, this step adapts two
externally authored benchmarks into case files. The design changes come *after* a baseline run against
these cases, so every enhancement gets a before/after number — the same eval-first rule as phase 0.

This step only produces data. No bot code changes.

## The two datasets

**LongMemEval** (Wu et al., ICLR 2025, MIT). 500 questions, each with its own haystack of ~48 dated
user↔assistant chat sessions (the `_S` variant). Facts are usually stated *in passing inside a request*
("By the way, I'm hoping to beat my personal best time of 25:50") — which is why the earlier attempt to
feed these turns through the router failed, and why the case files now keep sessions intact instead of
flattening them into notes.

**STALE** (arXiv:2605.06527, CC BY 4.0). 400 scenarios where a later user statement invalidates an
earlier one *without saying so*: Type I changes the same attribute ("settling into my new place in
Austin" vs "based in Seattle"), Type II changes something upstream that implies the change. Each sits in
a 50-session haystack. There are no answer strings — responses are judged for awareness of the updated
state.

## Scope decisions

The bot stays a recall bot, so anything that grades personalised assistant behaviour is excluded.

| Source | Kept | Excluded |
|---|---|---|
| LongMemEval | `single-session-user` → `point_lookup`, `multi-session` → `multi_session`, `knowledge-update` → `knowledge_update`, `temporal-reasoning` → `temporal_reasoning`, plus each type's `_abs` abstention cases | `single-session-assistant` (recalls what the assistant said), `single-session-preference` (answer is a personalisation rubric), 3 questions whose evidence is in an assistant turn |
| STALE | probe dim1 → `state_resolution` ("does the user still live in Seattle?"), dim2 → `premise_resistance` (a request that presupposes the stale state) | dim3, implicit policy adaptation — personalised recommendations |

Timeline questions are in because LongMemEval requires them (127 + 6 cases).

## Files

| File | Committed | What |
|---|---|---|
| `evals/generate/public_common.py` | yes | date normalisation, seeded sampling, session store, dev-subset selection |
| `evals/generate/adapt_longmemeval.py` | yes | LongMemEval → cases (replaces the dead single-type adapter from step 8) |
| `evals/generate/adapt_stale.py` | yes | STALE → cases |
| `evals/generate/show_public_case.py` | yes | print one case with sessions resolved, for hand review |
| `evals/data/public/longmemeval_cases.json` | yes | 411 cases |
| `evals/data/public/stale_cases.json` | yes | 800 cases (400 scenarios × 2 probes) |
| `evals/data/public/sessions_*.jsonl` | no | session text, ~120MB, rebuilt by the adapters |
| `evals/data/source/*.json` | no | raw downloads, ~600MB |

Session text is kept out of git for size, not licence — both licences allow redistribution with
attribution. Case files reference sessions by id.

## Case format

Deliberately says nothing about how the bot ingests. That belongs to the harness, so the ingest design
can change without regenerating cases.

```json
{
  "id": "lme_6a1eabeb",
  "source": "longmemeval",              // or "stale"
  "source_id": "6a1eabeb",
  "source_type": "knowledge-update",    // original label (STALE: "T1" / "T2")
  "category": "knowledge_update",
  "probe": "state_resolution",          // STALE only
  "expect_abstention": false,
  "question": "What was my personal best time in the charity 5K run?",
  "question_date": "2023-06-25T13:22",
  "reference_answer": "25 minutes and 50 seconds (or 25:50)",   // STALE: null
  "grading": {"method": "longmemeval:knowledge-update"},
  //   STALE: {"method": "stale:premise_resistance", "conflict_type", "m_old", "m_new", "explanation"}
  "haystack": {"sessions_in_source": 48, "sessions_included": 12},
  "sessions": [
    {"session_id": "answer_a25d4a91_1", "date": "2023-05-23T13:01",
     "is_evidence": true, "evidence_turns": [4]}          // STALE: "evidence_role": "old_state" | "new_state"
  ],
  "dev": false
}
```

`sessions` is sorted by date. `grading.method` picks the judge prompt later: LongMemEval's official
evaluation uses a different judge prompt per question type, and STALE judges against `m_old`, `m_new`
and `explanation` rather than a reference string.

## Sampling

- **Haystack.** Each case keeps all evidence sessions plus 10 filler sessions sampled from *that
  question's own* haystack, with their original dates — so filler is realistic and correctly dated,
  never invented. `FILLER_PER_CASE` in each adapter controls this; raising it raises difficulty and cost
  together.
- **Dev subset.** A fixed stratified subset for day-to-day runs: 102 LongMemEval cases (20–25 per
  category plus 3 abstention cases each) and 25 STALE scenarios (13 Type I, 12 Type II, both probes) =
  152 cases. The full 1,211 is for milestones.
- Both samples are seeded from case/scenario ids, so re-running an adapter reproduces the same files.

## Notes — chats turned into note-style messages

The bot is something you send notes to; the benchmarks are chats where facts are buried inside requests
("Can you help me find information on bronchitis? By the way, I had a follow-up with Dr. Thompson on
March 20th…"). Each user turn was read by hand (no model in the loop) and reduced to the parts where the
user states something about themselves, **copied verbatim**. The original sessions stay in the case
files, so the harness can run either mode.

Why verbatim and not paraphrase: STALE tests updates that never say "I moved" ("settling into my new
place in Austin"), and LongMemEval's knowledge updates are equally indirect ("hoping to beat my personal
best of 25:50"). Rewriting would make them explicit and erase what is being tested. Verbatim spans can
also be checked mechanically (`notes verify`), so nothing can be invented.

**Keep** — anything the user states about themselves or their own life:
- facts, events, appointments, purchases, possessions, numbers, names, dates and times as written
- plans, intentions, goals ("I'm hoping to beat…", "I think I'll ask Dr. Patel about…")
- people they know and what they say about them ("my sister lives in…")
- their habits, preferences, opinions and feelings about specific things ("I hardly ever buy a
  physical newspaper anymore")
- a fact presupposed inside a question, when a verbatim span reads as a statement on its own
  ("my next soccer game is with my coworkers")

**Drop** — requests, questions, thanks and pleasantries, reactions to the assistant ("That makes
sense"), hypotheticals ("If you were moving to…"), general-knowledge statements, and text the user pastes
for the assistant to work on (code, essays, documents, role-play prompts) unless it contains a personal
statement in the user's own voice.

**How spans are cut**
- A span is contiguous text from one turn. It may start or end mid-sentence to cut off a request ("I'm
  training for another charity 5K run coming up" from "…coming up and I was wondering if you could…").
- Leading discourse markers are dropped by starting the span after them ("By the way, ", "Also, ",
  "Yeah, "). The first letter's case may differ; curly/straight quotes and whitespace are ignored.
- Include an adjacent clause verbatim when the statement needs it to make sense.
- Never paraphrase, resolve pronouns, fix typos, make an implicit fact explicit, or add a date.
- When unsure whether something is a personal statement, keep it: an extra filler note is cheap, a
  dropped evidence turn breaks a case.

Spans from one turn are joined with a space into that turn's note, dated with its session. Each
session's notes go into `evals/data/public/notes/batch_NNN.txt` (committed, readable on its own);
`notes merge` copies them into the case files as `sessions[].notes`, and marks `notes_complete` per case.

**Coverage — deliberately partial.** Notes exist for 106 of 176 work batches:

| | Cases with notes (`notes_complete`) |
|---|---|
| LongMemEval | 411 / 411 (all) |
| STALE | 216 / 800 = 108 scenarios (56 Type I, 52 Type II), including all 25 dev scenarios |

The other ~290 STALE scenarios were left out on purpose: ~100 scenarios gives roughly ±10 points per
Type I/II × probe cell, and every case costs a full ingest on each eval run. The harness should run only
cases with `notes_complete: true`. One LongMemEval evidence turn (`lme_efc3f7c2`, "No, that's all for
now") is a mislabel in the source and has no note; the real evidence for that case is in its other session.

Re-running an adapter rewrites the case files without notes — run `notes merge` afterwards.

```
uv run python -m evals.generate.notes_export          # work batches, dev sessions first
uv run python -m evals.generate.notes show batch_000 --sessions 0-19
uv run python -m evals.generate.notes verify --all
uv run python -m evals.generate.notes merge          # also reports evidence turns that lost their note
uv run python -m evals.generate.notes status
```

## Cost, measured on the dev subset

| | Cases | Unique sessions | User turns | User text |
|---|---|---|---|---|
| LongMemEval | 102 | 1,219 | 6,301 | 1.56M chars |
| STALE | 50 | 300 | 1,727 | 0.47M chars |

Roughly 8,000 user turns / 500K tokens of user text per dev run before any question is asked.
LongMemEval sessions are almost never shared between dev cases (1,219 unique of 1,230), so caching
stored memories *across runs* matters far more than across cases. Whether extraction runs per turn
(~8,000 calls) or per session (~1,500) is the first ingest design decision, and it is mostly a cost one.

## Source quirks to know about

- **LongMemEval same-day times.** In 63 cases, a session on the question's own calendar day has a time
  later than `question_date` — including evidence sessions. Day-level dates are meaningful; intra-day
  times are not. Treat each question as asked after all of its sessions. Dates are copied unchanged so
  this stays visible.
- **STALE question date.** STALE has none; probes are asked after the full history, so `question_date`
  is the last session date in the full 50-session haystack.
- **STALE `M_old` is paraphrased** inside its session in 125 of 400 scenarios — the relevant session is
  still correct (it is the dataset's own label), the exact sentence just differs.
- **LongMemEval answers** are short reference strings written for an LLM judge ("25 minutes and 50
  seconds (or 25:50)", "3"), not expected literal output.

## Regenerate

```bash
mkdir -p evals/data/source
curl -L -o evals/data/source/longmemeval_s_cleaned.json \
  https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/main/longmemeval_s_cleaned.json
curl -L -o evals/data/source/stale_T1_T2_400_FULL.json \
  https://huggingface.co/datasets/STALEproj/STALE/resolve/main/T1_T2_400_FULL.json
uv run python -m evals.generate.adapt_longmemeval
uv run python -m evals.generate.adapt_stale
uv run python -m evals.generate.show_public_case lme_6a1eabeb
```

## Next

1. **Judges.** Port LongMemEval's per-type judge prompts and write STALE's state-awareness judge for the
   two kept probes, then validate both against hand labels the same way as step 8 before trusting them.
2. **Harness ingest.** A minimal path that feeds sessions to the current bot, skipping the router,
   reusing stored memories across runs.
3. **Baseline run** on the dev subset with the current bot. Its failure profile drives the design.

## Done when

- `git status` shows the two case files and four scripts, and no `sessions_*.jsonl`.
- Re-running both adapters produces byte-identical case files.
- `show_public_case` on a few cases per category shows the evidence turn actually supports the
  reference answer (or, for STALE, that the `new_state` session really invalidates `old_state`).
