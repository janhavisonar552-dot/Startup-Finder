# Apollo email engine

This folder is the email step of the Startup Finder desktop app. It is no longer run on
its own: the app (see the root `README.md`) starts it, passes it the companies from the
discovery step, and shows its progress.

## What it does

For each company it opens the company in Apollo through your own signed-in Edge or
Chrome window, picks the best contact, and spends at most one credit to reveal a verified
email. From that email it works out the team's address pattern, guesses the rest of the
team's emails and MX-checks the domain. The result is written to the run's Excel file.

The credit ledger (SQLite) records every company it has looked up. A company that is
already in the ledger is never charged again, and every run has a hard credit cap.

If Apollo shows a "Verify you are human" box, the Chrome window comes up and the run waits
(up to 15 minutes) for you to tick it, then carries on by itself. If Apollo asks you to sign
in, the run pauses until you do and press Continue. If Apollo's check fails on its own
("Security challenge did not complete: widget error"), there is nothing to tick: the run stops
at once and says so. Nothing is bypassed.

With an Apollo API key saved in the app's Settings, the email step uses Apollo's official API
instead and never opens Chrome. Per company it makes free People API Search calls
(`mixed_people/api_search`: `q_organization_domains_list`, `page`, `per_page`, and
`person_titles` for the title search), then one People Enrichment call (`people/match`: the
person `id`, with `reveal_personal_emails`, `reveal_phone_number`, `run_waterfall_email` and
`run_waterfall_phone` all `false`). That asks for the work email only, which costs 1 credit. Only
an email Apollo marks `verified` is saved as verified; anything else is set aside for review.

## Package layout

- `apollo_tool/apollo.py` drives the browser (Edge or Chrome, persistent profile).
- `apollo_tool/runner.py` runs one input file and keeps the credit ledger honest.
- `apollo_tool/db.py` is the ledger.
- `apollo_tool/patterns.py` and `email_check.py` guess and check team emails.
- `apollo_tool/excel_input.py` reads input lists; `apollo_tool/excel_output.py` writes the workbook.
- `apollo_tool/config.py` holds settings; the app sets them through `APOLLO_*`
  environment variables.

## Tests

```powershell
.venv\Scripts\python -m pytest Apollo/tests
```
