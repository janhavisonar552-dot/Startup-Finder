# Wellfound discovery engine

This folder is the discovery step of the Startup Finder desktop app. The app (see the
root `README.md`) starts its scans, shows their progress and keeps its settings; there is
no separate bot or launcher any more.

## What it does

A scan walks Wellfound in your own signed-in Edge or Chrome window, filtered to the team
sizes chosen in the app's Settings (1 to 10 by default). Startups already in the database
are skipped before they are opened, so a startup is processed once. Each new profile's
website is then verified, and the results go into the SQLite store and the exports.

Scans are checkpointed. If Wellfound shows a security check the scan pauses, the app asks
you to clear it in the browser window, and Continue resumes from the checkpoint. Nothing is
bypassed.

## Package layout

- `startup_agent/jobs.py` runs scan jobs (start, pause, resume, stop, retry incomplete).
- `startup_agent/sources/wellfound_browser.py` reads Wellfound in the browser.
- `startup_agent/verify.py` checks company websites.
- `startup_agent/store.py` is the SQLite store; `export.py` writes the sheets.
- `startup_agent/discovery.py` ties the store, verifier and exports together.
- `startup_agent/cli.py` has command-line tools for import, export, stats and the public
  role-page scraper (`python -m startup_agent --help`).

`ARCHITECTURE.md` has the pipeline, schema and export formats in detail.

## Tests

```powershell
.venv\Scripts\python -m pytest wellfound/tests
```
