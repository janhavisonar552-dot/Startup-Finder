import asyncio
import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app.engines import add_engine_paths
from app.paths import AppPaths
from app.runlog import RunLog
from app.settings import AppSettings

add_engine_paths()

from app.server import AppContext, build_app
from app.telegram import Notifier, TelegramClient, TelegramError, detect_chat_id

TOKEN = "123456:SECRET-token"


class Bot:
    """A fake Telegram Bot API behind httpx.MockTransport."""

    def __init__(self, updates=None, fail=False):
        self.updates = list(updates or [])
        self.fail = fail
        self.sent = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fail:
            raise httpx.ConnectError("boom", request=request)
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"username": "finder_bot"}})
        if method == "getUpdates":
            updates, self.updates = self.updates, []
            return httpx.Response(200, json={"ok": True, "result": updates})
        if method in ("sendMessage", "sendDocument"):
            body = request.content.decode("utf-8", "replace")
            self.sent.append((method, body))
            return httpx.Response(200, json={"ok": True, "result": {}})
        return httpx.Response(404, json={"ok": False, "description": "Not Found"})

    def client(self, token=TOKEN):
        return TelegramClient(token, transport=httpx.MockTransport(self.handler))


def message(chat_id, text, update_id=1, chat_type="private"):
    return {
        "update_id": update_id,
        "message": {"chat": {"id": chat_id, "type": chat_type}, "text": text},
    }


class FakePipeline:
    def __init__(self):
        self.running = False
        self.stopped = False
        self.started = []

    def status(self):
        return {
            "stage": "websites",
            "running": self.running,
            "scan": {"new_verified": 4},
            "emails": {},
            "needs_attention": None,
            "output_path": "",
            "error": "",
        }

    async def stop(self):
        self.stopped = True

    async def start(self, new_startups, find_emails):
        self.started.append((new_startups, find_emails))


def notifier(bot, settings, pipeline=None):
    return Notifier(lambda: settings, pipeline or FakePipeline(), client_factory=bot.client)


def test_get_me_returns_username():
    assert asyncio.run(Bot().client().get_me())["username"] == "finder_bot"


def test_network_error_hides_token():
    with pytest.raises(TelegramError) as info:
        asyncio.run(Bot(fail=True).client().get_me())
    assert TOKEN not in str(info.value)


def test_other_chat_ignored():
    bot = Bot()
    pipeline = FakePipeline()
    n = notifier(bot, AppSettings(telegram_token=TOKEN, telegram_chat_id="42"), pipeline)
    asyncio.run(n.handle_update(message(99, "/stop")))
    assert pipeline.stopped is False
    assert bot.sent == []


def test_stop_command_from_owner():
    bot = Bot()
    pipeline = FakePipeline()
    pipeline.running = True
    n = notifier(bot, AppSettings(telegram_token=TOKEN, telegram_chat_id="42"), pipeline)
    asyncio.run(n.handle_update(message(42, "/stop")))
    assert pipeline.stopped is True
    assert "Stopping" in bot.sent[0][1]


def test_status_command_replies():
    bot = Bot()
    n = notifier(bot, AppSettings(telegram_token=TOKEN, telegram_chat_id="42"))
    asyncio.run(n.handle_update(message(42, "/status")))
    method, body = bot.sent[0]
    assert method == "sendMessage"
    assert "websites" in body.lower()


def test_run_command_uses_settings():
    bot = Bot()
    pipeline = FakePipeline()
    s = AppSettings(telegram_token=TOKEN, telegram_chat_id="42", new_per_run=7)
    asyncio.run(notifier(bot, s, pipeline).handle_update(message(42, "/run")))
    assert pipeline.started == [(7, True)]


def test_detect_chat_id_reads_start():
    bot = Bot(updates=[message(555, "hello", 1), message(777, "/start", 2)])
    assert asyncio.run(detect_chat_id(bot.client(), wait_seconds=1, poll_timeout=0)) == "777"


def test_detect_chat_id_times_out_empty():
    assert asyncio.run(detect_chat_id(Bot().client(), wait_seconds=0.05, poll_timeout=0)) == ""


def test_notify_disabled_without_chat():
    bot = Bot()
    asyncio.run(
        notifier(bot, AppSettings(telegram_token=TOKEN)).notify("finished", FakePipeline().status())
    )
    assert bot.sent == []


def test_notify_finished_sends_file(tmp_path):
    out = tmp_path / "run.xlsx"
    out.write_bytes(b"x")
    bot = Bot()
    status = {**FakePipeline().status(), "stage": "done", "output_path": str(out)}
    asyncio.run(
        notifier(bot, AppSettings(telegram_token=TOKEN, telegram_chat_id="42")).notify(
            "finished", status
        )
    )
    assert [m for m, _ in bot.sent] == ["sendMessage", "sendDocument"]


def test_notify_swallows_network_error(caplog):
    bot = Bot(fail=True)
    with caplog.at_level(logging.DEBUG):
        asyncio.run(
            notifier(bot, AppSettings(telegram_token=TOKEN, telegram_chat_id="42")).notify(
                "started", {}
            )
        )
    assert "Telegram" in caplog.text
    assert TOKEN not in caplog.text


# ------------------------------------------------------------- API endpoints
@pytest.fixture
def api(tmp_path):
    paths = AppPaths.default()
    paths.ensure()
    bot = Bot(updates=[message(777, "/start", 2)])
    ctx = AppContext(
        paths=paths,
        pipeline=FakePipeline(),
        logins=None,
        runlog=RunLog(paths.runs_file),
        store=None,
        ledger=None,
        discovery=None,
        emails=None,
        settings=AppSettings(telegram_token=TOKEN, exports_dir=str(tmp_path)),
        telegram_client=bot.client,
    )
    return TestClient(build_app(ctx, "t"), headers={"X-App-Token": "t"})


def test_api_telegram_test_uses_saved_token(api):
    response = api.post("/api/telegram/test", json={"token": "set"})
    assert response.json() == {"ok": True, "username": "finder_bot"}


def test_api_telegram_test_needs_token(api):
    assert (
        api.post("/api/telegram/test", json={"token": ""}).status_code == 200
    )  # falls back to saved token


def test_api_telegram_detect(api):
    response = api.post("/api/telegram/detect", json={"token": "set", "wait_seconds": 1})
    assert response.json() == {"chat_id": "777"}


def test_api_telegram_error_is_400(tmp_path):
    paths = AppPaths.default()
    paths.ensure()
    ctx = AppContext(
        paths=paths,
        pipeline=FakePipeline(),
        logins=None,
        runlog=RunLog(paths.runs_file),
        store=None,
        ledger=None,
        discovery=None,
        emails=None,
        settings=AppSettings(exports_dir=str(tmp_path)),
        telegram_client=Bot(fail=True).client,
    )
    client = TestClient(build_app(ctx, "t"), headers={"X-App-Token": "t"})
    response = client.post("/api/telegram/test", json={"token": TOKEN})
    assert response.status_code == 400
    assert TOKEN not in json.dumps(response.json())
    assert client.post("/api/telegram/test", json={"token": ""}).status_code == 400
