"""User settings: what to search for, how hard, and where things go."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import APP_NAME
from .dpapi import protect, unprotect
from .paths import AppPaths, documents_dir

log = logging.getLogger(__name__)

SIZE_ID_PREFIX = "form-input--companySizes--"
# (Wellfound filter id suffix, label, min people, max people)
SIZE_BUCKETS: list[tuple[str, str, int, int]] = [
    ("SIZE_1_10", "1-10", 1, 10),
    ("SIZE_11_50", "11-50", 11, 50),
    ("SIZE_51_200", "51-200", 51, 200),
    ("SIZE_201_500", "201-500", 201, 500),
    ("SIZE_501_1000", "501-1000", 501, 1000),
    ("SIZE_1001_5000", "1001-5000", 1001, 5000),
    ("SIZE_5000_PLUS", "5000+", 5001, 10_000_000),
]
_BUCKET_INDEX = {suffix: i for i, (suffix, *_rest) in enumerate(SIZE_BUCKETS)}
BROWSERS = ("msedge", "chrome")


def _default_exports() -> str:
    moved = os.getenv("STARTUP_FINDER_HOME", "").strip()
    if moved:  # a moved data folder (dev, tests) keeps its Excel files with it
        return str(Path(moved) / "Excel")
    return str(documents_dir() / APP_NAME)


@dataclass
class AppSettings:
    size_from: str = "SIZE_1_10"
    size_to: str = "SIZE_1_10"
    new_per_run: int = 25
    delay_seconds: float = 2.0
    retries: int = 2
    retry_incomplete: bool = True
    find_emails: bool = True
    people_pages: int = 2
    browser: str = "msedge"
    show_browser: bool = False
    telegram_token: str = ""
    telegram_chat_id: str = ""
    telegram_notify: bool = True
    apollo_api_key: str = ""
    exports_dir: str = field(default_factory=_default_exports)

    def _buckets(self) -> list[tuple[str, str, int, int]]:
        return SIZE_BUCKETS[_BUCKET_INDEX[self.size_from] : _BUCKET_INDEX[self.size_to] + 1]

    def size_ids(self) -> tuple[str, ...]:
        return tuple(SIZE_ID_PREFIX + bucket[0] for bucket in self._buckets())

    def size_labels(self) -> tuple[str, ...]:
        return tuple(f"{bucket[1]} employees" for bucket in self._buckets())

    def size_range(self) -> tuple[int, int]:
        buckets = self._buckets()
        return buckets[0][2], buckets[-1][3]

    def validate(self) -> AppSettings:
        if self.size_from not in _BUCKET_INDEX or self.size_to not in _BUCKET_INDEX:
            raise ValueError("Team size must be one of Wellfound's size options.")
        if _BUCKET_INDEX[self.size_from] > _BUCKET_INDEX[self.size_to]:
            raise ValueError("Team size 'from' must not be larger than 'to'.")
        _check_range("New startups per run", self.new_per_run, 1, 200)
        _check_range("Delay between pages", self.delay_seconds, 0.5, 60)
        _check_range("Retries per page", self.retries, 0, 5)
        _check_range("People pages per company", self.people_pages, 1, 5)
        if self.browser not in BROWSERS:
            raise ValueError("Browser must be Edge or Chrome.")
        if not str(self.exports_dir).strip():
            raise ValueError("Choose a folder for the Excel files.")
        chat = self.telegram_chat_id.strip()
        if chat and not chat.lstrip("-").isdigit():
            raise ValueError("Telegram chat id must be a number.")
        return self

    def public_dict(self) -> dict:
        data = asdict(self)
        data["telegram_token"] = "set" if self.telegram_token else ""
        data["apollo_api_key"] = "set" if self.apollo_api_key else ""
        return data


def _check_range(label: str, value, low, high) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"{label} must be between {low:g} and {high:g}.")


def coerce(data: dict, base: AppSettings | None = None) -> AppSettings:
    """Build settings from loose data; each bad field keeps the base value."""
    result = AppSettings(**asdict(base)) if base else AppSettings()
    for f in fields(AppSettings):
        if f.name not in data:
            continue
        default = getattr(result, f.name)
        raw = data[f.name]
        try:
            if isinstance(default, bool):
                value = (
                    raw if isinstance(raw, bool) else str(raw).lower() in {"1", "true", "yes", "on"}
                )
            elif isinstance(default, int):
                value = int(raw)
            elif isinstance(default, float):
                value = float(raw)
            else:
                value = str(raw)
        except TypeError, ValueError:
            continue
        candidate = AppSettings(**{**asdict(result), f.name: value})
        try:
            candidate.validate()
        except ValueError:
            continue
        result = candidate
    return result


def load_settings(paths: AppPaths) -> AppSettings:
    try:
        data = json.loads(paths.settings_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return AppSettings()
    except OSError, ValueError:
        log.warning("settings file unreadable, using defaults")
        return AppSettings()
    if not isinstance(data, dict):
        return AppSettings()
    secret = data.pop("telegram_token_protected", "")
    apollo_secret = data.pop("apollo_api_key_protected", "")
    data.pop("telegram_token", None)
    data.pop("apollo_api_key", None)
    settings = coerce(data)
    try:
        settings.telegram_token = unprotect(secret)
    except OSError, ValueError:
        log.warning("stored Telegram token could not be decrypted; it was cleared")
    try:
        settings.apollo_api_key = unprotect(apollo_secret)
    except OSError, ValueError:
        log.warning("stored Apollo API key could not be decrypted; it was cleared")
    return settings


def save_settings(paths: AppPaths, settings: AppSettings) -> None:
    settings.validate()
    data = asdict(settings)
    data["telegram_token_protected"] = protect(data.pop("telegram_token"))
    data["apollo_api_key_protected"] = protect(data.pop("apollo_api_key"))
    paths.settings_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = paths.settings_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(paths.settings_file)
