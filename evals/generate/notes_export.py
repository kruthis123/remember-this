"""Split the public-benchmark sessions into work batches for hand note extraction.

Each batch holds the USER turns of a set of sessions, numbered by their index in
the session, so extracted notes can be traced back to the exact turn. Sessions
used by dev-subset cases come first, so the dev subset is complete before the
rest. Evidence flags are deliberately left out: every turn gets the same
treatment, whether or not it holds an answer.

    uv run python -m evals.generate.notes_export

OUTPUT (gitignored)
    evals/data/public/notes_work/batch_NNN.jsonl   one session per line
    evals/data/public/notes_work/index.json        batch -> session ids, dev flag
"""

import json

from evals.generate.public_common import OUT_DIR

WORK_DIR = OUT_DIR / "notes_work"
SOURCES = ("longmemeval", "stale")
BATCH_CHARS = 80_000


def _session_order() -> list[tuple[str, str, bool]]:
    """(source, session_id, is_dev) -- dev sessions first, each session once."""
    seen = set()
    dev, rest = [], []
    for source in SOURCES:
        cases = json.loads((OUT_DIR / f"{source}_cases.json").read_text(encoding="utf-8"))
        for case in sorted(cases, key=lambda c: (not c["dev"], c["id"])):
            for ref in case["sessions"]:
                key = (source, ref["session_id"])
                if key in seen:
                    continue
                seen.add(key)
                (dev if case["dev"] else rest).append((source, ref["session_id"], case["dev"]))
    return dev + rest


def _load_user_turns() -> dict[tuple[str, str], list[dict]]:
    turns = {}
    for source in SOURCES:
        with (OUT_DIR / f"sessions_{source}.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                record = json.loads(line)
                turns[(source, record["session_id"])] = [
                    {"turn": n, "content": t["content"]}
                    for n, t in enumerate(record["turns"])
                    if t["role"] == "user"
                ]
    return turns


def export() -> None:
    order = _session_order()
    user_turns = _load_user_turns()
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    for old in WORK_DIR.glob("batch_*.jsonl"):
        old.unlink()

    index, batch, size, total_chars = [], [], 0, 0

    def flush() -> None:
        nonlocal batch, size
        if not batch:
            return
        name = f"batch_{len(index):03d}"
        with (WORK_DIR / f"{name}.jsonl").open("w", encoding="utf-8") as handle:
            for record in batch:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        index.append({
            "batch": name,
            "dev": all(r["dev"] for r in batch),
            "sessions": [r["session_id"] for r in batch],
            "user_chars": size,
        })
        batch, size = [], 0

    for source, session_id, is_dev in order:
        turns = user_turns[(source, session_id)]
        chars = sum(len(t["content"]) for t in turns)
        # Never mix dev and non-dev sessions in one batch, so "dev done" is a
        # clean batch boundary.
        if batch and (size + chars > BATCH_CHARS or batch[-1]["dev"] != is_dev):
            flush()
        batch.append({"source": source, "session_id": session_id, "dev": is_dev, "turns": turns})
        size += chars
        total_chars += chars
    flush()

    (WORK_DIR / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    dev_batches = [b for b in index if b["dev"]]
    print(f"{len(index)} batches, {len(order)} sessions, {total_chars:,} user chars")
    print(f"  dev: {len(dev_batches)} batches, {sum(len(b['sessions']) for b in dev_batches)} sessions, "
          f"{sum(b['user_chars'] for b in dev_batches):,} chars")


if __name__ == "__main__":
    export()
