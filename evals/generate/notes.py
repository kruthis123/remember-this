"""Tools for the hand-written notes that turn benchmark chats into note-style messages.

    uv run python -m evals.generate.notes show   batch_000 [--sessions 0-19]
    uv run python -m evals.generate.notes verify batch_000 [batch_001 ...] | --all
    uv run python -m evals.generate.notes merge
    uv run python -m evals.generate.notes status

Notes files live at evals/data/public/notes/batch_NNN.txt, one per work batch
(see notes_export.py), in this format:

    @@ <session_id>
    <turn> | <span copied verbatim from that user turn>
    <turn> | <another span, same or later turn>
    @@ <next session_id>            <- a session with no lines has no notes

Every session in the work batch must appear, in the same order. Spans from the
same turn are joined with a space to form that turn's note. The rules for what
to keep are in docs/build/step-11-public-eval-datasets.md ("Notes").
"""

import json
import re
import sys
from collections import defaultdict

from evals.generate.public_common import OUT_DIR, write_cases

WORK_DIR = OUT_DIR / "notes_work"
NOTES_DIR = OUT_DIR / "notes"
SOURCES = ("longmemeval", "stale")

_QUOTES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u2014": "-", "\u2013": "-"})


def _norm(text: str) -> str:
    # Copying by hand can turn curly quotes/dashes straight and reflow
    # whitespace; neither changes what the user said.
    return re.sub(r"\s+", " ", text.translate(_QUOTES)).strip()


def _work_batch(name: str) -> list[dict]:
    path = WORK_DIR / f"{name}.jsonl"
    # split("\n"), not splitlines(): session text contains raw U+2028/U+2029,
    # which splitlines() treats as line breaks inside a JSON record.
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]


def _parse_notes(name: str) -> tuple[list[tuple[str, list[tuple[int, str, int]]]], list[str]]:
    """Returns ([(session_id, [(turn, span, line_no)])], errors)."""
    path = NOTES_DIR / f"{name}.txt"
    sessions, errors = [], []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").split("\n"), start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("@@ "):
            sessions.append((line[3:].strip(), []))
            continue
        match = re.match(r"^(\d+)\s*\|\s*(.+)$", line)
        if not match or not sessions:
            errors.append(f"line {line_no}: not '@@ <session_id>' or '<turn> | <span>': {raw[:80]}")
            continue
        sessions[-1][1].append((int(match.group(1)), match.group(2).strip(), line_no))
    return sessions, errors


def verify(name: str) -> list[str]:
    if not (NOTES_DIR / f"{name}.txt").exists():
        return [f"{name}: no notes file"]
    work = _work_batch(name)
    parsed, errors = _parse_notes(name)

    expected = [s["session_id"] for s in work]
    got = [sid for sid, _ in parsed]
    if got != expected:
        missing = [s for s in expected if s not in got]
        extra = [s for s in got if s not in expected]
        if missing:
            errors.append(f"missing sessions ({len(missing)}): {', '.join(missing[:5])}")
        if extra:
            errors.append(f"unknown sessions: {', '.join(extra[:5])}")
        if not missing and not extra:
            errors.append("sessions are not in work-batch order")

    turns_by_session = {s["session_id"]: {t["turn"]: _norm(t["content"]) for t in s["turns"]} for s in work}
    for session_id, spans in parsed:
        turns = turns_by_session.get(session_id, {})
        seen = set()
        for turn, span, line_no in spans:
            if turn not in turns:
                errors.append(f"line {line_no}: {session_id} has no user turn {turn}")
            elif _norm(span) not in turns[turn] and _norm(span[:1].swapcase() + span[1:]) not in turns[turn]:
                errors.append(f"line {line_no}: not verbatim in {session_id} turn {turn}: {span[:90]}")
            if (turn, span) in seen:
                errors.append(f"line {line_no}: duplicate span")
            seen.add((turn, span))
    return [f"{name}: {e}" for e in errors]


def _batch_names(all_batches: bool, names: list[str]) -> list[str]:
    if all_batches:
        return [b["batch"] for b in json.loads((WORK_DIR / "index.json").read_text())]
    return names


def _show(name: str, session_range: str | None) -> None:
    work = _work_batch(name)
    start, end = 0, len(work) - 1
    if session_range:
        start, end = (int(x) for x in session_range.split("-"))
    print(f"{name}: sessions {start}-{min(end, len(work) - 1)} of {len(work)}")
    for i, session in enumerate(work[start:end + 1], start=start):
        print(f"\n@@ {session['session_id']}    (#{i}, {session['source']})")
        for turn in session["turns"]:
            print(f"[{turn['turn']}] {turn['content']}")


def _collect_notes() -> dict[str, dict[int, str]]:
    """session_id -> {turn: note text}, from every notes file that verifies."""
    notes = {}
    for path in sorted(NOTES_DIR.glob("batch_*.txt")):
        if verify(path.stem):
            continue
        for session_id, spans in _parse_notes(path.stem)[0]:
            by_turn = defaultdict(list)
            for turn, span, _ in spans:
                by_turn[turn].append(span)
            notes[session_id] = {turn: " ".join(parts) for turn, parts in sorted(by_turn.items())}
    return notes


def merge() -> None:
    notes = _collect_notes()
    for source in SOURCES:
        path = OUT_DIR / f"{source}_cases.json"
        cases = json.loads(path.read_text(encoding="utf-8"))
        complete = 0
        for case in cases:
            refs = case["sessions"]
            for ref in refs:
                ref.pop("notes", None)
                if ref["session_id"] in notes:
                    ref["notes"] = [{"turn": t, "text": text} for t, text in notes[ref["session_id"]].items()]
            done = all(ref["session_id"] in notes for ref in refs)
            case["notes_complete"] = done
            complete += done
        write_cases(cases, path)
        print(f"{source}: notes merged; {complete}/{len(cases)} cases complete "
              f"({sum(c['notes_complete'] for c in cases if c['dev'])}/{sum(c['dev'] for c in cases)} dev)")
    _evidence_report()


def _evidence_report() -> None:
    lme = json.loads((OUT_DIR / "longmemeval_cases.json").read_text(encoding="utf-8"))
    lost = []
    for case in lme:
        if not case.get("notes_complete"):
            continue
        for ref in case["sessions"]:
            kept = {n["turn"] for n in ref.get("notes", [])}
            for turn in ref["evidence_turns"]:
                if turn not in kept:
                    lost.append(f"{case['id']} {ref['session_id']} turn {turn}")
    stale = json.loads((OUT_DIR / "stale_cases.json").read_text(encoding="utf-8"))
    empty_state = sorted({
        f"{c['source_id'][:8]} {r['evidence_role']}"
        for c in stale if c.get("notes_complete")
        for r in c["sessions"] if r["is_evidence"] and not r.get("notes")
    })
    print(f"LongMemEval evidence turns with no note: {len(lost)}")
    for line in lost[:40]:
        print(f"  {line}")
    print(f"STALE old/new-state sessions with no note: {len(empty_state)}")
    for line in empty_state[:40]:
        print(f"  {line}")


def status() -> None:
    index = json.loads((WORK_DIR / "index.json").read_text())
    done = {p.stem for p in NOTES_DIR.glob("batch_*.txt")}
    for group, batches in (("dev", [b for b in index if b["dev"]]), ("rest", [b for b in index if not b["dev"]])):
        finished = [b["batch"] for b in batches if b["batch"] in done]
        print(f"{group}: {len(finished)}/{len(batches)} batches have notes files")


def main() -> None:
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    command, rest = args[0], args[1:]
    if command == "show":
        session_range = rest[rest.index("--sessions") + 1] if "--sessions" in rest else None
        _show(rest[0], session_range)
    elif command == "verify":
        errors = [e for name in _batch_names("--all" in rest, [r for r in rest if r != "--all"]) for e in verify(name)]
        print("\n".join(errors) if errors else "ok")
        sys.exit(1 if errors else 0)
    elif command == "merge":
        merge()
    elif command == "status":
        status()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
