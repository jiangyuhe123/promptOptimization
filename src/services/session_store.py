"""File-backed session and transcript persistence under the conversation folder."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_DIR = _PROJECT_ROOT / "conversation"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SessionStore:
    """One JSON file per session: metadata plus the full message transcript."""

    def __init__(self, directory: Path | None = None) -> None:
        self._dir = directory or _DEFAULT_DIR

    def _path(self, session_id: str) -> Path:
        return self._dir / f"{session_id}.json"

    def list_sessions(self) -> list[dict[str, Any]]:
        sessions = []
        if not self._dir.is_dir():
            return sessions
        for path in self._dir.glob("*.json"):
            data = self._read(path)
            if data is not None:
                sessions.append(self._metadata(data))
        sessions.sort(key=lambda item: item["updated_at"], reverse=True)
        return sessions

    def get(self, session_id: str) -> dict[str, Any] | None:
        data = self._read(self._path(session_id))
        return self._metadata(data) if data is not None else None

    def get_messages(self, session_id: str) -> list[dict[str, Any]]:
        data = self._read(self._path(session_id))
        return list(data.get("messages", [])) if data is not None else []

    def create(self, session_id: str, skill_id: str, title: str = "新的对话") -> dict[str, Any]:
        # Reuse an untouched empty session of the same skill so repeated
        # "new chat" clicks (or stale clients) do not pile up empty files.
        if title == "新的对话":
            for session in self.list_sessions():
                if (
                    session["skill_id"] == skill_id
                    and session["title"] == "新的对话"
                    and not self.get_messages(session["id"])
                ):
                    return session
        now = _now()
        data = {
            "id": session_id,
            "skill_id": skill_id,
            "title": title,
            "created_at": now,
            "updated_at": now,
            "messages": [],
        }
        self._write(session_id, data)
        return self._metadata(data)

    def delete(self, session_id: str) -> None:
        self._path(session_id).unlink(missing_ok=True)

    def prune_empty(self, keep_id: str | None = None) -> int:
        """Remove untouched empty sessions, keeping the newest per skill."""
        removed = 0
        kept_skills: set[str] = set()
        for session in self.list_sessions():  # newest first
            if session["id"] == keep_id:
                kept_skills.add(session["skill_id"])
                continue
            if session["title"] != "新的对话" or self.get_messages(session["id"]):
                continue
            if session["skill_id"] in kept_skills:
                self.delete(session["id"])
                removed += 1
            else:
                kept_skills.add(session["skill_id"])
        return removed

    def append_messages(
        self,
        session_id: str,
        new_messages: list[dict[str, Any]],
        *,
        retitle: bool = True,
    ) -> dict[str, Any] | None:
        data = self._read(self._path(session_id))
        if data is None:
            return None
        data.setdefault("messages", []).extend(new_messages)
        data["updated_at"] = _now()
        if retitle and data.get("title") == "新的对话":
            first_user = next(
                (m["content"] for m in data["messages"] if m.get("role") == "user"),
                "",
            )
            if first_user:
                data["title"] = first_user.strip()[:40]
        self._write(session_id, data)
        return self._metadata(data)

    @staticmethod
    def _metadata(data: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in data.items() if key != "messages"}

    def _read(self, path: Path) -> dict[str, Any] | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None
        return data if isinstance(data, dict) and data.get("id") else None

    def _write(self, session_id: str, data: dict[str, Any]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=".session-", dir=self._dir)
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.replace(temporary_path, self._path(session_id))
        finally:
            temporary_path.unlink(missing_ok=True)