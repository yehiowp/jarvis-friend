from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

CATEGORIES = (
    "identity", "preference", "episodic", "project", "semantic",
    "task", "financial", "health", "private", "procedural",
)


class MemoryStore:
    """Local long-term memory: categorized JSON records with provenance.

    Follows the merged spec: every record carries category, source,
    confidence, timestamp, sensitivity and status. Secrets never belong here.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.records: list[dict] = []
        if path.exists():
            try:
                self.records = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self.records = []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.records, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def add(
        self,
        content: str,
        category: str = "preference",
        source: str = "user_instruction",
        confidence: str = "confirmed",
        sensitivity: str = "normal",
    ) -> dict:
        record = {
            "id": uuid.uuid4().hex[:12],
            "category": category if category in CATEGORIES else "semantic",
            "content": content.strip(),
            "source": source,
            "confidence": confidence,
            "updated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "sensitivity": sensitivity,
            "scope": "jarvis",
            "status": "active",
        }
        self.records.append(record)
        self._save()
        return record

    def search(self, query: str, limit: int = 8) -> list[dict]:
        """語意搜尋：字元 n-gram TF-IDF 餘弦排序，中文免分詞。"""
        active = [r for r in self.records if r.get("status") == "active"]
        if not query.strip():
            return active[-limit:]
        import math
        from collections import Counter

        def grams(text: str) -> Counter:
            t = "".join(text.split())
            return Counter(t[i:i + 2] for i in range(len(t) - 1)) or Counter(t)

        q = grams(query)
        scored = []
        for r in active:
            d = grams(r["content"])
            dot = sum(q[g] * d[g] for g in q if g in d)
            norm = math.sqrt(sum(v * v for v in q.values())) * math.sqrt(
                sum(v * v for v in d.values())) or 1
            scored.append((dot / norm, r))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [r for score, r in scored if score > 0.05][:limit]

    def deactivate(self, query: str) -> int:
        count = 0
        for record in self.records:
            if record.get("status") == "active" and query in record["content"]:
                record["status"] = "inactive"
                count += 1
        if count:
            self._save()
        return count

    def context_block(self, limit: int = 12) -> str:
        active = [r for r in self.records if r.get("status") == "active"][-limit:]
        if not active:
            return ""
        lines = [f"- [{r['category']}] {r['content']}" for r in active]
        return "已知長期記憶（可能過期，與使用者最新說法衝突時以最新為準）：\n" + "\n".join(lines)
