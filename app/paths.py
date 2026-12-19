"""Where the app keeps its data on the user's machine."""

from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from pathlib import Path

from . import APP_NAME


def documents_dir() -> Path:
    """The user's real Documents folder (it is often redirected to OneDrive)."""
    if os.name == "nt":
        buffer = ctypes.create_unicode_buffer(260)
        # CSIDL_PERSONAL = 5
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buffer) == 0 and buffer.value:
            return Path(buffer.value)
    return Path.home() / "Documents"


@dataclass(frozen=True)
class AppPaths:
    home: Path

    @classmethod
    def default(cls) -> AppPaths:
        override = os.getenv("STARTUP_FINDER_HOME", "").strip()
        if override:
            return cls(Path(override))
        base = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return cls(Path(base) / APP_NAME)

    @property
    def settings_file(self) -> Path:
        return self.home / "settings.json"

    @property
    def data(self) -> Path:
        return self.home / "data"

    @property
    def wellfound_db(self) -> Path:
        return self.data / "startups.db"

    @property
    def apollo_db(self) -> Path:
        return self.data / "apollo.db"

    @property
    def runs_file(self) -> Path:
        return self.data / "runs.jsonl"

    @property
    def wellfound_profile(self) -> Path:
        return self.home / "profiles" / "wellfound"

    @property
    def apollo_profile(self) -> Path:
        return self.home / "profiles" / "apollo"

    @property
    def imports(self) -> Path:
        return self.home / "imports"

    @property
    def logs(self) -> Path:
        return self.home / "logs"

    def ensure(self) -> None:
        for folder in (
            self.data,
            self.wellfound_profile,
            self.apollo_profile,
            self.imports,
            self.logs,
        ):
            folder.mkdir(parents=True, exist_ok=True)
