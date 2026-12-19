import asyncio
import json

import httpx
import pytest
from apollo_tool.apollo import RevealCaptureError
from apollo_tool.apollo_api import ApiAccessError, ApolloApi
from apollo_tool.config import Settings

KEY = "test-key-123"


def _api(tmp_path, handler, **extra):
    settings = Settings(root=tmp_path, logs_dir=tmp_path / "logs", api_key=KEY, **extra)
    return ApolloApi(settings, transport=httpx.MockTransport(handler), retry_wait_cap=0)


def _search_reply(people, total=None):
    return httpx.Response(
        200, json={"people": people, "total_entries": len(people) if total is None else total}
    )


FOUNDER = {
    "id": "p1",
    "first_name": "Asha",
    "last_name_obfuscated": "Ra***o",
    "title": "Founder & CEO",
    "has_email": True,
    "organization": {"name": "Acme"},
}


def test_search_maps_people_and_sends_the_key(tmp_path):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-api-key")
        seen["body"] = json.loads(request.content)
        return _search_reply([FOUNDER, {**FOUNDER, "id": "p2", "has_email": False}], total=42)

    page = asyncio.run(_api(tmp_path, handler).search_people("acme.test", 2))
    assert seen["url"].endswith("/api/v1/mixed_people/api_search")
    assert seen["key"] == KEY
    assert seen["body"]["q_organization_domains_list"] == ["acme.test"]
    assert seen["body"]["page"] == 2
    first, second = page.people
    assert (first.person_key, first.full_name, first.title) == (
        "p1",
        "Asha Ra***o",
        "Founder & CEO",
    )
    assert first.masked and first.href == "api:p1" and first.reason == "api-has-email"
    assert second.reason == "unavailable"
    assert "of 42" in page.total_text


def test_title_search_sends_titles(tmp_path):
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return _search_reply([])

    page = asyncio.run(_api(tmp_path, handler).search_titles("acme.test", ["CEO", "Recruiter"]))
    assert seen["body"]["person_titles"] == ["CEO", "Recruiter"]
    assert page.people == []


def _match_reply(status="verified", email="asha@acme.test"):
    return httpx.Response(
        200,
        json={
            "person": {
                "id": "p1",
                "name": "Asha Rao",
                "title": "Founder & CEO",
                "email": email,
                "email_status": status,
                "organization": {
                    "estimated_num_employees": 8,
                    "industry": "fintech",
                    "founded_year": 2021,
                    "city": "Pune",
                    "country": "India",
                    "short_description": "Payments for shops",
                },
            }
        },
    )


def test_reveal_records_the_attempt_before_spending_a_credit(tmp_path):
    order = []

    def handler(request):
        order.append("match")
        assert str(request.url).endswith("/api/v1/people/match")
        assert json.loads(request.content)["id"] == "p1"
        return _match_reply()

    async def before(credits_before):
        order.append("attempt")

    api = _api(tmp_path, handler)
    reveal = asyncio.run(api.reveal_email("api:p1", "acme.test", before_click_cb=before))
    assert order == ["attempt", "match"]
    assert (reveal.email, reveal.full_name, reveal.title) == (
        "asha@acme.test",
        "Asha Rao",
        "Founder & CEO",
    )
    facts = asyncio.run(api.person_facts())
    assert facts.employees == "8" and facts.founded == "2021"
    assert facts.industries == ["fintech"] and facts.location == "Pune, India"


@pytest.mark.parametrize(("status", "email"), [("unverified", "asha@acme.test"), ("verified", "")])
def test_reveal_without_a_verified_email_is_not_saved_as_verified(tmp_path, status, email):
    api = _api(tmp_path, lambda request: _match_reply(status, email))
    with pytest.raises(RevealCaptureError):
        asyncio.run(api.reveal_email("api:p1", "acme.test"))


@pytest.mark.parametrize(("code", "words"), [(401, "API key"), (403, "API access")])
def test_bad_key_or_plan_stops_with_a_plain_message(tmp_path, code, words):
    api = _api(tmp_path, lambda request: httpx.Response(code, json={}))
    with pytest.raises(ApiAccessError) as caught:
        asyncio.run(api.search_people("acme.test"))
    assert words in str(caught.value)


def test_rate_limit_waits_then_retries(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, json={"retry_after_seconds": 5})
        return _search_reply([FOUNDER])

    page = asyncio.run(_api(tmp_path, handler).search_people("acme.test"))
    assert len(calls) == 2 and len(page.people) == 1


def test_rate_limit_that_never_clears_stops(tmp_path):
    api = _api(tmp_path, lambda request: httpx.Response(429))
    with pytest.raises(ApiAccessError, match="rate limit"):
        asyncio.run(api.search_people("acme.test"))


def test_key_is_not_in_the_settings_repr(tmp_path):
    assert KEY not in repr(Settings(root=tmp_path, api_key=KEY))


def test_each_call_sends_exactly_these_fields_and_only_asks_for_the_work_email(tmp_path):
    sent = []

    def handler(request):
        sent.append((request.url.path, dict(request.url.params), json.loads(request.content)))
        if request.url.path.endswith("/people/match"):
            return _match_reply()
        return _search_reply([FOUNDER])

    api = _api(tmp_path, handler)
    asyncio.run(api.search_people("acme.test", 1))
    asyncio.run(api.search_titles("acme.test", ["CEO"]))
    asyncio.run(api.reveal_email("api:p1", "acme.test"))
    assert sent == [
        (
            "/api/v1/mixed_people/api_search",
            {},
            {"q_organization_domains_list": ["acme.test"], "page": 1, "per_page": 30},
        ),
        (
            "/api/v1/mixed_people/api_search",
            {},
            {
                "q_organization_domains_list": ["acme.test"],
                "page": 1,
                "per_page": 30,
                "person_titles": ["CEO"],
            },
        ),
        (
            "/api/v1/people/match",
            {},
            {
                "id": "p1",
                # Defaults are already false; sent anyway so no extra-credit data is ever asked for.
                "reveal_personal_emails": False,
                "reveal_phone_number": False,
                "run_waterfall_email": False,
                "run_waterfall_phone": False,
            },
        ),
    ]
