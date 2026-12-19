"""Engine changes for the desktop app: team-size choice, browser channel and
skipping already-known startups while scrolling."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from startup_agent.config import Config
from startup_agent.jobs import JOB_COMPLETED, MODE_NEW, ScanManager, ScanSettings
from startup_agent.models import WebsiteStatus
from startup_agent.sources import wellfound_browser as wb
from startup_agent.sources.wellfound_browser import (
    EXTRACT_STARTUPS_JS,
    ProfileCard,
    ProfileData,
    WellfoundBrowserCollector,
)
from startup_agent.store import Store
from startup_agent.verify import WebsiteCheck

PREFIX = "form-input--companySizes--"


def _cfg(root: Path, **overrides) -> Config:
    values = {
        "db_path": root / "data" / "startups.db",
        "import_dir": root / "imports",
        "export_dir": root / "exports",
        "log_dir": root / "logs",
        "browser_profile": root / "profile",
        "enable_wellfound_browser": True,
    }
    values.update(overrides)
    return Config(**values)


def _url(slug: str) -> str:
    return f"https://wellfound.com/company/{slug}"


# --------------------------------------------------------------------- fakes
class FakeLocator:
    def __init__(self, page: FakePage, ids: list[str], kind: str) -> None:
        self.page, self.ids, self.kind = page, ids, kind

    async def count(self) -> int:
        return len(self.ids)

    @property
    def first(self) -> FakeLocator:
        return FakeLocator(self.page, self.ids[:1], self.kind)

    def nth(self, index: int) -> FakeLocator:
        return FakeLocator(self.page, [self.ids[index]], self.kind)

    async def get_attribute(self, name: str) -> str:
        return self.ids[0]

    async def is_checked(self) -> bool:
        return self.page.checked[self.ids[0]]

    async def evaluate(self, script: str) -> None:
        box = self.ids[0]
        self.page.checked[box] = not self.page.checked[box]

    async def click(self) -> None:
        return None

    async def wait_for(self, **_kwargs) -> None:
        return None


class FakePage:
    """Just enough of a Playwright page for the size filter."""

    def __init__(self, checked: dict[str, bool]) -> None:
        self.checked = checked

    def locator(self, selector: str) -> FakeLocator:
        if selector.startswith('input[id^="'):
            return FakeLocator(self, list(self.checked), "input")
        if selector.startswith(('label[for="', 'input[id="')):
            box = selector.split('"')[1]
            return FakeLocator(self, [box] if box in self.checked else [], "label")
        return FakeLocator(self, ["toggle"], "button")

    def get_by_role(self, *_args, **_kwargs) -> FakeLocator:
        return FakeLocator(self, ["view"], "button")

    async def evaluate(self, script: str):
        if script == wb._ACTIVE_FILTER_LABELS_JS:
            return [
                f"{box.removeprefix(PREFIX + 'SIZE_').replace('_', '-')} employees"
                for box, on in self.checked.items()
                if on
            ]
        return None


class ScrollPage:
    """A results list that reveals two more cards per scroll."""

    def __init__(self, slugs: list[str]) -> None:
        self.slugs = slugs
        self.shown = 2

    async def evaluate(self, script: str):
        if script == EXTRACT_STARTUPS_JS:
            return [
                {
                    "href": f"/company/{slug}",
                    "name": slug.title(),
                    "size": "1-10 Employees",
                    "text": "",
                }
                for slug in self.slugs[: self.shown]
            ]
        if script == wb._ACTIVE_FILTER_LABELS_JS:
            return ["1-10 employees"]
        self.shown += 2
        return None

    async def inner_text(self, _selector: str) -> str:
        return ""


def _collector(cfg: Config, **kwargs) -> WellfoundBrowserCollector:
    return WellfoundBrowserCollector(cfg, min_delay=0, max_delay=0, **kwargs)


# --------------------------------------------------------------------- tests
class CollectorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.cfg = _cfg(Path(self.temp.name))

    async def asyncTearDown(self) -> None:
        self.temp.cleanup()

    async def test_skip_known_does_not_count_towards_limit(self) -> None:
        collector = _collector(self.cfg)
        page = ScrollPage(["alpha", "beta", "gamma", "delta", "epsilon"])

        async def open_search():
            return page

        collector._open_search = open_search  # type: ignore[method-assign]  # a test double replaces the real one
        known = {_url("alpha"), _url("beta")}
        cards = await collector.discover_profiles(3, skip=lambda url: url in known)
        self.assertEqual(
            [c.profile_url for c in cards], [_url("gamma"), _url("delta"), _url("epsilon")]
        )
        self.assertEqual(collector.last_skipped, 2)

    async def test_multiple_size_ids_checked(self) -> None:
        ids = tuple(PREFIX + s for s in ("SIZE_1_10", "SIZE_11_50"))
        page = FakePage(
            {
                PREFIX + "SIZE_1_10": False,
                PREFIX + "SIZE_11_50": False,
                PREFIX + "SIZE_51_200": True,
            }
        )
        collector = _collector(
            self.cfg, size_ids=ids, size_labels=("1-10 employees", "11-50 employees")
        )
        self.assertTrue(await collector._apply_size_filter(page))
        self.assertEqual(
            page.checked,
            {
                PREFIX + "SIZE_1_10": True,
                PREFIX + "SIZE_11_50": True,
                PREFIX + "SIZE_51_200": False,
            },
        )

    async def test_filter_inactive_unless_every_label_present(self) -> None:
        page = FakePage({PREFIX + "SIZE_1_10": True, PREFIX + "SIZE_11_50": False})
        collector = _collector(self.cfg, size_labels=("1-10 employees", "11-50 employees"))
        self.assertFalse(await collector._size_filter_active(page))

    async def test_channel_passed_to_launch(self) -> None:
        seen: dict = {}

        class FakeContext:
            def on(self, _event, _handler) -> None:
                return None

        class FakeChromium:
            async def launch_persistent_context(self, **kwargs):
                seen.update(kwargs)
                return FakeContext()

        class FakePlaywright:
            chromium = FakeChromium()

            async def stop(self) -> None:
                return None

        class Starter:
            async def start(self):
                return FakePlaywright()

        import playwright.async_api as api

        original = api.async_playwright
        api.async_playwright = lambda: Starter()  # type: ignore[assignment]  # a test double replaces the real one
        try:
            await _collector(self.cfg, channel="msedge").start()
        finally:
            api.async_playwright = original  # type: ignore[assignment]  # puts the real one back
        self.assertEqual(seen["channel"], "msedge")

    def test_default_collector_follows_config(self) -> None:
        cfg = _cfg(
            Path(self.temp.name),
            wellfound_size_ids=(PREFIX + "SIZE_11_50",),
            wellfound_size_labels=("11-50 employees",),
            browser_channel="chrome",
        )
        store = Store(cfg.db_path)
        try:
            collector = ScanManager(cfg, store)._default_collector(ScanSettings())
        finally:
            store.close()
        self.assertEqual(collector.size_ids, (PREFIX + "SIZE_11_50",))
        self.assertEqual(collector.size_labels, ("11-50 employees",))
        self.assertEqual(collector.channel, "chrome")


class SkippingCollector:
    def __init__(self, slugs: list[str]) -> None:
        self.slugs = slugs
        self.last_skipped = 0

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def discover_profiles(
        self, max_profiles: int, *, on_card=None, skip=None
    ) -> list[ProfileCard]:
        cards: list[ProfileCard] = []
        self.last_skipped = 0
        for slug in self.slugs:
            if skip is not None and skip(_url(slug)):
                self.last_skipped += 1
                continue
            cards.append(
                ProfileCard(
                    name=slug.title(), profile_url=_url(slug), size="1-10 Employees", text=""
                )
            )
            if len(cards) >= max_profiles:
                break
        return cards

    async def inspect_profile(self, profile_url: str) -> ProfileData:
        slug = profile_url.rsplit("/", 1)[-1]
        return ProfileData(
            name=slug.title(),
            website=f"https://{slug}.example",
            website_source="Website section",
            size="1-10 Employees",
            tagline="",
            profile_url=profile_url,
        )


class AlwaysVerified:
    async def verify(self, url: str, *, company_name: str = "") -> WebsiteCheck:
        return WebsiteCheck(
            WebsiteStatus.VERIFIED, final_url=url, reason="HTTP 200", http_status=200
        )


class PlanTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.cfg = _cfg(Path(self.temp.name))
        self.cfg.ensure_dirs()
        self.store = Store(self.cfg.db_path)
        self.slugs = ["alpha", "beta"]
        self.jobs = ScanManager(
            self.cfg,
            self.store,
            collector_factory=lambda _settings: SkippingCollector(self.slugs),
            verifier=AlwaysVerified(),  # type: ignore[arg-type]  # a test double stands in for the real verifier
        )

    async def asyncTearDown(self) -> None:
        await self.jobs.close()
        self.store.close()
        self.temp.cleanup()

    async def _run(self, max_profiles: int) -> dict:
        job = await self.jobs.start(
            MODE_NEW, ScanSettings(max_profiles=max_profiles, delay_seconds=0.5)
        )
        for _ in range(200):
            snapshot = self.jobs.snapshot(job.job_id)
            if snapshot["status"] == JOB_COMPLETED:
                return snapshot
            await asyncio.sleep(0.05)
        self.fail(f"scan did not finish: {self.jobs.snapshot(job.job_id)}")

    async def test_plan_counts_skipped_known(self) -> None:
        await self._run(2)
        self.slugs = ["alpha", "beta", "gamma", "delta"]
        snapshot = await self._run(3)
        self.assertEqual(snapshot["duplicates_skipped"], 2)
        urls = [item["profile_url"] for item in self.store.scan_items(snapshot["job_id"])]
        self.assertEqual(urls, [_url("gamma"), _url("delta")])


if __name__ == "__main__":
    unittest.main()


class _Reached(Exception):
    pass


class _BlankPage:
    async def goto(self, url, **_):
        raise _Reached(url)


class _EmptyContext:
    """A browser whose last tab the user closed: no pages left."""

    def __init__(self) -> None:
        self.pages: list = []

    async def new_page(self):
        page = _BlankPage()
        self.pages.append(page)
        return page


class ClosedTabTests(unittest.TestCase):
    def test_search_opens_a_new_tab_when_the_user_closed_the_last_one(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            collector = _collector(_cfg(Path(root)))
            collector._context = _EmptyContext()
            with self.assertRaises(_Reached):
                asyncio.run(collector._open_search())
