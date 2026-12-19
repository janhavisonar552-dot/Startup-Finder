"""Playwright driver for the Apollo web UI.

Only one credit-spending action exists in this module: ``reveal_email``.
Everything else is navigation and reading what Apollo already shows for free.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import shutil
import subprocess
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from .company_facts import parse_company_facts
from .config import Settings
from .models import CompanyFacts, Person, RevealResult
from .names import looks_masked

log = logging.getLogger(__name__)

CHALLENGE_FRAME_HOST = "challenges.cloudflare.com"
CHALLENGE_MARKERS = (
    "verify you are human",
    "security check",
    "security challenge",
    "security challenge did not complete",
    "failed to fetch results",
    "widget error",
    "turnstile",
    "verification failed",
    "unusual activity",
    "captcha",
    "are you a robot",
    "challenge required",
    "access denied",
    "just a moment",
)

# Apollo's own Cloudflare widget gave up. No box is shown, so there is nothing to tick.
CHALLENGE_FAILED_MARKERS = (
    "security challenge did not complete",
    "widget error",
    "failed to fetch results",
)
CHALLENGE_FAILED_MESSAGE = (
    "Apollo's security check could not complete in the app's browser (\"widget error\"), "
    "so there was nothing to tick. The app does not get around Apollo's checks, so the "
    "email step stopped. Companies not checked yet stay for the next run."
)

EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
IGNORE_EMAIL_DOMAINS = {
    "apollo.io",
    "example.com",
    "sentry.io",
    "wixpress.com",
    "sentry-next.wixpress.com",
}


class ApolloError(RuntimeError):
    pass


class LoginRequired(ApolloError):
    pass


class ChallengeDetected(ApolloError):
    def __init__(self, message: str, screenshot: Path | None = None, solvable: bool = True) -> None:
        super().__init__(message)
        self.screenshot = screenshot
        # False for pages a click cannot clear, such as Apollo's plan page.
        self.solvable = solvable


class RevealCaptureError(ApolloError):
    def __init__(
        self, message: str, screenshot: Path | None = None, html_path: Path | None = None
    ) -> None:
        super().__init__(message)
        self.screenshot = screenshot
        self.html_path = html_path


EDGE_PATHS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
)


def _browser_binary() -> str:
    """The installed browser to drive: the chosen one first, the other as fallback."""
    edge = [shutil.which("msedge") or "", *EDGE_PATHS]
    chrome = [shutil.which("chrome") or "", shutil.which("google-chrome") or "", *CHROME_PATHS]
    preferred = os.getenv("APOLLO_BROWSER", "msedge").strip().lower()
    ordered = edge + chrome if preferred != "chrome" else chrome + edge
    for candidate in [os.getenv("APOLLO_CHROME_PATH", "").strip(), *ordered]:
        if candidate and Path(candidate).is_file():
            return candidate
    raise ApolloError(
        "Neither Microsoft Edge nor Google Chrome was found. Install one of them, "
        "or choose the other browser in Settings."
    )


PLAN_WALL_MESSAGE = (
    "Apollo is asking you to choose a plan because your trial ended. "
    "In the Apollo window pick the free plan (View plans), then press Continue."
)


def _plan_wall(url: str, body: str) -> bool:
    """Apollo's 'trial has ended, pick a plan' page or modal, which blocks every search."""
    text = body.casefold()
    return "/settings/plans/upgrade" in url.casefold() or (
        "trial has ended" in text and "pick a plan" in text
    )


def _stray_browser_script(profile_dir: Path) -> str:
    """PowerShell that ends Edge/Chrome processes holding this app-owned profile and waits until they are gone."""
    needle = str(profile_dir).lower()  # child processes quote it, so match the bare path
    quoted = "'" + needle.replace("'", "''") + "'"
    return (
        "$p = Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' OR Name='chrome.exe'\" | "
        f"Where-Object {{ $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains({quoted}) }}; "
        "$p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
        "$p | ForEach-Object { Wait-Process -Id $_.ProcessId -Timeout 10 -ErrorAction SilentlyContinue }"
    )


def _profile_processes(profile_dir: Path) -> str:
    """One line per Edge/Chrome process on the profile, for the log when a launch fails."""
    if os.name != "nt":
        return ""
    needle = "'" + str(profile_dir).lower().replace("'", "''") + "'"
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' OR Name='chrome.exe'\" | "
        f"Where-Object {{ $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains({needle}) }} | "
        'ForEach-Object { "$($_.ProcessId) parent=$($_.ParentProcessId) $($_.CommandLine.Substring(0, [Math]::Min(160, $_.CommandLine.Length)))" }'
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return out.stdout.strip() or "none"
    except Exception as exc:  # noqa: BLE001 - diagnostics only
        return f"could not list: {exc}"


async def _end_stray_browsers(profile_dir: Path) -> None:
    """A browser left on the profile without a debug port can't be driven and makes every
    new launch hand off to it and exit, so end it. Only this app uses the profile."""
    if os.name != "nt":
        return

    def run() -> None:
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _stray_browser_script(profile_dir),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    try:
        await asyncio.to_thread(run)
    except Exception:  # the launch below reports a real failure
        log.warning("could not end stray browsers on %s", profile_dir, exc_info=True)


def _active_port(profile_dir: Path) -> int | None:
    """Debug port of a browser already running on this profile, if it still answers.

    Edge/Chrome hand a second launch on the same profile to the running one and exit,
    so a window left open by an earlier start has to be reused, not fought."""
    try:
        port = int((profile_dir / "DevToolsActivePort").read_text(encoding="utf-8").split()[0])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1) as response:
            return port if response.status == 200 else None
    except Exception:  # noqa: BLE001 - no file, stale port, or nothing listening
        return None


@dataclass
class PeoplePage:
    people: list[Person] = field(default_factory=list)
    total_text: str = ""
    org_id: str = ""
    body_text: str = ""


class ApolloBrowser:
    def __init__(self, settings: Settings, hide_window_preference: bool = True) -> None:
        self.settings = settings
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self._pw = None
        self._browser: Browser | None = None
        self._chrome_process: subprocess.Popen | None = None
        self._debug_port: int | None = None
        self.hide_window_preference = hide_window_preference
        self.window_hidden = False
        self._cdp = None
        self._window_id: int | None = None
        self._normal_bounds: dict[str, int | str] | None = None

    @property
    def is_open(self) -> bool:
        return bool(self.context and self.page and not self.page.is_closed())

    async def _ensure_window_handle(self) -> bool:
        if not self.page or not self.context:
            return False
        if self._cdp is not None and self._window_id is not None:
            return True
        try:
            self._cdp = await self.context.new_cdp_session(self.page)
            target = await self._cdp.send("Target.getTargetInfo")
            target_id = (target.get("targetInfo") or {}).get("targetId")
            params = {"targetId": target_id} if target_id else {}
            info = await self._cdp.send("Browser.getWindowForTarget", params)
            self._window_id = int(info["windowId"])
            self._normal_bounds = dict(info.get("bounds") or {})
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not get Chrome window handle: %s", exc)
            self._cdp = None
            self._window_id = None
            return False

    async def hide_window(self) -> None:
        """Move the Chrome window off-screen without minimizing it.

        Off-screen keeps the page rendering normally (minimized Chrome can stop
        producing screenshots), while keeping it out of the user's way.
        """
        if self.settings.headless or self.window_hidden:
            return
        if not await self._ensure_window_handle():
            return
        assert self._cdp is not None and self._window_id is not None
        try:
            current = await self._cdp.send("Browser.getWindowBounds", {"windowId": self._window_id})
            bounds = current.get("bounds") or {}
            if bounds.get("windowState") != "minimized":
                self._normal_bounds = dict(bounds)
            await self._cdp.send(
                "Browser.setWindowBounds",
                {
                    "windowId": self._window_id,
                    "bounds": {
                        "left": -32000,
                        "top": -32000,
                        "width": 1440,
                        "height": 1000,
                        "windowState": "normal",
                    },
                },
            )
            self.window_hidden = True
            log.info("Chrome window moved off-screen")
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not hide Chrome window: %s", exc)

    async def show_window(self) -> None:
        if self.settings.headless or not self.window_hidden:
            return
        if not await self._ensure_window_handle():
            return
        assert self._cdp is not None and self._window_id is not None
        try:
            bounds = self._normal_bounds or {
                "left": 80,
                "top": 60,
                "width": 1440,
                "height": 1000,
            }
            restore: dict[str, object] = {
                "windowState": "normal",
                "left": int(bounds.get("left", 80)),
                "top": int(bounds.get("top", 60)),
                "width": int(bounds.get("width", 1440)),
                "height": int(bounds.get("height", 1000)),
            }
            await self._cdp.send(
                "Browser.setWindowBounds",
                {"windowId": self._window_id, "bounds": restore},
            )
            self.window_hidden = False
            if self.page:
                await self.page.bring_to_front()
            log.info("Chrome window restored on-screen")
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not show Chrome window: %s", exc)

    async def apply_window_preference(self) -> None:
        if self.settings.headless:
            return
        if self.hide_window_preference:
            await self.hide_window()
        else:
            await self.show_window()

    async def start(self) -> None:
        if self.is_open:
            await self.apply_window_preference()
            return
        if self._browser or self._pw or self._chrome_process:
            await self.close()

        self.settings.profile_dir.mkdir(parents=True, exist_ok=True)
        running = _active_port(self.settings.profile_dir)
        if running is not None:
            log.info(
                "Reusing the browser already open on the Apollo profile (debug port %s)", running
            )
            await self._connect(running)
            return
        chrome = _browser_binary()
        for attempt in (1, 2):
            port = await self._launch(chrome)
            if port is not None:
                break
            exit_code = self._chrome_process.poll() if self._chrome_process else None
            log.warning(
                "Browser exited right after starting (attempt %s, exit code %s). Processes on the profile: %s",
                attempt,
                exit_code,
                await asyncio.to_thread(_profile_processes, self.settings.profile_dir),
            )
            self._chrome_process = None
        else:
            await self.close()
            raise ApolloError(
                "The browser closed right after starting. Another Edge or Chrome window is using "
                "Startup Finder's Apollo profile: close it and try again."
            )
        await self._connect(port)

    async def _launch(self, chrome: str) -> int | None:
        """Start the browser on a freed profile; its debug port, or None if it exited first."""
        await _end_stray_browsers(self.settings.profile_dir)
        (self.settings.profile_dir / "DevToolsActivePort").unlink(missing_ok=True)
        args = [
            chrome,
            f"--user-data-dir={self.settings.profile_dir}",
            # Port 0: the browser picks one and writes it to DevToolsActivePort, so a window
            # left over from an earlier start can always be found and reused.
            "--remote-debugging-port=0",
            "--remote-allow-origins=*",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-session-crashed-bubble",
            "--start-maximized",
            "https://app.apollo.io/",
        ]
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        self._chrome_process = await asyncio.to_thread(
            subprocess.Popen,
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        for _ in range(80):
            port = _active_port(self.settings.profile_dir)
            if port is not None:
                return port
            # Edge's launcher may hand the window to a child process and exit with 0, so a
            # clean exit is not a failure: keep waiting for the port. Only an error code is.
            if self._chrome_process.poll() not in (None, 0):
                return None
            await asyncio.sleep(0.25)
        if self._chrome_process.poll() == 0:
            return None  # handed to a browser on this profile that never opened a debug port
        await self.close()
        raise ApolloError("The browser started but its local debugging port did not become ready.")

    async def _connect(self, port: int) -> None:
        self._debug_port = port
        endpoint = f"http://127.0.0.1:{port}"
        self._pw = await async_playwright().start()
        try:
            self._browser = await self._pw.chromium.connect_over_cdp(endpoint)
        except Exception:
            await self.close()
            raise
        if not self._browser.contexts:
            await self.close()
            raise ApolloError("Chrome connected without a browser context.")
        self.context = self._browser.contexts[0]
        pages = [page for page in self.context.pages if not page.is_closed()]
        self.page = pages[-1] if pages else await self.context.new_page()
        self.context.set_default_timeout(30_000)
        self.page.on("dialog", lambda dialog: asyncio.create_task(dialog.dismiss()))
        if self.hide_window_preference:
            await self.hide_window()
        log.info(
            "Chrome started normally with profile %s (debug port %s)",
            self.settings.profile_dir,
            port,
        )

    async def close(self) -> None:
        browser = self._browser
        process = self._chrome_process
        if browser and process is None:
            try:  # a reused browser has no process of ours to end; ask it to quit
                session = await browser.new_browser_cdp_session()
                await session.send("Browser.close")
            except Exception as exc:  # noqa: BLE001 - it may already be gone
                log.debug("close: best-effort step failed: %r", exc)
        if browser:
            try:
                await browser.close()
            except Exception as exc:  # noqa: BLE001
                log.debug("close: best-effort step failed: %r", exc)
        self._browser = None
        self.context = None
        self.page = None
        self._cdp = None
        self._window_id = None
        self._normal_bounds = None
        self.window_hidden = False
        if process and process.poll() is None:
            try:
                process.terminate()
                await asyncio.to_thread(process.wait, 5)
            except Exception:  # noqa: BLE001
                try:
                    process.kill()
                except Exception as exc:  # noqa: BLE001
                    log.debug("close: best-effort step failed: %r", exc)
        self._chrome_process = None
        self._debug_port = None
        try:
            if self._pw:
                await self._pw.stop()
        except Exception as exc:  # noqa: BLE001
            log.debug("close: best-effort step failed: %r", exc)
        self._pw = None
        if browser is not None or process is not None:
            # Edge can outlive its window and the process we started; make sure the profile is free.
            await _end_stray_browsers(self.settings.profile_dir)
        log.info("Apollo Chrome closed")

    async def _pause(self, low: float | None = None, high: float | None = None) -> None:
        await asyncio.sleep(
            random.uniform(
                low or self.settings.page_delay_min, high or self.settings.page_delay_max
            )
        )

    async def _body(self) -> str:
        assert self.page is not None
        return await self.page.evaluate("document.body ? document.body.innerText : ''")

    async def _challenge_frame_visible(self) -> bool:
        """Cloudflare draws its "Verify you are human" box in its own iframe, so the page text never shows it."""
        assert self.page is not None
        for frame in self.page.frames:
            if CHALLENGE_FRAME_HOST not in (frame.url or ""):
                continue
            try:
                element = await frame.frame_element()
                box = await element.bounding_box()
            except Exception as exc:  # noqa: BLE001 - a frame can detach while we look
                log.debug("_challenge_frame_visible: best-effort step failed: %r", exc)
                continue
            if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
                return True
        return False

    async def challenge_visible(self) -> bool:
        """True while Apollo shows a "Verify you are human" check the user can tick.

        Raises ChallengeDetected (not solvable) when Apollo's check failed instead.
        """
        body = (await self._body()).lower()
        if any(marker in body for marker in CHALLENGE_FAILED_MARKERS):
            path = await self._screenshot("challenge_failed")
            raise ChallengeDetected(CHALLENGE_FAILED_MESSAGE, screenshot=path, solvable=False)
        return any(marker in body for marker in CHALLENGE_MARKERS) or (
            await self._challenge_frame_visible()
        )

    async def _check_challenge(self) -> None:
        assert self.page is not None
        body = (await self._body()).lower()
        if _plan_wall(self.page.url, body):
            path = await self._screenshot("plan")
            raise ChallengeDetected(PLAN_WALL_MESSAGE, screenshot=path, solvable=False)
        if await self.challenge_visible():
            path = await self._screenshot("challenge")
            raise ChallengeDetected(
                "Apollo showed a verification/challenge screen. The browser was left open.",
                screenshot=path,
            )

    async def _check_login(self) -> None:
        assert self.page is not None
        url = self.page.url.lower()
        if "/login" in url or "/signup" in url:
            raise LoginRequired(
                "Apollo is not logged in. Log in in the Chrome window, then try again."
            )
        try:
            password = self.page.locator('input[type="password"]')
            if await password.count() and await password.first.is_visible():
                raise LoginRequired("Apollo is showing a login form.")
        except LoginRequired:
            raise
        except Exception as exc:  # noqa: BLE001
            log.debug("_check_login: best-effort step failed: %r", exc)

    async def _screenshot(self, name: str) -> Path | None:
        if not self.page:
            return None
        self.settings.logs_dir.mkdir(parents=True, exist_ok=True)
        path = self.settings.logs_dir / f"{name}_{time.strftime('%Y%m%d-%H%M%S')}.png"
        try:
            await self.page.screenshot(path=str(path), full_page=False)
            return path
        except Exception as exc:  # noqa: BLE001
            log.debug("_screenshot: could not save a screenshot: %r", exc)
            return None

    async def _dump_error(self, name: str) -> tuple[Path | None, Path | None]:
        screenshot = await self._screenshot(name)
        html_path = None
        if self.page:
            html_path = self.settings.logs_dir / f"{name}_{time.strftime('%Y%m%d-%H%M%S')}.html"
            try:
                html_path.write_text(await self.page.content(), encoding="utf-8")
            except Exception as exc:  # noqa: BLE001
                log.debug("_dump_error: could not save the page HTML: %r", exc)
                html_path = None
        return screenshot, html_path

    async def goto(self, url: str) -> None:
        assert self.page is not None
        for attempt in range(2):
            try:
                await self.page.goto(url, wait_until="domcontentloaded", timeout=90_000)
                break
            except Exception as exc:
                if attempt == 1:
                    raise ApolloError(f"Could not open Apollo page: {exc}") from exc
                await asyncio.sleep(3)
        await self.page.wait_for_timeout(1500)
        await self._check_login()
        await self._check_challenge()

    async def ensure_logged_in(self) -> None:
        await self.goto("https://app.apollo.io/")
        await asyncio.sleep(3)
        # The old check required a visible "/people" nav link. Apollo's SPA can
        # take longer than that and still be fully logged in, which caused false
        # "login required" stops.  A real login page is detected by _check_login;
        # here we only need the application shell to finish rendering.
        for _ in range(10):
            try:
                body = (await self._body()).casefold()
                if any(marker in body for marker in ("people", "companies", "home", "search")):
                    await self._check_login()
                    return
            except Exception as exc:  # noqa: BLE001
                log.debug("ensure_logged_in: best-effort step failed: %r", exc)
            await asyncio.sleep(1.5)
        await self._check_login()
        raise LoginRequired(
            "Apollo login was not detected. A Chrome window is open; log in there and try again."
        )

    async def _wait_for_results(self) -> None:
        assert self.page is not None
        try:
            await self.page.wait_for_function(
                """() => {
                    const rows = document.querySelectorAll('[role="row"][id^="table-row-"]');
                    if (rows.length) return true;
                    const body = (document.body ? document.body.innerText : '').toLowerCase();
                    return body.includes('no results') || body.includes('0 people') ||
                           body.includes('no people') || body.includes('results updated') ||
                           body.includes('try adjusting') || body.includes('no contacts') ||
                           body.includes('failed to fetch results') || body.includes('widget error');
                }""",
                timeout=35_000,
            )
        except Exception:  # noqa: BLE001 - a timeout, or the page navigated away
            # Never read a page that did not load as "no people": that would mark the company done for good.
            await self._check_challenge()
            raise ApolloError(
                "Apollo's search results did not load in time. This company will be tried again next run."
            )

    async def _extract_people(self) -> tuple[list[Person], str, str]:
        assert self.page is not None
        data = await self.page.evaluate(
            """() => {
                const text = (el) => (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ');
                const cleanName = (raw) => raw.replace(/------/g, '').replace(/\\s+/g, ' ').trim();
                const rows = [...document.querySelectorAll('[role="row"][id^="table-row-"]')];
                const out = rows.map((row) => {
                    const cell = (id) => row.querySelector(`[role="cell"][data-id="${id}"]`);
                    const nameCell = cell('contact.name');
                    const emailCell = cell('contact.emails');
                    const accountCell = cell('contact.account');
                    const link = nameCell ? nameCell.querySelector('a[href*="/people/"]') : null;
                    const button = emailCell ? emailCell.querySelector('button[data-tour-id^="email-cell-"]') : null;
                    const rawName = nameCell ? text(nameCell) : '';
                    const orgLink = accountCell ? accountCell.querySelector('a[href*="/organizations/"]') : null;
                    return {
                        name_raw: rawName,
                        name: cleanName(rawName),
                        masked: rawName.includes('------') || !!(nameCell && nameCell.querySelector('button')),
                        href: link ? link.getAttribute('href') : '',
                        title: cell('contact.job_title') ? text(cell('contact.job_title')).replace(/Copy$/, '').trim() : '',
                        company: accountCell ? text(accountCell) : '',
                        email_status: button ? button.getAttribute('data-tour-id') : '',
                        email_button_text: button ? text(button) : '',
                        location: cell('contact.location') ? text(cell('contact.location')) : '',
                        employees: cell('account.number_of_employees') ? text(cell('account.number_of_employees')) : '',
                        industries: cell('account.industries') ? text(cell('account.industries')) : '',
                        org_href: orgLink ? orgLink.getAttribute('href') : '',
                    };
                });
                const body = document.body ? document.body.innerText : '';
                const totalMatch = body.match(/[\\d,]+\\s*-\\s*[\\d,]+\\s+of\\s+[\\d,]+/);
                return { rows: out, total: totalMatch ? totalMatch[0] : '', body };
            }"""
        )
        people: list[Person] = []
        org_id = ""
        for item in data.get("rows", []):
            href = item.get("href") or ""
            key_match = re.search(r"/people/([A-Za-z0-9]+)", href)
            person_key = (
                key_match.group(1)
                if key_match
                else f"{item.get('name', '')}|{item.get('title', '')}"
            )
            raw = item.get("name_raw", "")
            masked = bool(item.get("masked")) or looks_masked(raw)
            name = item.get("name", "")
            if not name:
                continue
            status = item.get("email_status") or ""
            person = Person(
                person_key=person_key,
                name_raw=raw,
                full_name=name,
                masked=masked,
                title=item.get("title", ""),
                href=href,
                location=item.get("location", ""),
                reason=status,
            )
            people.append(person)
            if not org_id:
                org_match = re.search(r"/organizations/([A-Za-z0-9]+)", item.get("org_href") or "")
                if org_match:
                    org_id = org_match.group(1)
        return people, data.get("total", ""), org_id

    async def search_people(self, domain: str, page_num: int = 1) -> PeoplePage:
        url = (
            "https://app.apollo.io/#/people?q_organization_domains_list[]="
            f"{quote(domain)}&page={page_num}"
        )
        await self.goto(url)
        if page_num > 1:
            # Apollo's SPA can keep the previous result set when only the hash
            # page parameter changes. Reloading makes page 2 deterministic.
            assert self.page is not None
            await self.page.reload(wait_until="domcontentloaded", timeout=90_000)
            await self.page.wait_for_timeout(1500)
            await self._check_login()
            await self._check_challenge()
        await self._wait_for_results()
        await self._pause()
        await self._check_challenge()
        people, total, org_id = await self._extract_people()
        body = await self._body()
        return PeoplePage(people=people, total_text=total, org_id=org_id, body_text=body)

    async def search_titles(self, domain: str, titles: list[str]) -> PeoplePage:
        params = "&".join(f"person_titles[]={quote(title)}" for title in titles)
        url = (
            "https://app.apollo.io/#/people?q_organization_domains_list[]="
            f"{quote(domain)}&include_similar_titles=true&{params}"
        )
        await self.goto(url)
        await self._wait_for_results()
        await self._pause()
        await self._check_challenge()
        people, total, org_id = await self._extract_people()
        body = await self._body()
        return PeoplePage(people=people, total_text=total, org_id=org_id, body_text=body)

    async def org_facts(self, org_id: str) -> CompanyFacts:
        if not org_id:
            return CompanyFacts()
        await self.goto(f"https://app.apollo.io/#/organizations/{org_id}")
        await asyncio.sleep(3)
        body = await self._body()
        return parse_company_facts(body)

    async def person_facts(self) -> CompanyFacts:
        body = await self._body()
        return parse_company_facts(body)

    def _read_credits(self, body: str) -> int | None:
        match = re.search(r"(\d{1,6})\s+credits?", body, re.IGNORECASE)
        return int(match.group(1)) if match else None

    async def _extract_emails(self) -> list[str]:
        assert self.page is not None
        raw = await self.page.evaluate(
            """() => {
                const found = new Set();
                const re = /[A-Z0-9._%+-]+@[A-Z0-9.-]+\\.[A-Z]{2,}/ig;
                document.querySelectorAll('a[href^="mailto:"]').forEach((a) => {
                    found.add(a.getAttribute('href').slice(7).split('?')[0]);
                });
                const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                let node;
                while ((node = walker.nextNode())) {
                    const text = (node.nodeValue || '').trim();
                    if (text.includes('@')) {
                        (text.match(re) || []).forEach((value) => found.add(value));
                    }
                }
                document.querySelectorAll('input, textarea').forEach((el) => {
                    const value = el.value || '';
                    if (value.includes('@')) (value.match(re) || []).forEach((v) => found.add(v));
                });
                return [...found];
            }"""
        )
        emails: list[str] = []
        for value in raw:
            email = value.strip().strip(".,;:()[]<>").lower()
            if not email or "*" in email:
                continue
            if "@" not in email:
                continue
            domain = email.rsplit("@", 1)[1]
            if domain in IGNORE_EMAIL_DOMAINS or domain.endswith(".apollo.io"):
                continue
            emails.append(email)
        # preserve order, dedupe
        return list(dict.fromkeys(emails))

    async def _contact_section_emails(self) -> list[str]:
        """Emails from the profile's Contact information section, if present."""
        assert self.page is not None
        try:
            section = (
                self.page.locator('[data-testid="accordion-item"]')
                .filter(has_text="Contact information")
                .first
            )
            if not await section.count():
                return []
            text = await section.inner_text()
        except Exception as exc:  # noqa: BLE001
            log.debug("_contact_section_emails: could not read the contact section: %r", exc)
            return []
        emails: list[str] = []
        for value in EMAIL_RE.findall(text):
            email = value.strip().strip(".,;:()[]<>").lower()
            if "*" in email or "@" not in email:
                continue
            if email.rsplit("@", 1)[1] in IGNORE_EMAIL_DOMAINS:
                continue
            emails.append(email)
        return list(dict.fromkeys(emails))

    async def _find_revealed_email(self, expected_domain: str) -> str | None:
        contact = await self._contact_section_emails()
        if contact:
            picked = self._pick_email(contact, expected_domain)
            if picked:
                return picked
        return self._pick_email(await self._extract_emails(), expected_domain)

    def _pick_email(self, emails: list[str], expected_domain: str) -> str | None:
        if not emails:
            return None
        expected = (expected_domain or "").lower().strip(".")
        for email in emails:
            domain = email.rsplit("@", 1)[1]
            if expected and (domain == expected or domain.endswith("." + expected)):
                return email
        for email in emails:
            domain = email.rsplit("@", 1)[1]
            if domain not in {
                "gmail.com",
                "yahoo.com",
                "hotmail.com",
                "outlook.com",
                "icloud.com",
                "protonmail.com",
                "proton.me",
            }:
                return email
        return emails[0]

    async def _profile_identity(self) -> tuple[str, str]:
        assert self.page is not None
        name = ""
        title = ""
        try:
            heading = self.page.locator(
                '[data-testid="entity-page-header"] [role="heading"][aria-level="1"]'
            ).first
            if await heading.count():
                name = (await heading.inner_text()).strip()
        except Exception as exc:  # noqa: BLE001
            log.debug("_profile_identity: best-effort step failed: %r", exc)
        if not name:
            try:
                crumb = self.page.locator(
                    'nav[aria-label="Breadcrumbs"] [aria-current="page"]'
                ).first
                if await crumb.count():
                    name = (await crumb.inner_text()).strip()
            except Exception as exc:  # noqa: BLE001
                log.debug("_profile_identity: best-effort step failed: %r", exc)
        try:
            title_locator = self.page.locator('[data-testid="contact-header-title"]').first
            if await title_locator.count():
                title = (await title_locator.inner_text()).strip()
        except Exception as exc:  # noqa: BLE001
            log.debug("_profile_identity: best-effort step failed: %r", exc)
        if not name or not title:
            try:
                body = await self._body()
                if name:
                    match = re.search(
                        re.escape(name) + r"\s*\n\s*([^\n]+?)\s+at\s+[^\n]+",
                        body,
                    )
                    if match and not title:
                        title = match.group(1).strip()
                if not name:
                    match = re.search(
                        r"(?:^|\n)People\s*\n([^\n]+)\n(?:[A-Z]{1,3}\n)?\1\s*\n([^\n]+?)\s+at\s+",
                        body,
                    )
                    if match:
                        name = match.group(1).strip()
                        if not title:
                            title = match.group(2).strip()
            except Exception as exc:  # noqa: BLE001
                log.debug("_profile_identity: best-effort step failed: %r", exc)
        name = re.sub(r"\s*-{4,}\s*$", "", name).strip()
        return name, title

    async def reveal_email(
        self,
        person_href: str,
        expected_domain: str,
        before_click_cb=None,
    ) -> RevealResult:
        assert self.page is not None
        if person_href.startswith("#"):
            person_href = "https://app.apollo.io/" + person_href
        elif person_href.startswith("/"):
            person_href = "https://app.apollo.io" + person_href
        await self.goto(person_href)
        await asyncio.sleep(4)
        await self._check_challenge()
        await self._check_login()

        # Wait for the profile header to render before deciding the button is missing.
        try:
            await self.page.wait_for_selector(
                'button[data-tour-id^="email-cell-"]',
                state="attached",
                timeout=15_000,
            )
        except Exception as exc:  # noqa: BLE001
            log.debug("reveal_email: best-effort step failed: %r", exc)

        body = await self._body()
        credits_before = self._read_credits(body)

        buttons = self.page.get_by_role(
            "button", name=re.compile(r"^\s*Access email\s*$", re.IGNORECASE)
        )
        count = await buttons.count()
        if not count:
            screenshot, html_path = await self._dump_error("reveal_no_button")
            raise RevealCaptureError(
                "Could not find the 'Access email' button on the person profile.",
                screenshot=screenshot,
                html_path=html_path,
            )
        button = buttons.first

        if before_click_cb is not None:
            await before_click_cb(credits_before)

        await button.click()
        await asyncio.sleep(2)
        await self._check_challenge()

        email = await self._find_revealed_email(expected_domain)
        body_mid = await self._body()
        credits_mid = self._read_credits(body_mid)
        credit_already_spent = (
            credits_before is not None and credits_mid is not None and credits_mid < credits_before
        )
        offline = "internet connection appears to be offline" in body_mid.lower()

        if not email and not credit_already_spent and not offline:
            # Some plans show a confirmation modal first. Only click a button in a
            # visible dialog that is clearly about revealing an email. Unrelated
            # dialogs (for example Apollo's Auto-Score upsell) must be ignored.
            try:
                dialogs = self.page.locator('[role="dialog"]:visible')
                unavailable_markers = (
                    "not enough credit",
                    "email is unavailable",
                    "email unavailable",
                    "no email available",
                    "upgrade to access email",
                    "upgrade to reveal email",
                    "upgrade to unlock email",
                )
                confirm_labels = (
                    "Access email",
                    "Confirm",
                    "Continue",
                    "Reveal email",
                    "Unlock email",
                    "Use 1 credit",
                    "Yes, access email",
                )
                for index in range(await dialogs.count()):
                    dialog = dialogs.nth(index)
                    dialog_text = (await dialog.inner_text()).lower()
                    if any(marker in dialog_text for marker in unavailable_markers):
                        screenshot, html_path = await self._dump_error("reveal_unavailable")
                        raise RevealCaptureError(
                            "Apollo reported that this email is unavailable or that there are not enough credits.",
                            screenshot=screenshot,
                            html_path=html_path,
                        )
                    if not any(
                        phrase in dialog_text
                        for phrase in (
                            "access email",
                            "reveal email",
                            "unlock email",
                            "use 1 credit",
                            "confirm email",
                        )
                    ):
                        continue
                    clicked = False
                    for label in confirm_labels:
                        confirm = dialog.get_by_role(
                            "button", name=re.compile(rf"^\s*{re.escape(label)}\s*$", re.IGNORECASE)
                        )
                        if await confirm.count():
                            await confirm.first.click()
                            await asyncio.sleep(2)
                            await self._check_challenge()
                            clicked = True
                            break
                    if clicked:
                        break
            except RevealCaptureError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.debug("reveal_email: best-effort step failed: %r", exc)

        deadline = time.monotonic() + self.settings.reveal_timeout_seconds
        while not email and not offline and time.monotonic() < deadline:
            await asyncio.sleep(1.2)
            body_loop = await self._body()
            offline = "internet connection appears to be offline" in body_loop.lower()
            email = await self._find_revealed_email(expected_domain)

        # A transient Apollo UI/network failure can hide the email even though the
        # reveal succeeded. Reloading the profile is free and does not click Access
        # email again; Apollo usually shows the already-revealed address.
        if not email:
            log.info("Email not visible after reveal; reloading profile once to recover it")
            try:
                if "/people/" in (self.page.url or ""):
                    await self.page.reload(wait_until="domcontentloaded", timeout=60_000)
                else:
                    await self.goto(person_href)
                await asyncio.sleep(4)
                await self._check_challenge()
                await self._check_login()
                for _ in range(12):
                    email = await self._find_revealed_email(expected_domain)
                    if email:
                        break
                    await asyncio.sleep(1)
                if not email:
                    # One direct navigation as a fallback to the exact profile route.
                    await self.goto(person_href)
                    await asyncio.sleep(4)
                    for _ in range(8):
                        email = await self._find_revealed_email(expected_domain)
                        if email:
                            break
                        await asyncio.sleep(1)
            except ChallengeDetected, LoginRequired:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("Profile reload recovery failed: %s", exc)

        await asyncio.sleep(1)
        body_after = await self._body()
        credits_after = self._read_credits(body_after)
        # Apollo's header credit counter can lag behind a successful reveal.
        # Poll briefly, then use the known one-credit cost if the UI still shows
        # the old balance. This keeps the ledger and notes accurate.
        if (
            email
            and credits_before is not None
            and (credits_after is None or credits_after >= credits_before)
        ):
            for _ in range(6):
                await asyncio.sleep(1)
                credits_after = self._read_credits(await self._body())
                if credits_after is not None and credits_after < credits_before:
                    break
            if credits_after is None or credits_after >= credits_before:
                credits_after = max(0, credits_before - 1)
        name, title = await self._profile_identity()

        if not email:
            screenshot, html_path = await self._dump_error("reveal_failed")
            raise RevealCaptureError(
                "Clicked 'Access email' but could not read a revealed address. "
                "A credit may have been spent; the company was marked for manual review.",
                screenshot=screenshot,
                html_path=html_path,
            )

        screenshot = await self._screenshot("revealed")
        return RevealResult(
            email=email,
            full_name=name,
            title=title,
            credits_before=credits_before,
            credits_after=credits_after,
            screenshot_path=screenshot,
        )
