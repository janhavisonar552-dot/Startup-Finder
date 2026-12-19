"""A short history of runs, kept as JSON lines."""

from __future__ import annotations

import json
import threading
from pathlib import Path


class RunLog:
    def __init__(self, path: Path, keep: int = 500) -> None:
        self.path = path
        self.keep = keep
        self._lock = threading.Lock()

    def _read(self) -> list[dict]:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        entries = []
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
        return entries

    def _write(self, entries: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            "".join(json.dumps(e) + "\n" for e in entries[-self.keep :]), encoding="utf-8"
        )
        tmp.replace(self.path)

    def add(self, entry: dict) -> None:
        with self._lock:
            self._write([*self._read(), entry])

    def update(self, run_id: str, **fields) -> None:
        with self._lock:
            entries = self._read()
            for entry in entries:
                if entry.get("run_id") == run_id:
                    entry.update(fields)
            self._write(entries)

    def close_stale(self) -> None:
        """A run still marked running when the app starts was cut off when the app closed."""
        with self._lock:
            entries = self._read()
            stale = [e for e in entries if e.get("status") == "running"]
            for entry in stale:
                entry["status"] = "stopped"
                entry["error"] = (
                    entry.get("error")
                    or "Startup Finder was closed while this run was going. Everything found before that is saved."
                )
            if stale:
                self._write(entries)

    def recent(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return list(reversed(self._read()))[:limit]

    def get(self, run_id: str) -> dict | None:
        return next((e for e in self.recent(self.keep) if e.get("run_id") == run_id), None)
