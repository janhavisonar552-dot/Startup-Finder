# Apollo API Email Step Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Find emails through Apollo's official API when the user has saved an API key.

**Architecture:** `ApolloApi` mirrors the `ApolloBrowser` methods the runner uses; `RunManager` picks it at run start when `settings.api_key` is set. App settings store the key with DPAPI.

**Tech Stack:** Python 3, httpx, pytest, FastAPI app, vanilla JS UI.

**Spec:** docs/superpowers/specs/2026-12-16-apollo-api-design.md

## Global Constraints
- No new dependency. No `# noqa`, no weakened tests. No AI trailers in commits.
- The key is never logged, never returned to the UI (only "set"), never in `repr`.
- Never spend a credit without `begin_attempt` first; never reveal a company already in the ledger.

## Review Focus
- 429 with no `retry_after_seconds` must still wait and stop after a few tries.
- `people/match` with no email or a non-verified status must not be saved as verified.
- Key switched on/off between runs: the runner must pick the right engine each run.
- Network error (httpx) must not count as a credit spent.
- Empty search result (`people: []`) must end as no_candidate with 0 credits.

---

### Task 1: ApolloApi client
**Files:** Create `Apollo/apollo_tool/apollo_api.py`; Test `Apollo/tests/test_apollo_api.py`.
**Produces:** `ApolloApi(settings, transport=None)` with `start/close/ensure_logged_in/show_window/goto` (no-ops), `is_open` True, `window_hidden` True, `hide_window_preference`, `challenge_visible() -> False`, `search_people(domain, page_num) -> PeoplePage`, `search_titles(domain, titles) -> PeoplePage`, `org_facts(org_id) -> CompanyFacts()`, `reveal_email(href, domain, before_click_cb) -> RevealResult`, `person_facts() -> CompanyFacts`; `ApiAccessError(ApolloError)`.
- [ ] Tests with `httpx.MockTransport`: search maps id/first_name/last_name_obfuscated/title/has_email to masked `Person` (`href="api:<id>"`, reason `api-has-email` or `unavailable`), `total_text` contains `of <total_entries>`, key sent as `x-api-key`; reveal calls `before_click_cb` before `people/match`, returns verified email + full name; non-verified status raises `RevealCaptureError`; 401/403 raise `ApiAccessError`; 429 waits then retries, gives up with `ApiAccessError`; `person_facts` reads organization.
- [ ] Run, watch fail, implement, run green, commit.

### Task 2: Selection accepts masked people in API mode
**Files:** `Apollo/apollo_tool/selection.py` (`select_candidate(people, masked_ok=False)`), test in `Apollo/tests/`.
- [ ] Test: all-masked API people with `masked_ok=True` picks the founder; default still returns None. Fail, implement, pass, commit.

### Task 3: Runner uses the API when a key is set
**Files:** `Apollo/apollo_tool/config.py` (`api_key: str = field(default="", repr=False)`), `Apollo/apollo_tool/runner.py`, `Apollo/tests/test_run_manager.py`.
- [ ] Tests: with a key and a fake transport, a run reveals one email, ledger `processed`, credits 1, no Chrome; 401 stops the run with the plain message and marks nothing as processed. Fail, implement (swap engine at run start, `masked_ok`, catch `ApiAccessError` as a stop), pass, commit.

### Task 4: App settings, UI, logs
**Files:** `app/settings.py`, `app/server.py`, `app/engines.py`, `app/main.py`, `app/ui/index.html`, `app/ui/app.js`, `app/tests/`.
- [ ] Tests: key saved encrypted (not in plain JSON), API returns "set", posting "set" keeps it, `apollo_settings` passes it, logs redact it. Fail, implement, pass. UI field next to the Telegram token. Commit.

### Task 5: Checks and build
- [ ] ruff, format, pyright, 3 suites, pip-audit, gitleaks; build exe (into scratch if the user's app is open); README line.
