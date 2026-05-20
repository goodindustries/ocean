from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any

DIMENSIONS = 128
TOKEN_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{2,}")


def memory_path(root: str | Path) -> Path:
    return Path(root).expanduser().resolve() / ".ocean" / "semantic_memory.jsonl"


def embed_text(text: str, *, dimensions: int = DIMENSIONS) -> list[float]:
    """Deterministic local embedding for offline semantic recall."""
    vector = [0.0] * dimensions
    tokens = TOKEN_RE.findall(text.lower())
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def remember(
    root: str | Path,
    *,
    actor_id: str,
    actor_name: str,
    text: str,
    source: str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    path = memory_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "actor_id": actor_id,
        "actor_name": actor_name,
        "source": source,
        "text": text.strip(),
        "embedding": embed_text(text),
        "metadata": metadata or {},
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry


def remember_team_messages(root: str | Path, messages: list[dict[str, Any]], *, user_message: str) -> None:
    for message in messages:
        body = str(message.get("body") or "").strip()
        if not body:
            continue
        remember(
            root,
            actor_id=str(message.get("actor_id") or ""),
            actor_name=str(message.get("actor_name") or ""),
            text=body,
            source="team_message",
            metadata={"user_message": user_message},
        )


def recall(
    root: str | Path,
    *,
    actor_id: str | None,
    query: str,
    limit: int = 3,
) -> list[dict[str, Any]]:
    query_embedding = embed_text(query)
    scored: list[tuple[float, dict[str, Any]]] = []
    for entry in _read_entries(memory_path(root)):
        if actor_id and entry.get("actor_id") not in {actor_id, "user"}:
            continue
        embedding = entry.get("embedding")
        if not isinstance(embedding, list):
            continue
        score = _cosine(query_embedding, embedding)
        if score <= 0:
            continue
        clean = {key: value for key, value in entry.items() if key != "embedding"}
        clean["score"] = round(score, 4)
        scored.append((score, clean))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [entry for _score, entry in scored[:limit]]


def actor_memory_summary(root: str | Path, *, actor_id: str, query: str, limit: int = 2) -> str:
    memories = recall(root, actor_id=actor_id, query=query, limit=limit)
    if not memories:
        return ""
    parts = []
    for memory in memories:
        text = str(memory.get("text") or "").strip()
        if text:
            parts.append(text)
    return " / ".join(parts)


def _read_entries(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            data = json.loads(line)
        except Exception:
            continue
        if isinstance(data, dict):
            entries.append(data)
    return entries


def _cosine(a: list[float], b: list[Any]) -> float:
    total = 0.0
    for left, right in zip(a, b):
        try:
            total += left * float(right)
        except (TypeError, ValueError):
            continue
    return total
