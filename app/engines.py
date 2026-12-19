"""Connect the two existing engines to the app's folders and settings.

The Apollo engine reads its folders from the environment when it is first
imported (and creates them), so ``set_apollo_env`` must run before anything
imports ``apollo_tool``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .paths import AppPaths
from .settings import AppSettings

ENGINE_FOLDERS = ("Apollo", "wellfound")


def _base() -> Path:
    frozen = getattr(sys, "_MEIPASS", None)
    return Path(frozen) if frozen else Path(__file__).resolve().parent.parent


def add_engine_paths() -> None:
    for folder in ENGINE_FOLDERS:
        path = str(_base() / folder)
        if path not in sys.path:
            sys.path.insert(0, path)


def set_apollo_env(paths: AppPaths, s: AppSettings) -> None:
    values = {
        "APOLLO_PROFILE_DIR": paths.apollo_profile,
        "APOLLO_DB_PATH": paths.apollo_db,
        "APOLLO_IMPORTS_DIR": paths.imports,
        "APOLLO_UPLOADS_DIR": paths.imports / "uploads",
        "APOLLO_EXPORTS_DIR": Path(s.exports_dir),
        "APOLLO_LOGS_DIR": paths.logs,
        "APOLLO_PEOPLE_PAGES": s.people_pages,
        "APOLLO_BROWSER": s.browser,
        "APOLLO_HEADLESS": "0",
    }
    for key, value in values.items():
        os.environ[key] = str(value)


def apollo_settings(paths: AppPaths, s: AppSettings):
    from apollo_tool.config import Settings

    return Settings(
        root=paths.home,
        profile_dir=paths.apollo_profile,
        db_path=paths.apollo_db,
        imports_dir=paths.imports,
        uploads_dir=paths.imports / "uploads",
        exports_dir=Path(s.exports_dir),
        logs_dir=paths.logs,
        headless=False,
        people_pages=s.people_pages,
        api_key=s.apollo_api_key.strip(),
    )


def wellfound_config(paths: AppPaths, s: AppSettings):
    from startup_agent.config import Config

    low, high = s.size_range()
    return Config(
        db_path=paths.wellfound_db,
        import_dir=paths.imports,
        export_dir=Path(s.exports_dir),
        log_dir=paths.logs,
        browser_profile=paths.wellfound_profile,
        target_size_min=low,
        target_size_max=high,
        enable_wellfound_browser=True,
        startup_auto_scan=False,
        wellfound_size_ids=s.size_ids(),
        wellfound_size_labels=s.size_labels(),
        browser_channel=s.browser,
    )
