"""One run: discover startups, check their websites, find emails, write Excel.

The two engines keep their own guarantees: the Wellfound scan checkpoints every
profile, and the Apollo ledger records a company before any credit is spent.
This module only decides what runs next and what the user needs to know.
"""

from __future__ import annotations

import asyncio
import csv
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from apollo_tool.excel_input import normalize_domain
from startup_agent.jobs import (
    JOB_COMPLETED,
    JOB_FAILED,
    JOB_INTERRUPTED,
    JOB_PAUSED,
    JOB_STOPPED,
    MODE_NEW,
    MODE_NEW_RETRY,
    ScanSettings,
)

from .paths import AppPaths
from .runlog import RunLog
from .settings import AppSettings

log = logging.getLogger(__name__)

EMAIL_COLUMNS = [
    "company_name",
    "website",
    "domain",
    "team_size",
    "niche",
    "wellfound_profile_url",
    "date_scraped",
    "wellfound_company_id",
]
# Ledger states that must never be sent to Apollo again (one credit per company).
DONE_IN_LEDGER = {"processed", "attempting", "unknown"}
SHUTDOWN_WAIT_SECONDS = 10
VERIFY_MESSAGE = 'Apollo wants to check you are human. Show the Apollo window and tick the "Verify you are human" box. The run carries on by itself once you do.'
ACTIVITY_KEEP = 150  # activity lines kept per run for the run details page


class _Halt(Exception):
    """The run ended early; the stage and message are already set."""


def write_email_input(companies: list, ledger, path: Path) -> int:
    """Write the companies Apollo has not handled yet; return how many."""
    rows = []
    for company in companies:
        domain = normalize_domain(company.website)
        if not domain or "." not in domain:
            continue
        wfid = company.source_id or ""
        existing = ledger.find_company(domain, wfid)
        if existing is not None and existing["status"] in DONE_IN_LEDGER:
            continue
        rows.append(
            {
                "company_name": company.name,
                "website": company.website,
                "domain": domain,
                "team_size": company.employee_count,
                "niche": company.niche or company.industry,
                "wellfound_profile_url": company.wellfound_url,
                "date_scraped": (company.discovered_at or "")[:10],
                "wellfound_company_id": wfid,
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=EMAIL_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


class Pipeline:
    def __init__(
        self,
        *,
        scan,
        store,
        discovery,
        emails,
        ledger,
        runlog: RunLog,
        paths: AppPaths,
        get_settings: Callable[[], AppSettings],
        logins=None,
        poll: float = 0.5,
    ) -> None:
        self.scan = scan
        self.store = store
        self.discovery = discovery
        self.emails = emails
        self.ledger = ledger
        self.runlog = runlog
        self.paths = paths
        self.get_settings = get_settings
        self.logins = logins
        self.poll = poll
        self.notify: Callable[[str, dict], Awaitable[None]] | None = None
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._stop_requested = False
        self._scan_job_id = ""
        self._email_input: Path | None = None
        self._state: dict[str, Any] = self._blank_state()
        recovered = scan.recover()
        self._resumable = recovered.job_id if recovered is not None else ""

    # ------------------------------------------------------------- state
    @staticmethod
    def _blank_state() -> dict[str, Any]:
        return {
            "run_id": "",
            "stage": "idle",
            "needs_attention": None,
            "output_path": "",
            "error": "",
        }

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def status(self) -> dict[str, Any]:
        data = dict(self._state)
        data["running"] = self.running
        data["resumable_scan_id"] = self._resumable
        data["scan"] = self.scan.snapshot(self._scan_job_id) if self._scan_job_id else {}
        data["emails"] = self.emails.status() if self._state.get("emails_started") else {}
        data.pop("emails_started", None)
        return data

    async def _notify(self, kind: str) -> None:
        if self.notify is None:
            return
        try:
            await self.notify(kind, self.status())
        except Exception:  # a notification must never break a run
            log.warning("notification %r failed", kind, exc_info=True)

    # ---------------------------------------------------------- commands
    async def _guard(self) -> None:
        if self.running:
            raise ValueError("A run is already active.")
        if self.logins is not None:
            await self.logins.drop_closed()
            if self.logins.busy():
                raise ValueError(
                    "A sign-in window is still open. Finish signing in and close that window, then start the run."
                )

    def _begin(self, **summary: Any) -> str:
        run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
        self._stop_requested = False
        self._wake = asyncio.Event()
        self._scan_job_id = ""
        self._email_input = None
        self._state = {**self._blank_state(), "run_id": run_id, "stage": "discover"}
        self.runlog.add(
            {
                "run_id": run_id,
                "started_at": time.strftime("%Y-%m-%d %H:%M"),
                "status": "running",
                **summary,
            }
        )
        return run_id

    async def start(self, new_startups: int, find_emails: bool) -> dict:
        await self._guard()
        # At most one credit per company, so the startups asked for also cap the credits.
        self._begin(new_startups=new_startups, find_emails=find_emails, credits_cap=new_startups)
        self._task = asyncio.create_task(
            self._run(new_startups, find_emails, new_startups, resume_id="")
        )
        return self.status()

    async def resume_last(self) -> dict:
        await self._guard()
        if not self._resumable:
            raise ValueError("There is no unfinished run to resume.")
        s = self.get_settings()
        resume_id, self._resumable = self._resumable, ""
        self._begin(resumed=resume_id, find_emails=s.find_emails, credits_cap=s.new_per_run)
        self._task = asyncio.create_task(
            self._run(0, s.find_emails, s.new_per_run, resume_id=resume_id)
        )
        return self.status()

    async def start_from_file(self, path: Path, credits: int) -> dict:
        await self._guard()
        self._begin(input_file=path.name, credits_cap=credits)
        self._task = asyncio.create_task(self._run_file(path, credits))
        return self.status()

    async def stop(self) -> None:
        if not self.running:
            return
        self._stop_requested = True
        if self._scan_job_id:
            job = self.scan.get_job(self._scan_job_id)
            if job is not None and job.status not in (
                JOB_COMPLETED,
                JOB_FAILED,
                JOB_STOPPED,
                JOB_INTERRUPTED,
            ):
                await self.scan.request_stop()
        if self.emails.running:
            await self.emails.stop()
        self._wake.set()

    async def continue_run(self) -> None:
        attention = self._state.get("needs_attention")
        if not attention:
            raise ValueError("Nothing is waiting to continue.")
        if self.logins is not None and attention["site"] in getattr(self.logins, "open_sites", ()):
            await self.logins.close(attention["site"])
        if attention["site"] == "wellfound":
            await self.scan.resume_job(self._scan_job_id)
        self._state["needs_attention"] = None
        self._wake.set()

    async def shutdown(self) -> None:
        await self.stop()
        task = self._task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), SHUTDOWN_WAIT_SECONDS)
            except TimeoutError, Exception:  # noqa: BLE001
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await self.scan.close()
        email_task = getattr(self.emails, "_task", None)
        if email_task is not None and not email_task.done():
            # The ledger row is written before any credit is spent, so cancelling is safe.
            email_task.cancel()
            await asyncio.gather(email_task, return_exceptions=True)
        await self.emails.close_browser()
        if self.logins is not None:
            await self.logins.close_all()

    # ------------------------------------------------------------ stages
    def _halt(self, stage: str, message: str = "") -> _Halt:
        self._state["stage"] = stage
        self._state["error"] = message
        return _Halt()

    async def _run(
        self, new_startups: int, find_emails: bool, credits: int, resume_id: str
    ) -> None:
        await self._guarded(self._full(new_startups, find_emails, credits, resume_id))

    async def _run_file(self, path: Path, credits: int) -> None:
        async def body() -> None:
            self._state["stage"] = "emails"
            output = await self._emails(path, credits)
            await self._excel(output)

        await self._guarded(body())

    async def _guarded(self, body) -> None:
        await self._notify("started")
        try:
            await body
            self._state["stage"] = "done"
            await self._notify("finished")
        except _Halt:
            await self._notify("error" if self._state["stage"] == "error" else "stopped")
        except asyncio.CancelledError:
            self._state["stage"] = "stopped"
            raise
        except Exception as exc:  # shown to the user, logged in full
            log.exception("run failed")
            self._state["stage"] = "error"
            self._state["error"] = f"{type(exc).__name__}: {exc}"
            await self._notify("error")
        finally:
            self._finish_log()

    async def _full(
        self, new_startups: int, find_emails: bool, credits: int, resume_id: str
    ) -> None:
        s = self.get_settings()
        if resume_id:
            self._scan_job_id = resume_id
            await self.scan.resume_job(resume_id)
        else:
            scan_settings = ScanSettings(
                max_profiles=new_startups,
                delay_seconds=s.delay_seconds,
                max_retries=s.retries,
                retry_incomplete=s.retry_incomplete,
            )
            job = await self.scan.start(
                MODE_NEW_RETRY if s.retry_incomplete else MODE_NEW, scan_settings
            )
            self._scan_job_id = job.job_id
        await self._wait_scan()
        self._check_stop()

        output = ""
        if find_emails and credits > 0:
            path = self.paths.imports / f"run_{self._state['run_id']}.csv"
            if write_email_input(self.store.verified_companies(), self.ledger, path):
                self._state["stage"] = "emails"
                output = await self._emails(path, credits)
        await self._excel(output)

    async def _wait_scan(self) -> None:
        while True:
            job = self.scan.get_job(self._scan_job_id)
            if job is None:
                raise self._halt("error", "The Wellfound scan failed.")
            status = job.status
            if status == JOB_COMPLETED:
                return
            if status == JOB_PAUSED:
                if not self._state["needs_attention"]:
                    self._state["needs_attention"] = {
                        "site": "wellfound",
                        "message": job.error
                        or job.note
                        or "Wellfound needs you to verify in the browser.",
                    }
                    await self._notify("needs_attention")
            elif status in (JOB_STOPPED, JOB_INTERRUPTED):
                raise self._halt("stopped")
            elif status == JOB_FAILED:
                raise self._halt("error", job.error or "The Wellfound scan failed.")
            elif self.scan.snapshot(self._scan_job_id).get("discovered"):
                self._state["stage"] = "websites"
            await asyncio.sleep(self.poll)

    async def _emails(self, path: Path, credits: int) -> str:
        s = self.get_settings()
        self._state["emails_started"] = True
        hide = not s.show_browser
        while True:
            self._check_stop()
            await self.emails.start(path, credits, False, hide)
            while self.emails.running:
                if self._stop_requested and self.emails.state.phase != "stopping":
                    await self.emails.stop()
                await self._track_verification(self.emails.state.challenge)
                await asyncio.sleep(self.poll)
            state = self.emails.state
            if self._stop_requested:
                raise self._halt("stopped")
            from apollo_tool.apollo import CHALLENGE_FAILED_MESSAGE, PLAN_WALL_MESSAGE

            if state.challenge == CHALLENGE_FAILED_MESSAGE:
                # Nothing for the user to do in the window, so stop instead of asking.
                raise self._halt("error", CHALLENGE_FAILED_MESSAGE)
            if state.challenge or state.login_required:
                if state.login_required:
                    message = "Sign in to Apollo in the browser window, then press Continue."
                elif state.challenge == PLAN_WALL_MESSAGE:
                    message = PLAN_WALL_MESSAGE
                else:
                    message = (
                        "Apollo wants you to verify in the browser window, then press Continue."
                    )
                self._state["needs_attention"] = {"site": "apollo", "message": message}
                hide = False  # the user is working in that window; don't move it away on Continue
                await self._notify("needs_attention")
                self._wake.clear()
                await self._wake.wait()
                if self._stop_requested:
                    raise self._halt("stopped")
                continue
            if state.phase == "error":
                raise self._halt("error", state.last_error or "Finding emails failed.")
            return state.output_path

    async def _track_verification(self, challenge: str) -> None:
        """While the email run waits for "Verify you are human", ask the user; clear it once they tick it."""
        from apollo_tool.apollo import CHALLENGE_FAILED_MESSAGE

        if challenge == CHALLENGE_FAILED_MESSAGE:
            return  # the run is stopping; there is nothing to tick
        attention = self._state["needs_attention"]
        if challenge and not attention:
            self._state["needs_attention"] = {
                "site": "apollo",
                "message": VERIFY_MESSAGE,
                "auto": True,  # nothing to press afterwards
            }
            await self._notify("needs_attention")
        elif not challenge and attention and attention.get("auto"):
            self._state["needs_attention"] = None

    def _check_stop(self) -> None:
        if self._stop_requested:
            raise self._halt("stopped")

    async def _excel(self, output: str) -> None:
        self._state["stage"] = "excel"
        if not output or not Path(output).exists():
            result = await self.discovery.export_sheet("xlsx", platform="wellfound")
            output = str(result.path)
        self._state["output_path"] = output

    def _finish_log(self) -> None:
        scan = self.scan.snapshot(self._scan_job_id) if self._scan_job_id else {}
        emails = self.emails.state if self._state.get("emails_started") else None
        self.runlog.update(
            self._state["run_id"],
            status=self._state["stage"],
            finished_at=time.strftime("%Y-%m-%d %H:%M"),
            output_path=self._state["output_path"],
            error=self._state["error"],
            new_startups=scan.get("new_verified", 0),
            found=scan.get("discovered", 0),
            already_seen=scan.get("duplicates_skipped", 0),
            activity=list(getattr(emails, "logs", []))[-ACTIVITY_KEEP:],
            emails_verified=getattr(emails, "verified", 0),
            emails_guessed=getattr(emails, "guessed", 0),
            credits_used=getattr(emails, "credits", 0),
            companies_failed=getattr(emails, "errors", 0),
        )
