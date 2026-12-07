"""Shared helpers for turning public memory benchmarks into eval cases.

Cases keep the benchmark's own structure -- sessions, turn roles, session dates,
question date, answer key -- and say nothing about how the bot ingests them.
Session text is large and repeated across questions, so it lives in a
deduplicated per-source store (gitignored, rebuilt from the source files) and
the committed case files reference sessions by id.
"""

import hashlib
import json
import random
from collections import defaultdict
from datetime import datetime
from pathlib import Path

SOURCE_DIR = Path("evals/data/source")
OUT_DIR = Path("evals/data/public")


def to_iso(timestamp: str, fmt: str) -> str:
    return datetime.strptime(timestamp, fmt).strftime("%Y-%m-%dT%H:%M")


def stable_rng(key: str) -> random.Random:
    # Seeded from the case/scenario id so re-running an adapter reproduces the
    # same sample regardless of iteration order or Python's hash randomisation.
    return random.Random(int(hashlib.sha256(key.encode()).hexdigest()[:16], 16))


def sample(population: list, k: int, key: str) -> list:
    if k >= len(population):
        return list(population)
    return stable_rng(key).sample(population, k)


class SessionStore:
    """Deduplicated session text, keyed by session id."""

    def __init__(self) -> None:
        self._sessions: dict[str, list[dict]] = {}

    def add(self, session_id: str, turns: list[dict]) -> str:
        clean = [{"role": t["role"], "content": t["content"]} for t in turns]
        existing = self._sessions.get(session_id)
        if existing is not None and existing != clean:
            # Same id but different text: keep both rather than silently
            # overwriting one question's evidence with another's.
            digest = hashlib.sha256(json.dumps(clean).encode()).hexdigest()[:8]
            session_id = f"{session_id}#{digest}"
        self._sessions[session_id] = clean
        return session_id

    def __len__(self) -> int:
        return len(self._sessions)

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for session_id, turns in self._sessions.items():
                handle.write(json.dumps({"session_id": session_id, "turns": turns}, ensure_ascii=False) + "\n")


def mark_dev(items: list[dict], stratum, quota: dict, seed_key: str) -> set:
    """Pick a fixed, stratified dev subset. Returns the selected ids.

    stratum(item) -> the quota key for that item; items must carry an "id".
    """
    groups = defaultdict(list)
    for item in items:
        groups[stratum(item)].append(item["id"])
    selected = set()
    for key, n in quota.items():
        pool = sorted(groups.get(key, []))
        selected.update(sample(pool, n, f"{seed_key}:{key}"))
    return selected


def write_cases(cases: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cases, indent=1, ensure_ascii=False), encoding="utf-8")
