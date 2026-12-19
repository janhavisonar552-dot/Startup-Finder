"""Stand-in engines for development and UI checks (STARTUP_FINDER_FAKE_ENGINES=1).

They walk through every stage in a few seconds, never open a browser and never
touch Wellfound or Apollo. The real app never loads this module.
"""

from __future__ import annotations

import asyncio
import csv
import os
import time
from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook

NAMES = [
    "Lumen Labs",
    "Quill",
    "Ferrous",
    "Tidepool",
    "Orbital Kitchen",
    "Northbeam",
    "Plinth",
    "Sparrow AI",
]


def _company(i: int):
    from startup_agent.models import Company

    name = NAMES[i % len(NAMES)] + ("" if i < len(NAMES) else f" {i}")
    slug = name.lower().replace(" ", "")
    return Company(
        record_id=str(i),
        name=name,
        website=f"https://{slug}.example",
        employee_count="1-10 Employees",
        website_status="verified",
        wellfound_url=f"https://wellfound.com/company/{slug}",
        source_id=slug,
        discovered_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
    )


def _write_xlsx(path: Path, rows: list[list[str]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    sheet = book.worksheets[0]
    for row in rows:
        sheet.append(row)
    book.save(path)
    return path


class DevStore:
    def __init__(self) -> None:
        self.companies: list = []

    def verified_companies(self, run_id: str = "", limit: int = 0) -> list:
        return list(self.companies)

    def list_companies(self, *, limit: int = 50, offset: int = 0, search: str = "") -> list:
        rows = [c for c in reversed(self.companies) if search.lower() in c.name.lower()]
        return rows[offset : offset + limit]

    def close(self) -> None:
        return None


class DevScan:
    def __init__(self, store: DevStore, speed: float) -> None:
        self.store, self.speed = store, speed
        self.jobs: dict[str, dict] = {}
        self.cfg = SimpleNamespace()

    def recover(self):
        if os.environ.get("STARTUP_FINDER_FAKE_TROUBLE") != "resume":
            return None
        # Dev only: pretend the app was closed in the middle of a scan.
        self.jobs["S-0"] = {
            "job_id": "S-0",
            "status": "paused",
            "discovered": 3,
            "inspected": 1,
            "new_verified": 1,
            "duplicates_skipped": 0,
            "max_profiles": 3,
            "note": "",
            "error": "",
            "last_profile": "",
        }
        return self.get_job("S-0")

    async def start(self, mode, settings, **_):
        job_id = f"S-{len(self.jobs) + 1}"
        self.jobs[job_id] = {
            "job_id": job_id,
            "status": "running",
            "discovered": 0,
            "inspected": 0,
            "new_verified": 0,
            "duplicates_skipped": 0,
            "max_profiles": settings.max_profiles,
            "note": "",
            "error": "",
            "last_profile": "",
        }
        asyncio.get_running_loop().create_task(self._work(job_id))
        return SimpleNamespace(job_id=job_id)

    async def _work(self, job_id: str) -> None:
        job = self.jobs[job_id]
        await asyncio.sleep(self.speed * 2)
        job["discovered"] = job["max_profiles"]
        for _ in range(job["max_profiles"]):
            if job["status"] != "running":
                return
            company = _company(len(self.store.companies))
            job["last_profile"] = company.wellfound_url
            await asyncio.sleep(self.speed)
            self.store.companies.append(company)
            job["inspected"] += 1
            job["new_verified"] += 1
        job["status"] = "completed"

    def get_job(self, job_id):
        job = self.jobs.get(job_id)
        return SimpleNamespace(**job) if job else None

    def snapshot(self, job_id):
        return dict(self.jobs.get(job_id, {}))

    async def resume_job(self, job_id):
        self.jobs[job_id]["status"] = "running"
        asyncio.get_running_loop().create_task(self._work(job_id))
        return self.get_job(job_id)

    async def request_stop(self):
        for job in self.jobs.values():
            if job["status"] == "running":
                job["status"] = "stopped"

    async def close(self) -> None:
        await self.request_stop()


class DevEmails:
    def __init__(self, exports_dir: Path, speed: float) -> None:
        self.settings = SimpleNamespace(exports_dir=exports_dir, people_pages=2)
        self.browser = SimpleNamespace(settings=self.settings)
        self.speed = speed
        self._task: asyncio.Task | None = None
        self._stop = False
        self.state = self._fresh()
        # Dev only: "challenge", "check_failed", "closed" or "errors" makes the first email run hit that problem once, to check the UI.
        self.trouble = os.environ.get("STARTUP_FINDER_FAKE_TROUBLE", "")

    @staticmethod
    def _fresh():
        return SimpleNamespace(
            phase="idle",
            running=False,
            current_company="",
            credits=0,
            verified=0,
            guessed=0,
            planned=0,
            handled=0,
            output_path="",
            challenge="",
            login_required=False,
            last_error="",
            errors=0,
            logs=[],
        )

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self, path, limit, dry_run, hide_browser=True):
        text = await asyncio.to_thread(Path(path).read_text, encoding="utf-8")
        rows = list(csv.DictReader(text.splitlines()))[:limit]
        self.state = self._fresh()
        self.state.phase, self.state.running, self.state.planned = "running", True, len(rows)
        self._stop = False
        self._task = asyncio.get_running_loop().create_task(self._work(Path(path), rows))
        return vars(self.state)

    async def _work(self, path: Path, rows: list[dict]) -> None:
        out = []
        for row in rows:
            if self._stop:
                break
            row.setdefault(
                "domain", row.get("website", "").split("//")[-1].strip("/")
            )  # own lists may lack it
            self.state.current_company = row["company_name"]
            self.state.logs.append(
                f"[{time.strftime('%H:%M:%S')}] {row['company_name']} <{row['domain']}>"
            )
            await asyncio.sleep(self.speed)
            trouble, self.trouble = self.trouble, ""
            if trouble == "challenge":
                # Like the real run: wait in place while the user ticks the box, then go on.
                self.state.challenge = "Apollo showed a verification screen."
                await asyncio.sleep(self.speed * 4)
                self.state.challenge = ""
            if trouble == "check_failed":
                from apollo_tool.apollo import CHALLENGE_FAILED_MESSAGE

                self.state.challenge = CHALLENGE_FAILED_MESSAGE
                self.state.phase, self.state.running = "stopped", False
                return
            if trouble == "errors":
                self.state.errors += 2  # two companies failed; the run carries on
            if trouble == "closed":
                self.state.last_error = (
                    "ApolloError: The Apollo window was closed, so the run stopped. "
                    "Companies not checked yet will be tried on the next run."
                )
                self.state.phase, self.state.running = "error", False
                return
            self.state.credits += 1
            self.state.verified += 1
            self.state.guessed += 3
            self.state.handled += 1
            out.append(
                [
                    f"Founder of {row['company_name']}",
                    row["company_name"],
                    row["website"],
                    "Founder",
                    f"founder@{row['domain']}",
                ]
            )
        target = Path(self.settings.exports_dir) / f"{path.stem}_apollo_dev.xlsx"
        self.state.output_path = str(
            _write_xlsx(
                target, [["Employee Name", "Company Name", "Website", "Job Title", "Email"], *out]
            )
        )
        self.state.phase = "stopped" if self._stop else "done"
        self.state.running = False

    async def stop(self):
        self._stop = True
        self.state.phase = "stopping"
        return vars(self.state)

    def status(self) -> dict:
        data = dict(vars(self.state))
        data["logs"] = list(self.state.logs)
        return data

    async def show_browser(self) -> bool:
        return True

    async def close_browser(self) -> None:
        return None


class DevDiscovery:
    def __init__(self, store: DevStore, exports_dir: Path) -> None:
        self.store = store
        self.exporter = SimpleNamespace(cfg=SimpleNamespace(export_dir=exports_dir))

    async def export_sheet(self, kind, *, platform=""):
        rows = [[c.name, c.website, "Wellfound", c.employee_count] for c in self.store.companies]
        path = self.exporter.cfg.export_dir / f"startups_{time.strftime('%Y%m%d-%H%M%S')}.xlsx"
        return SimpleNamespace(
            path=_write_xlsx(path, [["Name", "Website", "Platform", "Members"], *rows])
        )


class DevLedger:
    def find_company(self, domain, wfid=""):
        return None

    def reset_domain(self, domain):
        return False


class DevLogins:
    def __init__(self) -> None:
        self.open_sites: set[str] = set()

    def busy(self) -> bool:
        return bool(self.open_sites)

    async def open(self, site):
        self.open_sites.add(site)

    async def check(self, site):
        if site not in self.open_sites:
            raise ValueError("Open the sign-in window first.")
        return True

    async def close(self, site):
        self.open_sites.discard(site)

    async def close_all(self):
        self.open_sites.clear()

    async def drop_closed(self):
        return None
