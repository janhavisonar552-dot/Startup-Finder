# Apollo API email step: design

## Why
Apollo's Cloudflare check fails inside the app-driven browser ("Security challenge did not
complete: widget error"). The app must not hide automation, so the browser email step cannot
work for this user. Apollo's official API does the same lookups without a browser.

## Goals
- When an Apollo API key is saved, the email step uses the API and never opens Chrome.
- Same rules as the browser step: the ledger never charges a company twice, the per-run credit
  cap holds, one verified email per company, pattern guesses for the rest, same Excel output,
  "attempting" is written before a credit can be spent.
- Clear stop messages for a bad key (401), a plan without API access (403), and long rate limits.

## Non-goals
- Bulk enrichment, phone numbers, personal emails, waterfall enrichment.
- Removing the browser step: with no key the app works exactly as before.

## Approaches
1. **Chosen:** an `ApolloApi` class with the same methods the runner already calls on
   `ApolloBrowser`. The runner swaps it in when a key is set. Ledger, selection, pattern and
   Excel code are reused unchanged.
2. A separate API runner: duplicates the ledger, credit and output logic. Rejected.

## Design
- Search: `POST https://api.apollo.io/api/v1/mixed_people/api_search` (0 credits), header
  `x-api-key`, filters `q_organization_domains_list[]`, `person_titles[]`, `page`, `per_page`.
  Last names come obfuscated, so every person is `masked`; `has_email` marks who can be revealed.
- Reveal: `POST /api/v1/people/match` with the person `id` (1 credit for a work email). Only an
  `email_status` of `verified` is accepted as the verified email; anything else is recorded as
  `unknown` for manual review, like a failed browser reveal.
- Company facts come from the match response's `organization` (no extra credit).
- Selection: in API mode a masked person may be chosen, because the reveal returns the full name.
- 401 and 403 stop the run with a plain message. 429 waits `retry_after_seconds` (capped) and
  retries a few times, then stops.
- Key storage: `apollo_api_key` in app settings, DPAPI-encrypted like the Telegram token, shown to
  the UI only as "set", redacted from logs.
- HTTP: `httpx` (already installed).

## Left to the builder
Exact wording of messages, retry counts, test layout.
