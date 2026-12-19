"""Optional Telegram: notifications and three commands, only while the app is open.

The bot token is part of every API URL, so errors are re-raised without the
request details and nothing here logs a URL.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from .settings import AppSettings

log = logging.getLogger(__name__)

API = "https://api.telegram.org"
HELP_TEXT = "Commands: /status, /run (uses your saved settings), /stop"


class TelegramError(RuntimeError):
    pass


class TelegramClient:
    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            base_url=f"{API}/bot{token}/", timeout=40.0, transport=transport
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _call(self, method: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.post(method, **kwargs)
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TelegramError(f"Telegram could not be reached ({type(exc).__name__}).") from None
        if not data.get("ok"):
            raise TelegramError(str(data.get("description") or "Telegram refused the request."))
        return data.get("result")

    async def get_me(self) -> dict:
        return await self._call("getMe")

    async def get_updates(self, offset: int, timeout: int = 25) -> list[dict]:
        return await self._call(
            "getUpdates",
            json={"offset": offset, "timeout": timeout, "allowed_updates": ["message"]},
        )

    async def send_message(self, chat_id: str, text: str) -> None:
        await self._call(
            "sendMessage", json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        )

    async def send_document(self, chat_id: str, path: Path, caption: str = "") -> None:
        with path.open("rb") as handle:
            await self._call(
                "sendDocument",
                data={"chat_id": chat_id, "caption": caption},
                files={"document": (path.name, handle)},
            )


async def detect_chat_id(
    client: TelegramClient, wait_seconds: float = 60, poll_timeout: int = 10
) -> str:
    """Wait for someone to send /start to the bot in a private chat; return that chat id."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_seconds
    offset = 0
    while True:
        for update in await client.get_updates(offset, timeout=poll_timeout):
            offset = max(offset, int(update.get("update_id", 0)) + 1)
            msg = update.get("message") or {}
            chat = msg.get("chat") or {}
            if chat.get("type") == "private" and str(msg.get("text", "")).startswith("/start"):
                return str(chat["id"])
        if loop.time() >= deadline:
            return ""
        await asyncio.sleep(0.2 if poll_timeout == 0 else 0)


def status_text(status: dict) -> str:
    scan = status.get("scan") or {}
    emails = status.get("emails") or {}
    lines = [f"Stage: {status.get('stage', 'idle')}"]
    if scan:
        lines.append(f"New startups: {scan.get('new_verified', 0)}")
    if emails:
        lines.append(
            f"Emails: {emails.get('verified', 0)} verified, {emails.get('guessed', 0)} guessed, "
            f"{emails.get('credits', 0)} credits used"
        )
    attention = status.get("needs_attention")
    if attention:
        lines.append(f"Waiting for you: {attention.get('message', '')}")
    if status.get("error"):
        lines.append(f"Error: {status['error']}")
    return "\n".join(lines)


class Notifier:
    def __init__(
        self,
        get_settings: Callable[[], AppSettings],
        pipeline,
        client_factory: Callable[[str], TelegramClient] = TelegramClient,
    ) -> None:
        self.get_settings = get_settings
        self.pipeline = pipeline
        self.client_factory = client_factory
        self._client: TelegramClient | None = None
        self._client_token = ""
        self._task: asyncio.Task | None = None
        self._offset = 0

    def _active(self) -> tuple[TelegramClient, str] | None:
        s = self.get_settings()
        if not s.telegram_token or not s.telegram_chat_id:
            return None
        if self._client is None or self._client_token != s.telegram_token:
            self._client = self.client_factory(s.telegram_token)
            self._client_token = s.telegram_token
        return self._client, s.telegram_chat_id

    async def notify(self, kind: str, status: dict) -> None:
        if not self.get_settings().telegram_notify:
            return
        active = self._active()
        if active is None:
            return
        client, chat = active
        texts = {
            "started": "Startup Finder: run started.",
            "needs_attention": "Startup Finder needs you on the laptop.\n" + status_text(status),
            "finished": "Run finished.\n" + status_text(status),
            "stopped": "Run stopped.",
            "error": "Run stopped with an error.\n" + status_text(status),
        }
        try:
            await client.send_message(chat, texts.get(kind, status_text(status)))
            output = status.get("output_path") or ""
            if kind == "finished" and output and Path(output).is_file():
                await client.send_document(chat, Path(output), "Your Excel file")
        except TelegramError as exc:
            log.warning("Telegram notification failed: %s", exc)

    async def handle_update(self, update: dict) -> None:
        active = self._active()
        if active is None:
            return
        client, chat = active
        msg = update.get("message") or {}
        if str((msg.get("chat") or {}).get("id")) != chat:
            return  # only the owner's chat may control the app
        command = (
            str(msg.get("text", "")).strip().split()[0].split("@")[0].lower()
            if msg.get("text")
            else ""
        )
        if command == "/status":
            reply = status_text(self.pipeline.status())
        elif command == "/stop":
            if self.pipeline.running:
                await self.pipeline.stop()
                reply = "Stopping after the current step. Everything found so far is kept."
            else:
                reply = "Nothing is running."
        elif command == "/run":
            s = self.get_settings()
            try:
                await self.pipeline.start(s.new_per_run, s.find_emails)
                reply = f"Started: {s.new_per_run} new startups" + (
                    f", up to {s.new_per_run} credits." if s.find_emails else "."
                )
            except ValueError as exc:
                reply = str(exc)
        else:
            reply = HELP_TEXT
        await client.send_message(chat, reply)

    async def _loop(self) -> None:
        while True:
            active = self._active()
            if active is None:
                await asyncio.sleep(5)
                continue
            try:
                updates = await active[0].get_updates(self._offset, timeout=25)
                for update in updates:
                    self._offset = max(self._offset, int(update.get("update_id", 0)) + 1)
                    await self.handle_update(update)
            except TelegramError as exc:
                log.warning("Telegram polling failed: %s", exc)
                await asyncio.sleep(15)
            except Exception:  # polling must survive a bad update
                log.exception("Telegram update handling failed")
                await asyncio.sleep(5)

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="telegram")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if self._client is not None:
            await self._client.close()
            self._client = None
