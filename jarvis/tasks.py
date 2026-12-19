from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path


class TaskStore:
    """Local to-do list backing the life-assistant module."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.tasks: list[dict] = []
        if path.exists():
            try:
                self.tasks = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self.tasks = []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.tasks, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def add(self, title: str) -> dict:
        task = {
            "id": uuid.uuid4().hex[:8],
            "title": title.strip(),
            "status": "open",
            "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        }
        self.tasks.append(task)
        self._save()
        return task

    def open_tasks(self) -> list[dict]:
        return [t for t in self.tasks if t["status"] == "open"]

    def complete(self, query: str) -> dict | None:
        for task in self.open_tasks():
            if query in task["title"] or query == task["id"]:
                task["status"] = "done"
                task["completed_at"] = (
                    datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
                )
                self._save()
                return task
        return None

    def summary(self) -> str:
        open_tasks = self.open_tasks()
        if not open_tasks:
            return "目前沒有未完成的待辦。"
        lines = [f"{i}. {t['title']}" for i, t in enumerate(open_tasks, 1)]
        return f"未完成待辦 {len(open_tasks)} 項：\n" + "\n".join(lines)
