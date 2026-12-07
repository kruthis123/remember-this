"""Print one public-benchmark case with its sessions resolved, for hand review.

    uv run python -m evals.generate.show_public_case lme_6a1eabeb
    uv run python -m evals.generate.show_public_case stale_7c0ae4e7_state_resolution --all-turns

By default only evidence sessions are expanded (user turns only); filler sessions
are listed by date. --all-turns expands every session and includes assistant turns.
"""

import json
import sys

from evals.generate.public_common import OUT_DIR

TURN_CHARS = 400


def _load(case_id: str) -> tuple[dict, dict]:
    source = "stale" if case_id.startswith("stale_") else "longmemeval"
    cases = json.loads((OUT_DIR / f"{source}_cases.json").read_text(encoding="utf-8"))
    case = next((c for c in cases if c["id"] == case_id), None)
    if case is None:
        raise SystemExit(f"no case with id {case_id}")
    wanted = {s["session_id"] for s in case["sessions"]}
    sessions = {}
    with (OUT_DIR / f"sessions_{source}.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            if record["session_id"] in wanted:
                sessions[record["session_id"]] = record["turns"]
    return case, sessions


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    all_turns = "--all-turns" in sys.argv
    case, sessions = _load(sys.argv[1])

    print(f"{case['id']}  [{case['category']}{' / ' + case['probe'] if case.get('probe') else ''}]  dev={case['dev']}")
    print(f"Q ({case['question_date']}): {case['question']}")
    if case["reference_answer"] is not None:
        print(f"A: {case['reference_answer']}")
    if case["expect_abstention"]:
        print("expect abstention")
    for key in ("m_old", "m_new", "explanation"):
        if key in case["grading"]:
            print(f"{key}: {case['grading'][key]}")
    print()

    for ref in case["sessions"]:
        label = ref.get("evidence_role") or ("evidence" if ref["is_evidence"] else "filler")
        print(f"--- {ref['date']}  {label}  {ref['session_id']}")
        if not (ref["is_evidence"] or all_turns):
            continue
        evidence_turns = set(ref.get("evidence_turns", []))
        for n, turn in enumerate(sessions[ref["session_id"]]):
            if turn["role"] != "user" and not all_turns:
                continue
            marker = "*" if n in evidence_turns else " "
            print(f"  {marker}[{turn['role']}] {turn['content'][:TURN_CHARS].replace(chr(10), ' ')}")


if __name__ == "__main__":
    main()
