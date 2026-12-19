"""Apollo's official API, used in place of the browser when the user saved an API key.

It offers the same methods the runner calls on ApolloBrowser, so the ledger, the credit cap,
candidate selection and the workbook work the same way. No browser, so no security check.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from .apollo import ApolloError, PeoplePage, RevealCaptureError
from .config import Settings
from .models import CompanyFacts, Person, RevealResult

log = logging.getLogger(__name__)

BASE_URL = "https://api.apollo.io/api/v1"
PER_PAGE = 30  # the runner stops paging when a page has fewer than 30 people
RATE_LIMIT_TRIES = 3
# Work email only: never ask for data that costs extra credits (phones, personal emails, waterfall).
WORK_EMAIL_ONLY = {
    "reveal_personal_emails": False,
    "reveal_phone_number": False,
    "run_waterfall_email": False,
    "run_waterfall_phone": False,
}
BAD_KEY_MESSAGE = (
    "Apollo did not accept the API key. Check it in Settings (Apollo API key), then start again."
)
NO_ACCESS_MESSAGE = (
    "Apollo says this plan or key has no API access for this step. Check the key's endpoints "
    "and your plan in Apollo (Settings > Integrations > API Keys), or remove the key to use the browser."
)
RATE_LIMIT_MESSAGE = "Apollo's API rate limit is still reached. Try the run again later."


class ApiAccessError(ApolloError):
    """The key or plan cannot use the API: every later company would fail the same way."""


class ApolloApi:
    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        retry_wait_cap: float = 120.0,
    ) -> None:
        self.settings = settings
        self.hide_window_preference = True
        self._transport = transport
        self._retry_wait_cap = retry_wait_cap
        self._last_org: dict[str, Any] = {}

    # The runner treats this like a browser that is always open and never shown.
    is_open = True
    window_hidden = True

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def ensure_logged_in(self) -> None:
        return None

    async def show_window(self) -> None:
        return None

    async def goto(self, url: str) -> None:
        return None

    async def challenge_visible(self) -> bool:
        return False

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        headers = {"x-api-key": self.settings.api_key, "Cache-Control": "no-cache"}
        async with httpx.AsyncClient(
            base_url=BASE_URL, transport=self._transport, timeout=60
        ) as client:
            for attempt in range(1, RATE_LIMIT_TRIES + 1):
                try:
                    response = await client.post(path, json=body, headers=headers)
                except httpx.HTTPError as exc:
                    raise ApolloError(
                        f"Could not reach Apollo's API ({type(exc).__name__})"
                    ) from exc
                if response.status_code == 401:
                    raise ApiAccessError(BAD_KEY_MESSAGE)
                if response.status_code == 403:
                    raise ApiAccessError(NO_ACCESS_MESSAGE)
                if response.status_code == 429:
                    if attempt == RATE_LIMIT_TRIES:
                        raise ApiAccessError(RATE_LIMIT_MESSAGE)
                    wait = _retry_after(response)
                    log.info("Apollo API rate limit; waiting %ss", wait)
                    await asyncio.sleep(min(wait, self._retry_wait_cap))
                    continue
                if response.status_code >= 400:
                    raise ApolloError(f"Apollo's API answered HTTP {response.status_code}")
                return response.json()
        # Not reached: the last try either returns or raises. Here for the type checker.
        raise ApiAccessError(RATE_LIMIT_MESSAGE)

    async def _search(self, domain: str, page_num: int, titles: list[str] | None) -> PeoplePage:
        body: dict[str, Any] = {
            "q_organization_domains_list": [domain],
            "page": page_num,
            "per_page": PER_PAGE,
        }
        if titles:
            body["person_titles"] = titles
        data = await self._post("/mixed_people/api_search", body)
        people = [_person(item) for item in data.get("people") or [] if item.get("id")]
        total = data.get("total_entries") or len(people)
        return PeoplePage(people=people, total_text=f"1 - {len(people)} of {total}")

    async def search_people(self, domain: str, page_num: int = 1) -> PeoplePage:
        return await self._search(domain, page_num, None)

    async def search_titles(self, domain: str, titles: list[str]) -> PeoplePage:
        return await self._search(domain, 1, titles)

    async def org_facts(self, org_id: str) -> CompanyFacts:
        return CompanyFacts()  # organization enrichment costs a credit; the reveal brings the facts

    async def reveal_email(
        self, person_href: str, expected_domain: str, before_click_cb=None
    ) -> RevealResult:
        person_id = person_href.removeprefix("api:")
        self._last_org = {}
        if before_click_cb is not None:
            await before_click_cb(None)  # recorded before the call that can spend a credit
        data = await self._post("/people/match", {"id": person_id, **WORK_EMAIL_ONLY})
        person = data.get("person") or {}
        self._last_org = person.get("organization") or {}
        email = (person.get("email") or "").strip()
        status = (person.get("email_status") or "").strip().lower()
        if not email or status != "verified":
            raise RevealCaptureError(
                f"Apollo's API returned no verified email (status: {status or 'none'}); "
                "check this company by hand"
            )
        return RevealResult(
            email=email, full_name=person.get("name") or "", title=person.get("title") or ""
        )

    async def person_facts(self) -> CompanyFacts:
        org = self._last_org
        place = ", ".join(str(org[key]) for key in ("city", "country") if org.get(key))
        return CompanyFacts(
            employees=str(org.get("estimated_num_employees") or ""),
            industries=[org["industry"]] if org.get("industry") else [],
            founded=str(org.get("founded_year") or ""),
            location=place,
            description=org.get("short_description") or "",
            keywords=list(org.get("keywords") or []),
        )


def _person(item: dict[str, Any]) -> Person:
    name = " ".join(
        part for part in (item.get("first_name"), item.get("last_name_obfuscated")) if part
    )
    return Person(
        person_key=str(item["id"]),
        name_raw=name,
        full_name=name,
        masked=True,  # the search hides last names; the reveal brings the full one
        title=item.get("title") or "",
        href=f"api:{item['id']}",
        reason="api-has-email" if item.get("has_email") else "unavailable",
    )


def _retry_after(response: httpx.Response) -> float:
    try:
        wait = float((response.json() or {}).get("retry_after_seconds") or 0)
    except ValueError:
        wait = 0.0
    return wait if wait > 0 else 30.0
