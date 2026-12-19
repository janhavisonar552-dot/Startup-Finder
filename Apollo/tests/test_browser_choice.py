from pathlib import Path

import pytest
from apollo_tool import apollo
from apollo_tool.apollo import ApolloError, _browser_binary

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


@pytest.fixture
def installed(monkeypatch):
    present: set[str] = set()
    monkeypatch.setattr(apollo.shutil, "which", lambda _name: None)
    monkeypatch.setattr(Path, "is_file", lambda self: str(self) in present)
    monkeypatch.delenv("APOLLO_CHROME_PATH", raising=False)
    return present


def test_edge_preferred_when_selected(installed, monkeypatch):
    installed.update({EDGE, CHROME})
    monkeypatch.setenv("APOLLO_BROWSER", "msedge")
    assert _browser_binary() == EDGE


def test_chrome_preferred_when_selected(installed, monkeypatch):
    installed.update({EDGE, CHROME})
    monkeypatch.setenv("APOLLO_BROWSER", "chrome")
    assert _browser_binary() == CHROME


def test_falls_back_to_chrome(installed, monkeypatch):
    installed.add(CHROME)
    monkeypatch.setenv("APOLLO_BROWSER", "msedge")
    assert _browser_binary() == CHROME


def test_explicit_path_wins(installed, monkeypatch):
    installed.update({EDGE, r"D:\custom\chrome.exe"})
    monkeypatch.setenv("APOLLO_CHROME_PATH", r"D:\custom\chrome.exe")
    assert _browser_binary() == r"D:\custom\chrome.exe"


def test_none_found_raises_apollo_error(installed, monkeypatch):
    monkeypatch.setenv("APOLLO_BROWSER", "msedge")
    with pytest.raises(ApolloError, match="Neither Microsoft Edge nor Google Chrome"):
        _browser_binary()


@pytest.fixture
def debug_server():
    """A stand-in for a browser already running on the profile with debugging on."""
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/json/version" else 404)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


def test_active_port_read_from_profile(tmp_path, debug_server):
    (tmp_path / "DevToolsActivePort").write_text(f"{debug_server}\n/devtools/browser/x\n")
    assert apollo._active_port(tmp_path) == debug_server


def test_active_port_missing_or_dead_is_none(tmp_path):
    assert apollo._active_port(tmp_path) is None
    (tmp_path / "DevToolsActivePort").write_text("1\n")
    assert apollo._active_port(tmp_path) is None


def test_plan_wall_seen_on_upgrade_page_or_trial_modal():
    assert apollo._plan_wall("https://app.apollo.io/#/settings/plans/upgrade", "")
    body = "Your Professional trial has ended\nKeep the workflows you built during your trial. Pick a plan, cancel anytime."
    assert apollo._plan_wall("https://app.apollo.io/#/people", body)
    assert not apollo._plan_wall("https://app.apollo.io/#/people", "People  Companies  Lists")


def test_stray_browser_script_matches_only_this_profile():
    script = apollo._stray_browser_script(Path(r"C:\Users\O'Neil\Startup Finder\profiles\apollo"))
    assert (
        "'c:\\users\\o''neil\\startup finder\\profiles\\apollo'" in script
    )  # quote escaped for PowerShell
    assert "msedge.exe" in script and "chrome.exe" in script
    assert "Stop-Process" in script
    assert "Wait-Process" in script  # the profile is only free once the processes are gone
    assert "ToLowerInvariant" in script  # Windows paths compare without case


class _Launcher:
    """Edge's launcher: hands the window to a child process and exits with code 0."""

    pid = 1

    def poll(self):
        return 0


def test_launcher_that_exits_cleanly_is_not_a_failed_start(monkeypatch, tmp_path):
    ports = iter([None, None, None, 61234])
    monkeypatch.setattr(apollo, "_active_port", lambda _profile: next(ports))
    monkeypatch.setattr(apollo.subprocess, "Popen", lambda *a, **k: _Launcher())

    async def nothing(*_a):
        return None

    monkeypatch.setattr(apollo, "_end_stray_browsers", nothing)
    monkeypatch.setattr(apollo.asyncio, "sleep", nothing)
    browser = apollo.ApolloBrowser.__new__(apollo.ApolloBrowser)
    browser.settings = type("S", (), {"profile_dir": tmp_path})()

    import asyncio

    assert asyncio.run(browser._launch("msedge.exe")) == 61234


class _Box:
    def __init__(self, box):
        self.box = box

    async def bounding_box(self):
        return self.box


class _Frame:
    def __init__(self, url, box=None):
        self.url = url
        self._box = box

    async def frame_element(self):
        return _Box(self._box)


class _Page:
    """Just enough of a Playwright page for the challenge and wait checks."""

    def __init__(self, frames=(), body="", results_load=True):
        self.url = "https://app.apollo.io/#/people"
        self.frames = list(frames)
        self.body = body
        self.results_load = results_load

    async def evaluate(self, _script):
        return self.body

    async def wait_for_function(self, _script, timeout=0):
        if not self.results_load:
            raise TimeoutError("Timeout 35000ms exceeded")

    def is_closed(self):
        return False


def _browser_on(page, tmp_path):
    browser = apollo.ApolloBrowser.__new__(apollo.ApolloBrowser)
    browser.settings = type("S", (), {"profile_dir": tmp_path, "logs_dir": tmp_path})()
    browser.page = page

    async def no_screenshot(_name):
        return ""

    browser._screenshot = no_screenshot
    return browser


def test_cloudflare_box_inside_an_iframe_is_a_challenge(tmp_path):
    # The "Verify you are human" text lives in Cloudflare's iframe, not in Apollo's page text.
    import asyncio

    page = _Page(
        frames=[
            _Frame("https://app.apollo.io/"),
            _Frame(
                "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/turnstile/if/ov2/av0/rcv/x",
                {"x": 0, "y": 0, "width": 300, "height": 65},
            ),
        ]
    )
    with pytest.raises(apollo.ChallengeDetected):
        asyncio.run(_browser_on(page, tmp_path)._check_challenge())


def test_hidden_cloudflare_frame_is_not_a_challenge(tmp_path):
    import asyncio

    page = _Page(
        frames=[
            _Frame("https://challenges.cloudflare.com/turnstile/if/x", None),
            _Frame(
                "https://challenges.cloudflare.com/turnstile/if/y",
                {"x": 0, "y": 0, "width": 0, "height": 0},
            ),
        ]
    )
    asyncio.run(_browser_on(page, tmp_path)._check_challenge())


def test_results_that_never_load_are_an_error_not_an_empty_company(tmp_path):
    # Treating a timeout as "no people" marked companies done for good without checking them.
    import asyncio

    page = _Page(results_load=False)
    with pytest.raises(apollo.ApolloError, match="did not load"):
        asyncio.run(_browser_on(page, tmp_path)._wait_for_results())


def test_results_timeout_behind_a_challenge_asks_the_user(tmp_path):
    import asyncio

    page = _Page(
        results_load=False,
        frames=[
            _Frame(
                "https://challenges.cloudflare.com/turnstile/if/x",
                {"x": 1, "y": 1, "width": 300, "height": 65},
            )
        ],
    )
    with pytest.raises(apollo.ChallengeDetected):
        asyncio.run(_browser_on(page, tmp_path)._wait_for_results())


WIDGET_ERROR = "Failed to fetch results: Security challenge did not complete: widget error"


def test_failed_security_widget_stops_instead_of_waiting(tmp_path):
    # Apollo's own check failed and showed no box, so there is nothing for the user to tick.
    import asyncio

    page = _Page(body=WIDGET_ERROR)
    with pytest.raises(apollo.ChallengeDetected) as caught:
        asyncio.run(_browser_on(page, tmp_path)._check_challenge())
    assert caught.value.solvable is False
    assert str(caught.value) == apollo.CHALLENGE_FAILED_MESSAGE


def test_failed_widget_during_the_wait_is_not_taken_for_a_tick(tmp_path):
    import asyncio

    page = _Page(body=WIDGET_ERROR)
    with pytest.raises(apollo.ChallengeDetected) as caught:
        asyncio.run(_browser_on(page, tmp_path).challenge_visible())
    assert caught.value.solvable is False
