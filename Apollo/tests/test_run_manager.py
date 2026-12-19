import asyncio
import json

from apollo_tool.config import Settings
from apollo_tool.db import Database
from apollo_tool.runner import RunManager


class _ClosedWindowBrowser:
    """Apollo's window gets closed by hand while the first company is searched."""

    def __init__(self):
        self.is_open = False
        self.window_hidden = False
        self.hide_window_preference = True
        self.searched = []

    async def start(self):
        self.is_open = True

    async def ensure_logged_in(self):
        return None

    async def search_people(self, domain, page_num):
        self.searched.append(domain)
        self.is_open = False
        raise RuntimeError("Target page, context or browser has been closed")

    async def close(self):
        self.is_open = False


def test_closing_the_apollo_window_stops_the_run(tmp_path):
    csv = tmp_path / "in.csv"
    csv.write_text(
        "company,website\nAcme,acme.io\nBeta,beta.io\nGamma,gamma.io\n", encoding="utf-8"
    )
    settings = Settings(
        root=tmp_path,
        profile_dir=tmp_path / "p",
        db_path=tmp_path / "a.db",
        imports_dir=tmp_path,
        uploads_dir=tmp_path,
        exports_dir=tmp_path / "out",
        logs_dir=tmp_path / "logs",
        company_delay_min=0,
        company_delay_max=0,
    )
    settings.ensure_dirs()
    manager = RunManager(settings, Database(settings.db_path))
    manager.browser = _ClosedWindowBrowser()

    async def run():
        await manager.start(csv, limit=3, dry_run=False, hide_browser=True)
        await manager._task

    asyncio.run(run())
    # One company was being searched; the other two are left for the next run, not failed one by one.
    assert manager.browser.searched == ["acme.io"]
    assert "window was closed" in manager.state.last_error
    assert manager.db.result_for("beta.io", "") is None


def test_companies_already_in_the_ledger_are_never_picked_again(tmp_path):
    # The core promise: a company Apollo already handled is not searched or paid for twice.
    from apollo_tool.excel_input import read_input
    from apollo_tool.models import CompanyFacts, CompanyResult

    csv = tmp_path / "in.csv"
    csv.write_text(
        "company,website\nAcme,acme.io\nBeta,beta.io\nGamma,gamma.io\nDelta,delta.io\nNew,new.io\n"
        "Acme again,https://www.acme.io/about\n",
        encoding="utf-8",
    )
    settings = Settings(
        root=tmp_path,
        profile_dir=tmp_path / "p",
        db_path=tmp_path / "a.db",
        imports_dir=tmp_path,
        uploads_dir=tmp_path,
        exports_dir=tmp_path / "out",
        logs_dir=tmp_path / "logs",
        company_delay_min=0,
        company_delay_max=0,
    )
    settings.ensure_dirs()
    db = Database(settings.db_path)
    db.save_result(
        CompanyResult(
            domain="acme.io",
            company_name="Acme",
            wellfound_company_id="",
            status="processed",
            email="a@acme.io",
            email_source="verified",
        ),
        "r1",
    )
    db.begin_attempt("beta.io", "Beta", "", "r1", 10)  # as in a run: the attempt row comes first
    db.mark_unknown("beta.io", "Beta", "", "clicked, no address", "r1")
    db.begin_attempt("gamma.io", "Gamma", "", "r1", 10)
    db.mark_no_candidate("delta.io", "Delta", "", "no founder", CompanyFacts(), [], "r1")
    manager = RunManager(settings, db)

    picked = [row.domain for row in manager._select_work(read_input(csv), limit=10)]
    assert picked == ["new.io"]


class _VerifyOnceBrowser(_ClosedWindowBrowser):
    """Apollo shows "Verify you are human" on the first search; the user ticks it a moment later."""

    def __init__(self, solvable=True, clears_after=1, reloads_on_tick=False):
        super().__init__()
        self.reloads_on_tick = reloads_on_tick
        self.solvable = solvable
        self.clears_after = clears_after
        self.polls = 0
        self.shown = False

    async def search_people(self, domain, page_num):
        from apollo_tool.apollo import ChallengeDetected, PeoplePage

        self.searched.append(domain)
        if len(self.searched) == 1:
            raise ChallengeDetected("Apollo showed a verification screen.", solvable=self.solvable)
        return PeoplePage(people=[], total_text="0 people", org_id="", body_text="")

    async def challenge_visible(self):
        self.polls += 1
        if self.polls == 1 and self.reloads_on_tick:
            from playwright.async_api import Error

            raise Error("Execution context was destroyed, most likely because of a navigation")
        return self.polls <= self.clears_after

    async def show_window(self):
        self.shown = True


def _settings(tmp_path, **extra):
    settings = Settings(
        root=tmp_path,
        profile_dir=tmp_path / "p",
        db_path=tmp_path / "a.db",
        imports_dir=tmp_path,
        uploads_dir=tmp_path,
        exports_dir=tmp_path / "out",
        logs_dir=tmp_path / "logs",
        company_delay_min=0,
        company_delay_max=0,
        challenge_poll_seconds=0,
        **extra,
    )
    settings.ensure_dirs()
    return settings


def _run_one_company(tmp_path, browser, **extra):
    csv = tmp_path / "in.csv"
    csv.write_text("company,website\nAcme,acme.io\n", encoding="utf-8")
    manager = RunManager(_settings(tmp_path, **extra), Database(tmp_path / "a.db"))
    manager.browser = browser

    async def run():
        await manager.start(csv, limit=1, dry_run=False, hide_browser=True)
        await manager._task

    asyncio.run(run())
    return manager


def test_run_waits_for_the_user_to_verify_then_retries_the_same_company(tmp_path):
    browser = _VerifyOnceBrowser(clears_after=2)
    manager = _run_one_company(tmp_path, browser)
    assert browser.shown  # the hidden Chrome window came up so the box can be ticked
    assert browser.searched == ["acme.io", "acme.io"]
    assert manager.state.phase == "done"
    assert manager.state.challenge == ""
    assert manager.db.result_for("acme.io", "").status == "no_candidate"


def test_run_stops_when_nobody_verifies_in_time(tmp_path):
    browser = _VerifyOnceBrowser(clears_after=10**6)
    manager = _run_one_company(tmp_path, browser, challenge_wait_seconds=0)
    assert browser.searched == ["acme.io"]
    assert manager.state.phase == "stopped"
    assert manager.state.challenge
    assert manager.db.result_for("acme.io", "") is None  # left for the next run


def test_plan_page_is_not_waited_on(tmp_path):
    browser = _VerifyOnceBrowser(solvable=False)
    manager = _run_one_company(tmp_path, browser)
    assert browser.polls == 0
    assert manager.state.phase == "stopped"


def test_page_reloading_as_the_box_is_ticked_does_not_drop_the_company(tmp_path):
    browser = _VerifyOnceBrowser(clears_after=1, reloads_on_tick=True)
    manager = _run_one_company(tmp_path, browser)
    assert browser.searched == ["acme.io", "acme.io"]
    assert manager.state.errors == 0


def _api_manager(tmp_path, handler, companies=("Acme,acme.io",)):
    import httpx
    from apollo_tool.apollo_api import ApolloApi

    csv = tmp_path / "in.csv"
    csv.write_text("company,website\n" + "\n".join(companies) + "\n", encoding="utf-8")
    settings = _settings(tmp_path, api_key="test-key")
    manager = RunManager(settings, Database(tmp_path / "a.db"))
    manager.browser = ApolloApi(settings, transport=httpx.MockTransport(handler), retry_wait_cap=0)

    async def run():
        await manager.start(csv, limit=len(companies), dry_run=False, hide_browser=True)
        await manager._task

    asyncio.run(run())
    return manager


def _apollo_api(status="verified"):
    import httpx

    calls = []

    def handler(request):
        path = request.url.path
        calls.append(path)
        if path.endswith("/people/match"):
            return httpx.Response(
                200,
                json={
                    "person": {
                        "name": "Asha Rao",
                        "title": "Founder",
                        "email": "asha.rao@acme.io",
                        "email_status": status,
                        "organization": {"estimated_num_employees": 6},
                    }
                },
            )
        people = [
            {
                "id": "p1",
                "first_name": "Asha",
                "last_name_obfuscated": "Ra***o",
                "title": "Founder",
                "has_email": True,
            },
            {
                "id": "p2",
                "first_name": "Ravi",
                "last_name_obfuscated": "Ku***r",
                "title": "Engineer",
                "has_email": True,
            },
        ]
        return httpx.Response(200, json={"people": people, "total_entries": 2})

    return handler, calls


def test_api_run_reveals_one_email_and_records_it(tmp_path):
    handler, calls = _apollo_api()
    manager = _api_manager(tmp_path, handler)
    assert manager.state.phase == "done"
    assert calls.count("/api/v1/people/match") == 1
    result = manager.db.result_for("acme.io", "")
    assert result.status == "processed" and result.email == "asha.rao@acme.io"
    assert manager.state.credits == 1


def test_api_run_does_not_charge_a_company_twice(tmp_path):
    handler, calls = _apollo_api()
    _api_manager(tmp_path, handler)
    calls.clear()
    _api_manager(tmp_path, handler)
    assert calls == []  # already in the ledger: no search, no credit


def test_api_email_that_is_not_verified_goes_to_review_and_the_run_goes_on(tmp_path):
    handler, _calls = _apollo_api(status="unverified")
    manager = _api_manager(tmp_path, handler, companies=("Acme,acme.io", "Beta,beta.io"))
    assert manager.db.result_for("acme.io", "").status == "unknown"
    assert manager.db.result_for("beta.io", "").status == "unknown"  # the second company was tried
    assert manager.state.phase == "done"


def test_bad_api_key_stops_the_run_with_a_plain_message(tmp_path):
    import httpx
    from apollo_tool.apollo_api import BAD_KEY_MESSAGE

    manager = _api_manager(
        tmp_path, lambda request: httpx.Response(401), companies=("Acme,acme.io", "Beta,beta.io")
    )
    assert manager.state.phase == "error"
    assert manager.state.last_error == BAD_KEY_MESSAGE
    assert manager.db.result_for("acme.io", "") is None
    assert manager.db.result_for("beta.io", "") is None


def test_run_switches_between_api_and_browser_with_the_key(tmp_path):
    from apollo_tool.apollo import ApolloBrowser
    from apollo_tool.apollo_api import ApolloApi

    manager = RunManager(_settings(tmp_path, api_key="k"), Database(tmp_path / "a.db"))
    manager.use_engine_for_settings()
    assert isinstance(manager.browser, ApolloApi)
    manager.settings = _settings(tmp_path)
    manager.use_engine_for_settings()
    assert isinstance(manager.browser, ApolloBrowser)


def _per_domain_api(with_people):
    """Companies in with_people have a founder with an email; the rest have nobody in Apollo."""
    import httpx

    matches = []

    def handler(request):
        body = json.loads(request.content)
        if request.url.path.endswith("/people/match"):
            matches.append(body["id"])
            domain = body["id"].split("@", 1)[1]
            return httpx.Response(
                200,
                json={
                    "person": {
                        "name": "Asha Rao",
                        "title": "Founder",
                        "email": f"asha@{domain}",
                        "email_status": "verified",
                    }
                },
            )
        domain = body["q_organization_domains_list"][0]
        people = []
        if domain in with_people:
            people = [
                {
                    "id": f"p@{domain}",
                    "first_name": "Asha",
                    "last_name_obfuscated": "Ra***o",
                    "title": "Founder",
                    "has_email": True,
                }
            ]
        return httpx.Response(200, json={"people": people, "total_entries": len(people)})

    return handler, matches


def _run_with_cap(tmp_path, handler, domains, cap):
    import httpx
    from apollo_tool.apollo_api import ApolloApi

    csv = tmp_path / "in.csv"
    csv.write_text("company,website\n" + "".join(f"{d},{d}\n" for d in domains), encoding="utf-8")
    settings = _settings(tmp_path, api_key="test-key")
    manager = RunManager(settings, Database(tmp_path / "a.db"))
    manager.browser = ApolloApi(settings, transport=httpx.MockTransport(handler), retry_wait_cap=0)

    async def run():
        await manager.start(csv, limit=cap, dry_run=False, hide_browser=True)
        await manager._task

    asyncio.run(run())
    return manager


def test_companies_without_apollo_data_do_not_use_up_the_credit_limit(tmp_path):
    domains = ["a.io", "b.io", "c.io", "d.io"]
    handler, matches = _per_domain_api(with_people={"c.io", "d.io"})
    manager = _run_with_cap(tmp_path, handler, domains, cap=2)
    assert matches == ["p@c.io", "p@d.io"]  # a.io and b.io had nobody, so the run went on
    assert manager.state.credits == 2
    assert manager.state.phase == "done"


def test_run_stops_once_the_credit_limit_is_spent(tmp_path):
    domains = ["a.io", "b.io", "c.io"]
    handler, matches = _per_domain_api(with_people=set(domains))
    manager = _run_with_cap(tmp_path, handler, domains, cap=2)
    assert matches == ["p@a.io", "p@b.io"]
    assert manager.state.credits == 2
    assert manager.db.result_for("c.io", "") is None  # left for the next run
