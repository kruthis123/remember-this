"""Adapt LongMemEval into eval cases.

LongMemEval (Wu et al., ICLR 2025, arXiv:2410.10813), MIT licence.
    Code: https://github.com/xiaowu0162/LongMemEval
    Data: https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned

Uses the `_S` variant: each question has its own ~48-session haystack of dated
user/assistant chats, with the evidence sessions placed among unrelated filler.
Every case keeps all of its evidence sessions plus FILLER_PER_CASE filler
sessions sampled from that question's own haystack, with their original dates.

IN SCOPE (recall of what the user said):
    single-session-user   -> point_lookup
    multi-session         -> multi_session      (aggregation / synthesis across sessions)
    knowledge-update      -> knowledge_update   (latest value wins)
    temporal-reasoning    -> temporal_reasoning (ordering, durations, dates)
  Each includes its `_abs` abstention variants.

OUT OF SCOPE:
    single-session-assistant  -- asks what the assistant said; the bot only recalls the user.
    single-session-preference -- answer is a personalised-response rubric, not a fact.
    Any in-scope question whose evidence sits in an assistant turn, for the same reason.

SOURCE QUIRK: in `_S`, sessions on the question's own calendar day sometimes carry
a time later than question_date (evidence included -- 63 cases here). Day-level
dates are meaningful, intra-day times are not, so treat each question as asked
after all of its sessions. Dates are copied unchanged so the quirk stays visible.

USAGE
    curl -L -o evals/data/source/longmemeval_s_cleaned.json \\
      https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/main/longmemeval_s_cleaned.json
    uv run python -m evals.generate.adapt_longmemeval

OUTPUT
    evals/data/public/longmemeval_cases.json     (committed)
    evals/data/public/sessions_longmemeval.jsonl (gitignored, rebuilt by this script)
"""

import json
from collections import Counter

from evals.generate.public_common import (
    OUT_DIR,
    SOURCE_DIR,
    SessionStore,
    mark_dev,
    sample,
    to_iso,
    write_cases,
)

SOURCE = SOURCE_DIR / "longmemeval_s_cleaned.json"
CASES_OUT = OUT_DIR / "longmemeval_cases.json"
SESSIONS_OUT = OUT_DIR / "sessions_longmemeval.jsonl"

DATE_FMT = "%Y/%m/%d (%a) %H:%M"
FILLER_PER_CASE = 10

CATEGORY = {
    "single-session-user": "point_lookup",
    "multi-session": "multi_session",
    "knowledge-update": "knowledge_update",
    "temporal-reasoning": "temporal_reasoning",
}

# (category, expect_abstention) -> number of dev cases. Abstention cases are
# taken in full since each type only has 6-12.
DEV_QUOTA = {
    ("point_lookup", False): 20,
    ("point_lookup", True): 3,
    ("multi_session", False): 25,
    ("multi_session", True): 3,
    ("knowledge_update", False): 20,
    ("knowledge_update", True): 3,
    ("temporal_reasoning", False): 25,
    ("temporal_reasoning", True): 3,
}


def _has_assistant_evidence(item: dict) -> bool:
    return any(
        turn.get("has_answer") and turn["role"] == "assistant"
        for session in item["haystack_sessions"]
        for turn in session
    )


def adapt() -> None:
    if not SOURCE.exists():
        raise SystemExit(f"Source not found: {SOURCE} -- see USAGE in this file's docstring.")

    raw = json.loads(SOURCE.read_text(encoding="utf-8"))
    store = SessionStore()
    cases = []
    skipped = Counter()

    for item in raw:
        qtype = item["question_type"]
        if qtype not in CATEGORY:
            skipped[f"out of scope: {qtype}"] += 1
            continue
        if _has_assistant_evidence(item):
            skipped["evidence in an assistant turn"] += 1
            continue

        evidence_ids = set(item["answer_session_ids"])
        indices = range(len(item["haystack_sessions"]))
        evidence = [i for i in indices if item["haystack_session_ids"][i] in evidence_ids]
        filler_pool = [i for i in indices if i not in evidence]
        chosen = evidence + sample(filler_pool, FILLER_PER_CASE, item["question_id"])

        sessions = []
        for i in chosen:
            turns = item["haystack_sessions"][i]
            sessions.append({
                "session_id": store.add(item["haystack_session_ids"][i], turns),
                "date": to_iso(item["haystack_dates"][i], DATE_FMT),
                "is_evidence": i in evidence,
                "evidence_turns": [n for n, t in enumerate(turns) if t.get("has_answer")],
            })
        sessions.sort(key=lambda s: s["date"])

        is_abstention = item["question_id"].endswith("_abs")
        cases.append({
            "id": f"lme_{item['question_id']}",
            "source": "longmemeval",
            "source_id": item["question_id"],
            "source_type": qtype,
            "category": CATEGORY[qtype],
            "expect_abstention": is_abstention,
            "question": item["question"],
            "question_date": to_iso(item["question_date"], DATE_FMT),
            "reference_answer": str(item["answer"]),
            "grading": {"method": f"longmemeval:{qtype}{'_abs' if is_abstention else ''}"},
            "haystack": {
                "sessions_in_source": len(item["haystack_sessions"]),
                "sessions_included": len(sessions),
            },
            "sessions": sessions,
        })

    dev = mark_dev(cases, lambda c: (c["category"], c["expect_abstention"]), DEV_QUOTA, "longmemeval")
    for case in cases:
        case["dev"] = case["id"] in dev

    write_cases(cases, CASES_OUT)
    store.write(SESSIONS_OUT)

    print(f"wrote {len(cases)} cases to {CASES_OUT} ({sum(c['dev'] for c in cases)} in dev subset)")
    print(f"wrote {len(store)} unique sessions to {SESSIONS_OUT}")
    for (category, abstention), n in sorted(Counter((c["category"], c["expect_abstention"]) for c in cases).items()):
        print(f"  {category:<20} {'abstention' if abstention else 'answerable':<11} {n}")
    for reason, n in skipped.items():
        print(f"  skipped -- {reason}: {n}")


if __name__ == "__main__":
    adapt()
