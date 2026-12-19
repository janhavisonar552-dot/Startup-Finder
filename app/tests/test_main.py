import asyncio
import socket
from pathlib import Path

from app.main import build_context, free_port, prune_diagnostics, release_instance, single_instance
from app.paths import AppPaths
from app.settings import AppSettings


def test_second_instance_gets_none():
    first = single_instance("Local\\StartupFinderTest")
    assert first is not None
    try:
        assert single_instance("Local\\StartupFinderTest") is None
    finally:
        release_instance(first)
    again = single_instance("Local\\StartupFinderTest")
    assert again is not None
    release_instance(again)


def test_free_port_is_bindable():
    port = free_port()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))


def _paths():
    paths = AppPaths.default()
    paths.ensure()
    return paths


def test_fake_engines_run_completes(tmp_path):
    settings = AppSettings(exports_dir=str(tmp_path / "out"))

    async def go():
        ctx, _notifier = build_context(_paths(), settings, fake=True, fake_speed=0.0)
        await ctx.pipeline.start(new_startups=3, find_emails=True)
        for _ in range(500):
            status = ctx.pipeline.status()
            if not status["running"]:
                return ctx, status
            await asyncio.sleep(0.01)
        raise AssertionError(ctx.pipeline.status())

    ctx, status = asyncio.run(go())
    assert status["stage"] == "done"
    assert Path(status["output_path"]).is_file()
    assert Path(status["output_path"]).is_relative_to(tmp_path / "out")
    assert ctx.runlog.recent()[0]["credits_used"] == 3  # one per new startup at most


def test_settings_saved_reconfigures_engines(tmp_path):
    ctx, _ = build_context(_paths(), AppSettings(exports_dir=str(tmp_path / "a")))
    try:
        updated = AppSettings(
            browser="chrome", people_pages=4, size_to="SIZE_11_50", exports_dir=str(tmp_path / "b")
        )
        ctx.on_settings_saved(updated)
        assert ctx.pipeline.scan.cfg.browser_channel == "chrome"
        assert ctx.pipeline.scan.cfg.target_size_max == 50
        assert ctx.discovery.exporter.cfg.export_dir == tmp_path / "b"
        assert ctx.emails.settings.people_pages == 4
        assert ctx.emails.browser.settings.exports_dir == tmp_path / "b"
    finally:
        ctx.store.close()


def test_old_screenshots_and_page_dumps_are_removed(tmp_path):
    # Apollo saves a screenshot per revealed email; they hold people's details and must not pile up forever.
    import os
    import time

    old = time.time() - 31 * 86400
    for name in ("revealed_1.png", "challenge_1.html", "app.log.1"):
        (tmp_path / name).write_text("x")
        os.utime(tmp_path / name, (old, old))
    (tmp_path / "revealed_2.png").write_text("x")
    prune_diagnostics(tmp_path, days=30)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["app.log.1", "revealed_2.png"]


def test_old_run_inputs_and_uploads_are_removed(tmp_path):
    # Every run and upload leaves a file in imports/; only old ones go, and nothing else there.
    import os
    import time

    from app.main import prune_imports

    uploads = tmp_path / "uploads"
    uploads.mkdir()
    old = time.time() - 91 * 86400
    for path in (
        tmp_path / "run_1.csv",
        uploads / "20260101_ab12_list.xlsx",
        tmp_path / "notes.txt",
    ):
        path.write_text("x")
        os.utime(path, (old, old))
    (tmp_path / "run_2.csv").write_text("x")
    prune_imports(tmp_path, days=90)
    left = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())
    assert left == ["notes.txt", "run_2.csv"]


def test_closing_during_a_run_asks_in_the_page_without_blocking_the_gui_thread():
    # evaluate_js waits for a reply that the GUI thread delivers; calling it inside the
    # closing handler (which runs on that thread) froze the app.
    import threading
    import time

    from app.main import closing_handler

    handler_returned = threading.Event()
    calls = []

    class Window:
        def evaluate_js(self, script):
            calls.append((threading.get_ident(), handler_returned.wait(2), script))

    allow_close = threading.Event()
    on_closing = closing_handler(Window(), lambda: True, allow_close)
    assert on_closing() is False
    handler_returned.set()
    deadline = time.monotonic() + 3
    while not calls and time.monotonic() < deadline:
        time.sleep(0.01)
    thread_id, ran_after_return, script = calls[0]
    assert thread_id != threading.get_ident()
    assert ran_after_return is True
    assert "askQuit" in script


def test_closing_is_allowed_when_idle_or_after_quit():
    import threading

    from app.main import closing_handler

    class Window:
        def evaluate_js(self, script):
            raise AssertionError("must not ask")

    allow_close = threading.Event()
    assert closing_handler(Window(), lambda: False, allow_close)() is True
    allow_close.set()
    assert closing_handler(Window(), lambda: True, allow_close)() is True
