"""Adapt STALE into eval cases.

STALE: State Tracking And Latent Evaluation (arXiv:2605.06527), CC BY 4.0.
Distractor sessions in its haystacks derive from LongMemEval (MIT).
    Data: https://huggingface.co/datasets/STALEproj/STALE

Each of the 400 scenarios has an earlier user observation (M_old) and a later
one (M_new) that invalidates it without saying so -- Type I changes the same
attribute ("settling into my new place in Austin" vs "based in Seattle"), Type
II changes something upstream that implies the change. Both sit inside a
50-session dated haystack. Each case keeps the two relevant sessions plus
FILLER_PER_CASE filler sessions sampled from the scenario's own haystack.

IN SCOPE (one case per scenario per probe):
    dim1_query -> state_resolution   ("does the user still live in Seattle?")
    dim2_query -> premise_resistance (a request that presupposes the stale state)
OUT OF SCOPE:
    dim3_query -- implicit policy adaptation, i.e. personalised recommendations.

There are no reference answer strings: STALE grades whether a response shows
awareness of the updated state, using M_old, M_new and the explanation, which
the cases carry under "grading". Probes are asked after the whole history, so
question_date is the last session date in the full haystack.

USAGE
    curl -L -o evals/data/source/stale_T1_T2_400_FULL.json \\
      https://huggingface.co/datasets/STALEproj/STALE/resolve/main/T1_T2_400_FULL.json
    uv run python -m evals.generate.adapt_stale

OUTPUT
    evals/data/public/stale_cases.json     (committed)
    evals/data/public/sessions_stale.jsonl (gitignored, rebuilt by this script)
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

SOURCE = SOURCE_DIR / "stale_T1_T2_400_FULL.json"
CASES_OUT = OUT_DIR / "stale_cases.json"
SESSIONS_OUT = OUT_DIR / "sessions_stale.jsonl"

DATE_FMT = "%Y-%m-%d %H:%M"
FILLER_PER_CASE = 10

PROBES = {"dim1_query": "state_resolution", "dim2_query": "premise_resistance"}

# Scenarios, not cases: every dev scenario contributes both of its probes.
DEV_SCENARIO_QUOTA = {"T1": 13, "T2": 12}


def adapt() -> None:
    if not SOURCE.exists():
        raise SystemExit(f"Source not found: {SOURCE} -- see USAGE in this file's docstring.")

    raw = json.loads(SOURCE.read_text(encoding="utf-8"))
    store = SessionStore()
    cases = []

    scenarios = [{"id": item["uid"], "type": item["type"]} for item in raw]
    dev_scenarios = mark_dev(scenarios, lambda s: s["type"], DEV_SCENARIO_QUOTA, "stale")

    for item in raw:
        uid = item["uid"]
        old_index, new_index = item["relevant_session_index"]
        indices = range(len(item["haystack_session"]))
        filler_pool = [i for i in indices if i not in (old_index, new_index)]
        chosen = [old_index, new_index] + sample(filler_pool, FILLER_PER_CASE, uid)

        sessions = []
        for i in chosen:
            role = {old_index: "old_state", new_index: "new_state"}.get(i)
            sessions.append({
                "session_id": store.add(f"stale-{uid[:8]}-{i:02d}", item["haystack_session"][i]),
                "date": to_iso(item["timestamps"][i], DATE_FMT),
                "is_evidence": role is not None,
                "evidence_role": role,
            })
        sessions.sort(key=lambda s: s["date"])
        question_date = max(to_iso(t, DATE_FMT) for t in item["timestamps"])

        for key, probe in PROBES.items():
            cases.append({
                "id": f"stale_{uid[:8]}_{probe}",
                "source": "stale",
                "source_id": uid,
                "source_type": item["type"],
                "category": "implicit_update",
                "probe": probe,
                "expect_abstention": False,
                "question": item["probing_queries"][key],
                "question_date": question_date,
                "reference_answer": None,
                "grading": {
                    "method": f"stale:{probe}",
                    "conflict_type": item["type"],
                    "m_old": item["M_old"],
                    "m_new": item["M_new"],
                    "explanation": item["explanation"],
                },
                "haystack": {
                    "sessions_in_source": len(item["haystack_session"]),
                    "sessions_included": len(sessions),
                },
                "sessions": sessions,
                "dev": uid in dev_scenarios,
            })

    write_cases(cases, CASES_OUT)
    store.write(SESSIONS_OUT)

    print(f"wrote {len(cases)} cases to {CASES_OUT} ({sum(c['dev'] for c in cases)} in dev subset)")
    print(f"wrote {len(store)} unique sessions to {SESSIONS_OUT}")
    for (conflict_type, probe), n in sorted(Counter((c["source_type"], c["probe"]) for c in cases).items()):
        print(f"  {conflict_type} {probe:<20} {n}")


if __name__ == "__main__":
    adapt()
