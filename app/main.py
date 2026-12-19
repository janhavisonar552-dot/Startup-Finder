"""Start Startup Finder: one window, one local server, nothing left behind."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import logging
import logging.handlers
import os
import secrets
import socket
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from . import APP_NAME
from .engines import add_engine_paths, apollo_settings, set_apollo_env, wellfound_config
from .paths import AppPaths
from .runlog import RunLog
from .settings import AppSettings, load_settings

log = logging.getLogger(__name__)
MUTEX_NAME = "Local\\StartupFinder"
SHUTDOWN_TIMEOUT = 40


def single_instance(name: str = MUTEX_NAME):
    """Hold a named mutex; None when another copy of the app already holds it."""
    if os.name != "nt":
        return object()
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return None
    return handle


def release_instance(handle) -> None:
    if os.name == "nt" and isinstance(handle, int):
        ctypes.windll.kernel32.CloseHandle(handle)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _Redact(logging.Filter):
    def __init__(self, get_secrets) -> None:
        super().__init__()
        self.get_secrets = get_secrets

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        for secret in self.get_secrets():
            if secret:
                message = message.replace(secret, "<redacted>")
        record.msg, record.args = message, ()
        return True


def setup_logging(paths: AppPaths, get_secrets) -> None:
    handler = logging.handlers.RotatingFileHandler(
        paths.logs / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    handler.addFilter(_Redact(get_secrets))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    for noisy in ("httpx", "httpcore", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _remove_older_than(paths: list[Path], days: int) -> None:
    cutoff = time.time() - days * 86400
    for path in paths:
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError as exc:
            log.warning("Could not remove old file %s: %s", path.name, exc)


def prune_diagnostics(folder: Path, days: int = 30) -> None:
    """Drop old Apollo screenshots and page dumps; they show people's names and emails."""
    _remove_older_than([*folder.glob("*.png"), *folder.glob("*.html")], days)


def prune_imports(folder: Path, days: int = 90) -> None:
    """Drop old per-run email inputs and copies of uploaded lists; a resumed run writes its own."""
    suffixes = {".csv", ".json", ".xlsx", ".xlsm"}
    _remove_older_than(
        [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in suffixes], days
    )


def closing_handler(window, is_running: Callable[[], bool], allow_close: threading.Event):
    """Window-closing callback: during a run, ask in the page instead of closing."""

    def on_closing() -> bool:
        if is_running() and not allow_close.is_set():
            # This runs on the GUI thread and evaluate_js waits for it, so ask from another thread.
            threading.Thread(
                target=window.evaluate_js, args=("window.app && window.app.askQuit()",), daemon=True
            ).start()
            return False
        return True

    return on_closing


def build_context(
    paths: AppPaths, settings: AppSettings, *, fake: bool = False, fake_speed: float = 0.6
):
    """Wire engines, pipeline, Telegram and the API context together."""
    set_apollo_env(paths, settings)
    add_engine_paths()
    from .pipeline import Pipeline
    from .server import AppContext
    from .telegram import Notifier

    holder = {"settings": settings}
    if fake:
        from . import fakes

        store = fakes.DevStore()
        scan = fakes.DevScan(store, fake_speed)
        emails = fakes.DevEmails(Path(settings.exports_dir), fake_speed)
        discovery = fakes.DevDiscovery(store, Path(settings.exports_dir))
        ledger, logins = fakes.DevLedger(), fakes.DevLogins()

        def reconfigure(new: AppSettings) -> None:
            emails.settings.exports_dir = discovery.exporter.cfg.export_dir = Path(new.exports_dir)

    else:
        from apollo_tool.apollo import ApolloBrowser
        from apollo_tool.db import Database
        from apollo_tool.runner import RunManager
        from startup_agent.discovery import DiscoveryService
        from startup_agent.jobs import ScanManager
        from startup_agent.sources.wellfound_browser import WellfoundBrowserCollector
        from startup_agent.store import Store

        from .logins import LoginHelper

        cfg = wellfound_config(paths, settings)
        cfg.ensure_dirs()
        store = Store(cfg.db_path)
        scan = ScanManager(cfg, store)
        discovery = DiscoveryService(cfg, store)
        ledger = Database(paths.apollo_db)
        emails = RunManager(apollo_settings(paths, settings), ledger)
        logins = LoginHelper(
            lambda: WellfoundBrowserCollector(
                scan.cfg, channel=scan.cfg.browser_channel, headless=False
            ),
            lambda: ApolloBrowser(emails.settings, hide_window_preference=False),
        )

        def reconfigure(new: AppSettings) -> None:
            cfg = wellfound_config(paths, new)
            cfg.ensure_dirs()
            scan.cfg = discovery.cfg = discovery.exporter.cfg = cfg
            emails.settings = emails.browser.settings = apollo_settings(paths, new)

    runlog = RunLog(paths.runs_file)
    runlog.close_stale()  # only one copy runs, so nothing is running yet
    pipeline = Pipeline(
        scan=scan,
        store=store,
        discovery=discovery,
        emails=emails,
        ledger=ledger,
        runlog=runlog,
        paths=paths,
        get_settings=lambda: holder["settings"],
        logins=logins,
        poll=0.05 if fake else 0.5,
    )
    notifier = Notifier(lambda: holder["settings"], pipeline)
    pipeline.notify = notifier.notify

    def apply(new: AppSettings) -> None:
        holder["settings"] = new
        set_apollo_env(paths, new)
        reconfigure(new)

    ctx = AppContext(
        paths=paths,
        pipeline=pipeline,
        logins=logins,
        runlog=runlog,
        store=store,
        ledger=ledger,
        discovery=discovery,
        emails=emails,
        settings=settings,
        on_settings_saved=apply,
    )
    return ctx, notifier


def _wait_until_up(url: str, token: str, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            request = urllib.request.Request(url + "/api/status", headers={"X-App-Token": token})
            with urllib.request.urlopen(request, timeout=2):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("The local server did not start.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="StartupFinder")
    parser.add_argument(
        "--no-window", action="store_true", help="development: serve the UI without a window"
    )
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)

    instance = single_instance()
    if instance is None:
        return 0  # already open; a second copy must not touch the browser profiles

    import uvicorn

    paths = AppPaths.default()
    paths.ensure()
    settings = load_settings(paths)
    fake = os.getenv("STARTUP_FINDER_FAKE_ENGINES") == "1"
    ctx, notifier = build_context(paths, settings, fake=fake)
    token = secrets.token_urlsafe(24)
    setup_logging(paths, lambda: [token, ctx.settings.telegram_token, ctx.settings.apollo_api_key])
    log.info("starting %s (fake engines: %s)", APP_NAME, fake)
    prune_diagnostics(paths.logs)
    prune_imports(paths.imports)

    from .server import build_app

    app = build_app(ctx, token)
    port = args.port or free_port()
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)
    )
    loop_holder: dict = {}

    async def serve() -> None:
        loop_holder["loop"] = asyncio.get_running_loop()
        notifier.start()
        await server.serve()

    thread = threading.Thread(target=lambda: asyncio.run(serve()), name="server", daemon=True)
    thread.start()
    _wait_until_up(url, token)

    def shutdown() -> None:
        async def stop_all() -> None:
            await ctx.pipeline.shutdown()
            await notifier.stop()

        try:
            asyncio.run_coroutine_threadsafe(stop_all(), loop_holder["loop"]).result(
                SHUTDOWN_TIMEOUT
            )
        except Exception:  # exiting anyway; the scan checkpoint is on disk
            log.exception("shutdown did not finish cleanly")
        server.should_exit = True
        thread.join(10)
        release_instance(instance)
        log.info("stopped")

    if args.no_window:
        print(f"{APP_NAME} is running at {url}/#{token}  (Ctrl+C to stop)", flush=True)
        try:
            while thread.is_alive():
                thread.join(0.5)
        except KeyboardInterrupt:
            pass
        shutdown()
        return 0

    import webview

    window = webview.create_window(
        APP_NAME,
        f"{url}/#{token}",
        width=1180,
        height=780,
        min_size=(960, 640),
        background_color="#F2F4F1",
        text_select=True,
    )
    if window is None:
        raise RuntimeError("pywebview could not create the app window")
    allow_close = threading.Event()
    on_closing = closing_handler(window, lambda: ctx.pipeline.running, allow_close)

    def quit_app() -> None:
        allow_close.set()
        window.destroy()

    def pick_folder(start: str) -> str | None:
        picked = window.create_file_dialog(webview.FileDialog.FOLDER, directory=start)
        return picked[0] if picked else None

    ctx.quit = quit_app
    ctx.pick_folder = pick_folder
    window.events.closing += on_closing
    webview.start(private_mode=True)
    shutdown()
    return 0
