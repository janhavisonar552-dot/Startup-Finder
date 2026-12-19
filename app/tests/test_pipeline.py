import asyncio
import csv
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.engines import add_engine_paths
from app.paths import AppPaths
from app.runlog import RunLog
from app.settings import AppSettings

add_engine_paths()

from startup_agent.models import Company

from app.pipeline import Pipeline, write_email_input


# --------------------------------------------------------------------- fakes
class FakeScan:
    def __init__(self, final="completed"):
        self.final = final
        self.status = ""
        self.started = []
        self.resumed = []
        self.stop_requested = False
        self.closed = False
        self.recovered = None

    async def start(self, mode, settings=None, **_):
        self.started.append((mode, settings))
        self.status = self.final
        return SimpleNamespace(job_id="S-1")

    def get_job(self, job_id):
        return SimpleNamespace(
            job_id=job_id,
            status=self.status,
            note="note",
            error="Wellfound showed a verification page",
        )

    def snapshot(self, job_id):
        return {"job_id": job_id, "status": self.status, "discovered": 3, "new_verified": 2}

    async def resume_job(self, job_id):
        self.resumed.append(job_id)
        self.status = "completed"
        return self.get_job(job_id)

    async def request_stop(self):
        self.stop_requested = True
        self.status = "stopped"

    def recover(self):
        return self.recovered

    async def close(self):
        self.closed = True


class FakeEmails:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.calls = []
        self.challenge_once = False
        self.challenge_text = "Apollo verification"
        self.hold = False
        self.stopped = False
        self.browser_closed = False
        self.errors = 0
        self._running = False
        self.state = SimpleNamespace(
            output_path="",
            challenge="",
            login_required=False,
            phase="idle",
            last_error="",
            verified=0,
            guessed=0,
            credits=0,
        )

    @property
    def running(self):
        return self._running

    async def start(self, path, limit, dry_run, hide_browser=True):
        self.calls.append((Path(path), limit, dry_run, hide_browser))
        out = self.tmp / f"emails_{len(self.calls)}.xlsx"
        out.write_text("x")
        challenge = self.challenge_text if self.challenge_once and len(self.calls) == 1 else ""
        self.state = SimpleNamespace(
            output_path=str(out),
            challenge=challenge,
            login_required=False,
            phase="stopped" if challenge else "done",
            last_error="",
            verified=1,
            guessed=2,
            credits=1,
            errors=self.errors,
            logs=["[10:00:01] [1/1] Acme <acme.io>", "[10:00:09] Run finished"],
        )
        self._running = self.hold
        return {}

    async def stop(self):
        self.stopped = True
        self._running = False
        self.state.phase = "stopped"

    def status(self):
        return {"phase": self.state.phase}

    async def close_browser(self):
        self.browser_closed = True


class FakeLedger:
    def __init__(self, statuses=None):
        self.statuses = statuses or {}

    def find_company(self, domain, wfid=""):
        status = self.statuses.get(domain)
        return {"status": status} if status else None


class FakeStore:
    def __init__(self, companies):
        self.companies = companies

    def verified_companies(self, run_id="", limit=0):
        return self.companies


class FakeDiscovery:
    def __init__(self, tmp):
        self.tmp = tmp
        self.calls = 0

    async def export_sheet(self, kind, *, platform=""):
        self.calls += 1
        path = self.tmp / "startups.xlsx"
        path.write_text("x")
        return SimpleNamespace(path=path)


class FakeLogins:
    def __init__(self):
        self.open_sites = set()
        self.closed = []

    def busy(self):
        return bool(self.open_sites)

    async def close(self, site):
        self.open_sites.discard(site)
        self.closed.append(site)

    async def close_all(self):
        for site in list(self.open_sites):
            await self.close(site)

    async def drop_closed(self):
        return None


def company(name, website, slug=""):
    return Company(
        record_id=name,
        name=name,
        website=website,
        employee_count="1-10",
        wellfound_url=f"https://wellfound.com/company/{slug or name.lower()}",
        source_id=slug or name.lower(),
    )


@pytest.fixture
def env(tmp_path):
    paths = AppPaths.default()
    paths.ensure()
    settings = AppSettings(exports_dir=str(tmp_path / "out"))
    store = FakeStore(
        [company("Alpha", "https://alpha.io"), company("Beta", "https://www.beta.dev/x")]
    )
    ns = SimpleNamespace(
        paths=paths,
        settings=settings,
        scan=FakeScan(),
        emails=FakeEmails(tmp_path),
        ledger=FakeLedger(),
        store=store,
        discovery=FakeDiscovery(tmp_path),
        logins=FakeLogins(),
        runlog=RunLog(paths.runs_file),
        events=[],
    )

    def build():
        p = Pipeline(
            scan=ns.scan,
            store=ns.store,
            discovery=ns.discovery,
            emails=ns.emails,
            ledger=ns.ledger,
            runlog=ns.runlog,
            paths=paths,
            get_settings=lambda: ns.settings,
            logins=ns.logins,
            poll=0.01,
        )

        async def notify(kind, status):
            ns.events.append(kind)

        p.notify = notify
        return p

    ns.build = build
    return ns


async def finish(pipeline, timeout=5.0):
    for _ in range(int(timeout / 0.01)):
        status = pipeline.status()
        if not status["running"]:
            return status
        await asyncio.sleep(0.01)
    raise AssertionError(f"pipeline still running: {pipeline.status()}")


async def wait_attention(pipeline):
    for _ in range(500):
        if pipeline.status()["needs_attention"]:
            return pipeline.status()
        await asyncio.sleep(0.01)
    raise AssertionError("no attention request")


# --------------------------------------------------------------------- tests
def test_email_input_skips_ledger_companies(tmp_path):
    companies = [
        company("Alpha", "https://alpha.io"),
        company("Beta", "https://beta.dev"),
        company("Gamma", "https://gamma.ai"),
    ]
    path = tmp_path / "in.csv"
    written = write_email_input(companies, FakeLedger({"beta.dev": "processed"}), path)
    assert written == 2
    rows = list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))
    assert [r["domain"] for r in rows] == ["alpha.io", "gamma.ai"]
    assert rows[0]["company_name"] == "Alpha"
    assert rows[0]["wellfound_company_id"] == "alpha"


def test_email_input_retries_no_candidate_companies(tmp_path):
    written = write_email_input(
        [company("Alpha", "https://alpha.io")],
        FakeLedger({"alpha.io": "no_candidate"}),
        tmp_path / "in.csv",
    )
    assert written == 1


def test_email_input_skips_missing_domain(tmp_path):
    written = write_email_input(
        [company("Alpha", ""), company("Beta", "https://beta.dev")],
        FakeLedger(),
        tmp_path / "in.csv",
    )
    assert written == 1


def test_stages_run_in_order(env):
    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        return await finish(p)

    status = asyncio.run(go())
    assert status["stage"] == "done"
    _mode, scan_settings = env.scan.started[0]
    assert scan_settings.max_profiles == 5
    path, limit, dry_run, hide = env.emails.calls[0]
    assert limit == 5 and dry_run is False and hide is True
    assert path.read_text(encoding="utf-8").count("\n") == 3  # header + 2 companies
    assert status["output_path"] == str(env.emails.tmp / "emails_1.xlsx")
    assert env.events == ["started", "finished"]
    entry = env.runlog.recent()[0]
    assert entry["status"] == "done"
    # what the run details page shows without reading technical logs
    assert entry["found"] == 3 and entry["new_startups"] == 2
    assert entry["activity"] == ["[10:00:01] [1/1] Acme <acme.io>", "[10:00:09] Run finished"]
    assert entry["companies_failed"] == 0


def test_companies_that_failed_are_kept_in_the_run_entry(env):
    # A run where Apollo could not check some companies must not read as a clean success later.
    env.emails.errors = 2

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        return await finish(p)

    asyncio.run(go())
    assert env.runlog.recent()[0]["companies_failed"] == 2


def test_no_emails_uses_wellfound_export(env):
    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=False)
        return await finish(p)

    status = asyncio.run(go())
    assert env.emails.calls == []
    assert env.discovery.calls == 1
    assert status["output_path"].endswith("startups.xlsx")


def test_nothing_new_for_emails_uses_wellfound_export(env):
    env.ledger.statuses = {"alpha.io": "processed", "beta.dev": "processed"}

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        return await finish(p)

    status = asyncio.run(go())
    assert env.emails.calls == []
    assert status["output_path"].endswith("startups.xlsx")


def test_paused_scan_sets_needs_attention_and_continue_resumes(env):
    env.scan.final = "paused"

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=False)
        attention = await wait_attention(p)
        assert attention["needs_attention"]["site"] == "wellfound"
        assert "verification" in attention["needs_attention"]["message"]
        await p.continue_run()
        return await finish(p)

    status = asyncio.run(go())
    assert env.scan.resumed == ["S-1"]
    assert status["stage"] == "done"
    assert status["needs_attention"] is None
    assert "needs_attention" in env.events


def test_apollo_challenge_sets_needs_attention(env):
    env.emails.challenge_once = True

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        attention = await wait_attention(p)
        assert attention["needs_attention"]["site"] == "apollo"
        await p.continue_run()
        return await finish(p)

    status = asyncio.run(go())
    assert len(env.emails.calls) == 2
    assert env.emails.calls[0][0] == env.emails.calls[1][0]  # same input file again
    hidden = [call[3] for call in env.emails.calls]
    assert hidden == [True, False]  # after the user verified, the window stays on screen
    assert status["stage"] == "done"


def test_apollo_verification_mid_run_clears_itself_once_the_user_ticks_the_box(env):
    # The user ticks "Verify you are human" in Chrome; the run must carry on without a Continue press.
    env.emails.hold = True

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        while not env.emails.calls:
            await asyncio.sleep(0.01)
        env.emails.state.challenge = "Apollo verification"  # the email run waits in place
        attention = (await wait_attention(p))["needs_attention"]
        assert attention["site"] == "apollo"
        assert attention["auto"] is True
        assert "by itself" in attention["message"]
        env.emails.state.challenge = ""  # ticked
        for _ in range(500):
            if p.status()["needs_attention"] is None:
                break
            await asyncio.sleep(0.01)
        assert p.status()["needs_attention"] is None
        env.emails._running = False
        return await finish(p)

    status = asyncio.run(go())
    assert len(env.emails.calls) == 1  # the same run went on; nothing was restarted
    assert status["stage"] == "done"


def test_apollo_plan_page_tells_user_to_pick_a_plan(env):
    from apollo_tool.apollo import PLAN_WALL_MESSAGE

    env.emails.challenge_once = True
    env.emails.challenge_text = PLAN_WALL_MESSAGE

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        attention = await wait_attention(p)
        await p.stop()
        return attention

    attention = asyncio.run(go())
    assert attention["needs_attention"]["message"] == PLAN_WALL_MESSAGE


def test_apollo_check_that_cannot_complete_stops_the_run_with_a_clear_message(env):
    from apollo_tool.apollo import CHALLENGE_FAILED_MESSAGE

    env.emails.challenge_once = True
    env.emails.challenge_text = CHALLENGE_FAILED_MESSAGE

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        return await finish(p)

    status = asyncio.run(go())
    assert status["stage"] == "error"
    assert status["error"] == CHALLENGE_FAILED_MESSAGE
    assert status["needs_attention"] is None  # no Continue and no 15-minute wait
    assert len(env.emails.calls) == 1


def test_start_refused_while_running(env):
    env.emails.hold = True

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        with pytest.raises(ValueError, match="already active"):
            await p.start(new_startups=5, find_emails=True)
        await p.stop()
        return await finish(p)

    assert asyncio.run(go())["stage"] == "stopped"


def test_start_refused_while_login_open(env):
    env.logins.open_sites.add("apollo")

    async def go():
        with pytest.raises(ValueError, match="sign-in window is still open"):
            await env.build().start(new_startups=5, find_emails=True)

    asyncio.run(go())
    assert env.scan.started == []


def test_shutdown_stops_both_engines_and_closes_browsers(env):
    env.emails.hold = True

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        for _ in range(200):
            if env.emails.calls:
                break
            await asyncio.sleep(0.01)
        env.logins.open_sites.add("wellfound")
        await p.shutdown()
        return p.status()

    status = asyncio.run(go())
    assert env.emails.stopped and env.emails.browser_closed
    assert env.scan.closed
    assert env.logins.closed == ["wellfound"]
    assert status["running"] is False


def test_notify_failure_does_not_fail_run(env):
    async def go():
        p = env.build()

        async def broken(kind, status):
            raise RuntimeError("telegram down")

        p.notify = broken
        await p.start(new_startups=5, find_emails=True)
        return await finish(p)

    assert asyncio.run(go())["stage"] == "done"


def test_interrupted_scan_reported_and_resumable(env):
    env.scan.recovered = SimpleNamespace(job_id="S-old")

    async def go():
        p = env.build()
        assert p.status()["resumable_scan_id"] == "S-old"
        await p.resume_last()
        return await finish(p)

    status = asyncio.run(go())
    assert env.scan.resumed == ["S-old"]
    assert env.scan.started == []
    assert status["stage"] == "done"
    assert status["resumable_scan_id"] == ""


def test_scan_failure_is_error_stage(env):
    env.scan.final = "failed"

    async def go():
        p = env.build()
        await p.start(new_startups=5, find_emails=True)
        return await finish(p)

    status = asyncio.run(go())
    assert status["stage"] == "error"
    assert status["error"]
    assert env.emails.calls == []
    assert "error" in env.events


def test_runlog_marks_runs_cut_off_by_closing_the_app(tmp_path):
    log = RunLog(tmp_path / "runs.jsonl")
    log.add({"run_id": "a", "status": "done"})
    log.add({"run_id": "b", "status": "running"})
    log.close_stale()
    entries = {e["run_id"]: e for e in log.recent()}
    assert entries["a"]["status"] == "done"
    assert entries["b"]["status"] == "stopped"
    assert "closed" in entries["b"]["error"]


def test_runlog_keeps_last_entries(tmp_path):
    log = RunLog(tmp_path / "runs.jsonl", keep=3)
    for i in range(5):
        log.add({"run_id": str(i)})
    log.update("4", status="done")
    assert [e["run_id"] for e in log.recent()] == ["4", "3", "2"]
    assert log.recent()[0]["status"] == "done"


def test_the_credit_limit_is_the_number_of_new_startups(env):
    async def go():
        p = env.build()
        await p.start(new_startups=4, find_emails=True)
        return await finish(p)

    asyncio.run(go())
    _path, limit, _dry_run, _hide = env.emails.calls[0]
    assert limit == 4
    assert env.runlog.recent()[0]["credits_cap"] == 4


def test_a_resumed_run_takes_its_credit_limit_from_the_new_startups_setting(env):
    env.settings.new_per_run = 7
    env.scan.recovered = SimpleNamespace(job_id="S-old")

    async def go():
        p = env.build()
        await p.resume_last()
        return await finish(p)

    asyncio.run(go())
    assert env.emails.calls[0][1] == 7
