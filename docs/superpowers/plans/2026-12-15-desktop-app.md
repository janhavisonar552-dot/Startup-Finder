# Startup Finder Desktop App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One installable Windows app whose single Start button finds new startups on Wellfound, verifies their websites, finds emails through Apollo, and writes one Excel file.

**Architecture:** A new `app/` package is the desktop shell: a FastAPI server on 127.0.0.1 (one asyncio loop) drives the two existing engines (`startup_agent.jobs.ScanManager` and `apollo_tool.runner.RunManager`) through a `Pipeline`, and a pywebview window shows a vanilla HTML/CSS/JS UI. PyInstaller plus Inno Setup package it. The old Telegram bots, watchdog and autostart are retired at the end.

**Tech Stack:** Python 3.14 (min 3.11), FastAPI, uvicorn, Playwright (installed Edge/Chrome via `channel`), openpyxl, httpx, dnspython, pywebview, PyInstaller, Inno Setup 6.

**Spec:** `docs/superpowers/specs/2026-12-15-desktop-app-design.md`

## Global Constraints

- App name constant `APP_NAME = "Startup Finder"` in `app/__init__.py`; every user-facing name and folder uses it.
- Data folder: `%LOCALAPPDATA%\Startup Finder\` (override with env `STARTUP_FINDER_HOME`, used by tests). Excel default: `Documents\Startup Finder\`.
- Server binds `127.0.0.1` only; every `/api/*` request must carry header `X-App-Token` equal to the per-launch token, else 401.
- Nothing is registered at logon; no tray; closing the window stops runs and browsers and exits the process.
- Never bypass a CAPTCHA, verification or login page: stop and surface it to the user.
- One Apollo credit per company, ever: the Apollo ledger (`apollo_tool.db.Database`) stays the only gate.
- Telegram token stored encrypted with Windows DPAPI; never logged (redact like `startup_agent.app.SecretFilter`).
- New dependencies allowed: `pywebview` (runtime), `pyinstaller` (build). Show the owner name, PyPI link, downloads and last release before installing either. No others.
- Existing engine tests (Apollo 55, Wellfound 252 on 2026-12-15) keep passing, except tests whose every assertion targets code retired in Task 11.
- Commit per task, imperative message, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Run commands from the repo root with the root venv: `.venv\Scripts\python.exe`.

## Review Focus

1. **App launched twice** (double-click twice): the second launch must not open a second server or touch the browser profiles; it exits. Test in Task 9.
2. **A sign-in window is still open when Start is pressed** (both use the same browser profile): Start is refused with "Close the sign-in window first", no crash. Test in Task 5.
3. **Window closed mid-run**: shutdown requests stop on both engines, waits for them, closes both browsers; an interrupted Wellfound scan is offered for resume next launch. Tests in Task 5.
4. **`settings.json` corrupt or hand-edited out of range**: app still opens; bad fields fall back to defaults. Test in Task 1.
5. **Telegram down or wrong token**: notifier errors are logged and never stop or fail a run. Test in Task 7.

---

### Task 0: Root environment

**Files:**
- Create: `requirements.txt` (repo root), `requirements-build.txt`, `pytest.ini`

- [ ] **Step 1:** Write `requirements.txt` as the union of `Apollo/requirements.txt` and `wellfound/requirements.txt` plus `pywebview>=5`; `requirements-build.txt` holds `pyinstaller>=6`. `pytest.ini`: `testpaths = app/tests`.
- [ ] **Step 2:** Show the owner pywebview and pyinstaller details (Global Constraints) and wait for a yes.
- [ ] **Step 3:** `python -m venv .venv` then `.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-build.txt`. Expected: installs without error.
- [ ] **Step 4:** Run both engine suites with the new venv from their folders: `cd Apollo; ..\.venv\Scripts\python.exe -m pytest -q` → `55 passed`; same in `wellfound` → `252 passed`.
- [ ] **Step 5:** Commit `Add a shared environment for the desktop app`.

### Task 1: Settings, paths and secrets

**Files:**
- Create: `app/__init__.py`, `app/paths.py`, `app/settings.py`, `app/secrets.py`, `app/tests/conftest.py`, `app/tests/test_settings.py`

**Interfaces:**
- Produces:
  - `app.paths.AppPaths` (frozen dataclass): `home, settings_file, wellfound_db, apollo_db, wellfound_profile, apollo_profile, logs, imports, runs_file: Path`; `AppPaths.default() -> AppPaths` (reads `STARTUP_FINDER_HOME` else `%LOCALAPPDATA%\Startup Finder`); `ensure() -> None`.
  - `app.settings.SIZE_BUCKETS: list[tuple[str, str, int, int]]` = `(id_suffix, label, min, max)`: `("SIZE_1_10","1-10",1,10)`, `("SIZE_11_50","11-50",11,50)`, `("SIZE_51_200","51-200",51,200)`, `("SIZE_201_500","201-500",201,500)`, `("SIZE_501_1000","501-1000",501,1000)`, `("SIZE_1001_5000","1001-5000",1001,5000)`, `("SIZE_5000_PLUS","5000+",5001,10_000_000)`.
  - `app.settings.AppSettings` (dataclass): `size_from="SIZE_1_10", size_to="SIZE_1_10", new_per_run=25, delay_seconds=2.0, retries=2, retry_incomplete=True, find_emails=True, credits_per_run=10, people_pages=2, browser="msedge" ("msedge"|"chrome"), show_browser=False, telegram_token="", telegram_chat_id="", telegram_notify=True, exports_dir=str(Documents\Startup Finder)`; `validate() -> AppSettings` raises `ValueError` with a user-readable message; `size_ids() -> tuple[str, ...]` (full ids `form-input--companySizes--<suffix>` from `size_from` to `size_to` inclusive); `size_range() -> tuple[int, int]`; `public_dict() -> dict` (token replaced by `"set"`/`""`).
  - `app.settings.load_settings(paths) -> AppSettings`, `save_settings(paths, s) -> None` (validates first; token written via `secrets.protect`).
  - `app.secrets.protect(text: str) -> str` / `unprotect(blob: str) -> str` (DPAPI `CryptProtectData`/`CryptUnprotectData` via ctypes, base64 text).
- Ranges (reuse `ScanSettings` bounds): `new_per_run` 1-200, `delay_seconds` 0.5-60, `retries` 0-5, `credits_per_run` 0-100, `people_pages` 1-5, `size_from` index <= `size_to` index.

- [ ] **Step 1: Write failing tests** in `test_settings.py`: `test_defaults_round_trip` (save then load equals defaults), `test_size_ids_span_buckets` (`size_from="SIZE_1_10", size_to="SIZE_51_200"` → 3 ids, `size_range()==(1,200)`), `test_reversed_size_range_rejected`, `test_out_of_range_new_per_run_rejected` (201 → `ValueError`), `test_corrupt_file_loads_defaults` (file contains `{not json` → defaults), `test_bad_field_falls_back` (`{"new_per_run": "abc", "delay_seconds": 3}` → 25 and 3.0), `test_token_encrypted_on_disk` (raw file text does not contain the token; loaded token equals it), `test_public_dict_hides_token`. `conftest.py` sets `STARTUP_FINDER_HOME` to `tmp_path`.
- [ ] **Step 2:** `.venv\Scripts\python.exe -m pytest app/tests/test_settings.py -v` → FAIL (module missing).
- [ ] **Step 3:** Implement the modules above. Unknown keys in the file are ignored; each field is parsed on its own so one bad field never resets the others.
- [ ] **Step 4:** Rerun → PASS.
- [ ] **Step 5:** Commit `Add app settings, data paths and DPAPI secret storage`.

### Task 2: Engine wiring

**Files:**
- Create: `app/engines.py`, `app/tests/test_engines.py`

**Interfaces:**
- Consumes: `AppPaths`, `AppSettings` (Task 1).
- Produces:
  - `app.engines.add_engine_paths() -> None`: puts `Apollo` and `wellfound` on `sys.path` (relative to repo root, or `sys._MEIPASS` when frozen). Idempotent.
  - `app.engines.set_apollo_env(paths, s) -> None`: sets `APOLLO_PROFILE_DIR, APOLLO_DB_PATH, APOLLO_IMPORTS_DIR, APOLLO_UPLOADS_DIR, APOLLO_EXPORTS_DIR, APOLLO_LOGS_DIR` to absolute paths under `paths.home` (exports → `s.exports_dir`), `APOLLO_PEOPLE_PAGES`, `APOLLO_BROWSER=s.browser`. Must run before the first `import apollo_tool` (its `config.py` creates folders at import).
  - `app.engines.apollo_settings(paths, s) -> apollo_tool.config.Settings` built explicitly (not from env), `headless=False`.
  - `app.engines.wellfound_config(paths, s) -> startup_agent.config.Config` built with `Config(...)` directly: `db_path`, `export_dir=s.exports_dir`, `import_dir`, `log_dir`, `browser_profile=paths.wellfound_profile`, `target_size_min/max = s.size_range()`, `enable_wellfound_browser=True`, `startup_auto_scan=False`, `wellfound_size_ids=s.size_ids()`, `browser_channel=s.browser`.

- [ ] **Step 1: Failing tests**: `test_apollo_env_points_into_home` (after `set_apollo_env`, importing `apollo_tool.config` gives `settings.db_path` under `tmp_path`, and nothing is created under the repo's `Apollo/` folder), `test_wellfound_config_follows_settings` (size range and ids and channel copied), `test_add_engine_paths_idempotent`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. `Config` gains two fields in Task 3; write this task's code against them and land Task 3 first if executing in order matters (Task 3 has no dependency on Task 2).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `Wire both engines to app paths and settings`.

### Task 3: Wellfound engine changes

**Files:**
- Modify: `wellfound/startup_agent/config.py` (Config fields), `.../sources/wellfound_browser.py` (collector), `.../jobs.py:599-610` (`_default_collector`) and `.../jobs.py:838-862` (`_plan` discovery loop)
- Test: `wellfound/tests/test_desktop_changes.py`

**Interfaces:**
- Produces:
  - `Config.wellfound_size_ids: tuple[str, ...] = ("form-input--companySizes--SIZE_1_10",)`, `Config.browser_channel: str = ""`.
  - `WellfoundBrowserCollector(..., size_ids: tuple[str, ...] = (SIZE_FILTER_ID,), size_labels: tuple[str, ...] = ("1-10 employees",), channel: str = "")`. `channel` passed to `launch_persistent_context` when non-empty.
  - `discover_profiles(max_profiles, *, on_card=None, skip: Callable[[str], bool] | None = None) -> list[ProfileCard]`; cards whose `profile_url` makes `skip` return True are not returned and do not count towards `max_profiles`; count kept in `self.last_skipped: int`.
  - `_apply_size_filter` checks every id in `size_ids` and unchecks the rest; `_size_filter_active` requires every label in `size_labels` among active filter labels. Error texts say "the selected team-size filter" instead of "1-10".
  - `_plan` passes `skip=lambda url: (c := self.store.company_by_wellfound_url(url)) is not None and c.lead_status == LeadStatus.VERIFIED` and adds `collector.last_skipped` to `duplicates_skipped`.
- Labels: `"<label> employees"` from `SIZE_BUCKETS` (e.g. `"11-50 employees"`). UNVERIFIED for buckets other than 1-10: before finishing, open the live Wellfound filter panel in the signed-in profile and confirm the ids and aria-labels; fix `SIZE_BUCKETS` if they differ.

- [ ] **Step 1: Failing tests** (fake Playwright page objects like the existing ones in `tests/test_smoke.py`): `test_skip_known_does_not_count_towards_limit` (5 cards, 2 known, limit 3 → 3 new cards returned, `last_skipped == 2`), `test_channel_passed_to_launch`, `test_plan_counts_skipped_known` (ScanManager with fake collector → job `duplicates_skipped == 2`, items contain no known URL), `test_multiple_size_ids_checked`.
- [ ] **Step 2:** `cd wellfound; ..\.venv\Scripts\python.exe -m pytest tests/test_desktop_changes.py -v` → FAIL.
- [ ] **Step 3:** Implement. Raise `max_scrolls` default from 25 to 60 so skipping known cards still reaches N.
- [ ] **Step 4:** Run the new tests and the whole Wellfound suite → all PASS.
- [ ] **Step 5:** Commit `Make team size and browser configurable and skip known startups while scrolling`.

### Task 4: Apollo engine browser choice

**Files:**
- Modify: `Apollo/apollo_tool/apollo.py:79-94` (`_chrome_binary`)
- Test: `Apollo/tests/test_browser_choice.py`

**Interfaces:**
- Produces: `_browser_binary() -> str` (rename; keep `_chrome_binary = _browser_binary` only if something else imports it — grep first). Order: `APOLLO_CHROME_PATH` if set; then by `APOLLO_BROWSER` (`msedge` → Edge paths `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`, `C:\Program Files\Microsoft\Edge\Application\msedge.exe`; `chrome` → the existing Chrome list); then the other browser as fallback. Error: "Neither Microsoft Edge nor Google Chrome was found."

- [ ] **Step 1: Failing tests** with `monkeypatch` on `Path.is_file`/`shutil.which`: `test_edge_preferred_when_selected`, `test_falls_back_to_chrome`, `test_none_found_raises_apollo_error`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Whole Apollo suite → PASS.
- [ ] **Step 5:** Commit `Let the Apollo browser use Edge or Chrome`.

### Task 5: Pipeline

**Files:**
- Create: `app/pipeline.py`, `app/runlog.py`, `app/logins.py`, `app/tests/test_pipeline.py`

**Interfaces:**
- Consumes: `ScanManager`, `Store` (Wellfound), `RunManager`, `Database` (Apollo), `DiscoveryService.export_sheet("xlsx", platform="wellfound") -> ExportResult`, `AppSettings`.
- Produces:
  - `app.runlog.RunLog(path)`: `add(entry: dict)`, `update(run_id, **fields)`, `recent(limit=50) -> list[dict]` (JSON lines; keeps the last 500).
  - `app.pipeline.write_email_input(companies: list[Company], ledger: Database, path: Path) -> int`: writes CSV with columns `company_name, website, domain, team_size, niche, wellfound_profile_url, date_scraped, wellfound_company_id` for companies whose ledger status (`ledger.find_company(domain, wfid)`) is missing or not in `{"processed","attempting","unknown"}`; returns rows written. Domain from `apollo_tool.excel_io.normalize_domain(company.website)`; rows without a domain are left out.
  - `app.pipeline.Pipeline(scan, store, discovery, emails, ledger, runlog, paths, get_settings, logins)`:
    - `async start(new_startups: int, find_emails: bool, credits: int) -> dict`
    - `async start_from_file(path: Path, credits: int) -> dict` (Emails + Excel stages only)
    - `async stop()`, `async continue_run()` (after a verification/login stop: resumes the paused scan, or restarts the emails stage with the same input; the ledger prevents double spend), `async shutdown()`
    - `status() -> dict` with keys `run_id, running, stage ("idle"|"discover"|"websites"|"emails"|"excel"|"done"|"stopped"|"error"), scan (ScanManager.snapshot or {}), emails (RunManager.status() or {}), needs_attention ({"site": "wellfound"|"apollo", "message": str} or None), output_path, error, resumable_scan_id`
    - `notify: Callable[[str, dict], Awaitable[None]] | None` (event kinds `started, needs_attention, finished, error`).
  - Stage rules: Discover+Websites = `scan.start(MODE_NEW_RETRY if retry_incomplete else MODE_NEW, settings with max_profiles=new_startups)`, then wait (poll `scan.get_job`, 0.5 s) until terminal; `JOB_PAUSED` → `needs_attention("wellfound", job.note or job.error)`. Emails = `write_email_input(store.verified_companies(), ...)` into `paths.imports/run_<id>.csv`, then `emails.start(path, credits, dry_run=False, hide_browser=not show_browser)`, wait until `not emails.running`; `state.challenge` or `state.login_required` → `needs_attention("apollo", ...)`. Excel = Apollo `state.output_path`, or if emails are off or 0 rows were written, `discovery.export_sheet(...)`.path.
  - `app.logins.LoginHelper`: `async open(site: str)`, `async check(site) -> bool`, `async close(site)`, `busy() -> bool`. Wellfound: `WellfoundBrowserCollector(channel=...)` visible, goto `https://wellfound.com/login`; signed in when the page has no "Log In" nav link (same signal as `wfbot/wellfound.py`). Apollo: `ApolloBrowser` with `hide_window_preference=False`, `ensure_logged_in()` succeeding = signed in.

- [ ] **Step 1: Failing tests** with fake scan/emails/ledger objects: `test_stages_run_in_order`, `test_email_input_skips_ledger_companies` (3 companies, 1 `processed` → 2 rows), `test_email_input_skips_missing_domain`, `test_no_emails_uses_wellfound_export`, `test_paused_scan_sets_needs_attention_and_continue_resumes`, `test_apollo_challenge_sets_needs_attention`, `test_start_refused_while_running` (`ValueError("A run is already active")`), `test_start_refused_while_login_open` (message "Close the sign-in window first"), `test_shutdown_stops_both_engines_and_closes_browsers`, `test_notify_failure_does_not_fail_run`, `test_interrupted_scan_reported_as_resumable` (uses `scan.recover()`).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `Add the run pipeline that chains discovery, websites, emails and Excel`.

### Task 6: Local API server

**Files:**
- Create: `app/server.py`, `app/tests/test_server.py`

**Interfaces:**
- Consumes: Pipeline, LoginHelper, RunLog, settings functions, Notifier (Task 7, optional at construction).
- Produces: `app.server.build_app(ctx: AppContext, token: str) -> FastAPI`; `AppContext` dataclass holds `paths, pipeline, logins, runlog, store, ledger, notifier`.
- Endpoints (all under the token check; static UI at `/` and `/ui/*` is exempt; no CORS middleware):

| Method | Path | Body / query | Notes |
|---|---|---|---|
| GET | /api/status | | `pipeline.status()` + `setup` (signed-in flags saved in settings meta) |
| POST | /api/run | `{new_startups, find_emails, credits}` | 409 if running/login open |
| POST | /api/run/file | multipart file (≤25 MB, .xlsx/.xlsm/.csv/.json, reuse Apollo `_safe_filename` rules) + `credits` | |
| POST | /api/stop, /api/continue | | |
| GET/PUT | /api/settings | AppSettings fields | PUT 409 while running, 400 with the `ValueError` text |
| GET | /api/startups | `q`, `offset`, `limit` (max 200) | from `store.list_companies` |
| GET | /api/runs | | `runlog.recent()` |
| POST | /api/open | `{run_id, what: "file"|"folder"}` | path must resolve inside `exports_dir`; `os.startfile` |
| POST | /api/login/{site}/open, /check, /close | site ∈ wellfound, apollo | 409 while running |
| POST | /api/telegram/test, /api/telegram/detect | `{token}` | |
| POST | /api/reset-company | `{domain, confirm}` | same rules as Apollo `web.py` reset |

- [ ] **Step 1: Failing tests** (TestClient, fake pipeline): `test_missing_token_is_401`, `test_wrong_token_is_401`, `test_status_ok_with_token`, `test_settings_put_validation_error_is_400`, `test_settings_put_while_running_is_409`, `test_open_outside_exports_is_400`, `test_startups_limit_capped_at_200`, `test_upload_rejects_wrong_extension`, `test_reset_requires_confirm`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `Add the token-protected local API`.

### Task 7: Optional Telegram

**Files:**
- Create: `app/telegram.py`, `app/tests/test_telegram.py`

**Interfaces:**
- Produces: `TelegramClient(token, transport=None)` with `get_me()`, `get_updates(offset, timeout)`, `send_message(chat_id, text)`, `send_document(chat_id, path, caption)` (httpx, 20 s timeout); `async detect_chat_id(client, wait_seconds=60) -> str` (first private chat that sent `/start`); `Notifier(get_settings, pipeline)`: `async notify(kind, status)` (no-op when token/chat empty or notifications off; catches and logs every error), `async run()` polling loop answering `/status`, `/stop`, `/run` only from the configured chat id, `async stop()`. Messages are short plain text without emoji; `finished` sends the Excel file.

- [ ] **Step 1: Failing tests** with `httpx.MockTransport`: `test_other_chat_ignored`, `test_status_command_replies`, `test_detect_chat_id_reads_start`, `test_notify_swallows_network_error` (logged, no raise), `test_token_never_in_log` (caplog has no token text).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement; wire `pipeline.notify = notifier.notify`. **Step 4:** PASS.
- [ ] **Step 5:** Commit `Add optional Telegram notifications and commands`.

### Task 8: User interface

**Files:**
- Create: `app/ui/index.html`, `app/ui/app.css`, `app/ui/app.js`, `app/ui/icon.svg`

- [ ] **Step 1:** Invoke `impeccable` and `frontend-design:frontend-design`; settle the visual direction from the spec: calm desktop tool, left nav (Home, Startups, Runs, Settings), Segoe UI Variable, one accent colour, light/dark via `prefers-color-scheme`, no gradients, no emoji icons, inline SVG icons.
- [ ] **Step 2:** Build the screens from the spec's sketches: first-run checklist (shown while `setup` incomplete and not dismissed), Home (inputs, Start, 4-stage stepper, current company, short log, attention banner with "Show browser"/"Continue", result actions), Startups (search, paged table, Export all), Runs, Settings (groups from the spec table, Save with inline validation errors, Telegram Test + "Detect chat" flow). `app.js` reads the token from `location.hash` and sends `X-App-Token`; polls `/api/status` every 1 s while running, every 5 s idle. Every button disables while its request is pending; every request failure shows the server's message.
- [ ] **Step 3:** Run `mcp__21st__check` on the three files and fix what applies.
- [ ] **Step 4:** Verify in the built-in browser against a dev server (`python -m app --no-window`, Task 9) at 960×640 and 1440×900: every screen renders, Settings save round-trips, a fake-engine run (env `STARTUP_FINDER_FAKE_ENGINES=1`, implemented in Task 9) walks all stages. Screenshot each screen.
- [ ] **Step 5:** Commit `Add the desktop interface`.

### Task 9: Desktop shell

**Files:**
- Create: `app/main.py`, `app/__main__.py`, `app/fakes.py`, `app/tests/test_main.py`

**Interfaces:**
- Produces: `single_instance() -> object | None` (Windows mutex `Local\StartupFinder`, same pattern as `Apollo/telegram_bot.py:acquire_mutex`); `free_port() -> int`; `main(argv=None) -> int`. Flags: `--no-window` (server only, prints URL with token, for development), env `STARTUP_FINDER_FAKE_ENGINES=1` swaps in `app/fakes.py` engines that simulate stages in a few seconds and never open a browser.
- Order in `main`: single instance (second launch exits 0) → `AppPaths.default().ensure()` → logging (rotating file in `paths.logs`, token redacted) → `set_apollo_env` → `add_engine_paths` → build engines + pipeline + notifier → `uvicorn.Server` in a thread, wait for `/api/status` → `webview.create_window(APP_NAME, f"http://127.0.0.1:{port}/#{token}", width=1180, height=780, min_size=(960, 640))`; `closing` handler: if running, `create_confirmation_dialog("Stop the run and quit?")`, False cancels; `closed` → `pipeline.shutdown()`, `notifier.stop()`, server exit.

- [ ] **Step 1: Failing tests**: `test_second_instance_gets_none`, `test_free_port_is_bindable`, `test_fake_engines_run_completes` (full pipeline with fakes reaches `done`).
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS, then manual: `.venv\Scripts\python.exe -m app` opens the window; close mid fake-run asks to confirm; Task Manager shows no leftover python, msedge or chrome process from the app.
- [ ] **Step 5:** Commit `Add the desktop window and app lifecycle`.

### Task 10: Packaging

**Files:**
- Create: `packaging/startup_finder.spec`, `packaging/installer.iss`, `packaging/build.ps1`, `app/ui/icon.ico`

- [ ] **Step 1:** Spec: onedir, `console=False`, name `StartupFinder`, entry `app/__main__.py`, `pathex` both engine folders, `datas` `app/ui`, hidden imports for `uvicorn` loops/protocols and `webview.platforms.edgechromium`, Playwright driver collected (`collect_data_files("playwright")`). Do not bundle Playwright browsers.
- [ ] **Step 2:** `installer.iss`: per-user install to `{localappdata}\Programs\Startup Finder`, Start menu shortcut, optional desktop shortcut task, no Run/startup entry, uninstall leaves the data folder (say so in the finish page).
- [ ] **Step 3:** `build.ps1`: runs the app tests, PyInstaller, then `ISCC.exe` if found (else prints where to install Inno Setup). Output `dist\StartupFinder-Setup.exe`.
- [ ] **Step 4:** Verify: run `build.ps1`; launch `dist\StartupFinder\StartupFinder.exe` with fake engines → window opens, fake run completes; confirm `playwright\driver` exists in the build.
- [ ] **Step 5:** Commit `Add the Windows build and installer`.

### Task 11: Retire the old entry points

**Files:**
- Delete: `Apollo/telegram_bot.py`, `Apollo/tests/test_telegram_bot.py`, `Apollo/desktop_window.py`, `Apollo/run_ui.py`, `Apollo/Start Apollo Tool.cmd`, `Apollo/apollo_tool/web.py`, `Apollo/apollo_tool/templates/`, `Apollo/apollo_tool/static/`, `Apollo/recon/`, `wellfound/startup_agent/telegram.py`, `.../startup_agent/app.py`, `.../run.py`, `.../watchdog.py`, `.../tests/test_watchdog.py`, `.../run_bot.cmd`, `.../setup.ps1`, `.../setup_wizard.py`, `.../setup_discovery.py`, `.../startup_agent/setup_wizard.py`, `.../deploy/`, `.../wfbot/`, `.../docs/legacy_*`
- Modify: `wellfound/tests/test_scan_control.py`, `test_smoke.py`, `test_startup_agent.py` (remove only tests that exercise the deleted Telegram/app modules; rewrite against `ScanManager` any test that also asserts engine behaviour), `README.md`, sub-project READMEs, `.gitignore` (add `dist/`, `build/` already present; add `.venv/` at root)

- [ ] **Step 1:** Before deleting, record test counts per file, and grep every remaining module for imports of the files above (`startup_agent/cli.py` included).
- [ ] **Step 2:** Delete and fix imports. For each removed test, note its name and why in the commit body.
- [ ] **Step 3:** Run all suites: `app/tests`, Apollo, Wellfound → PASS; `python -c "import startup_agent.cli"` from the Wellfound folder → no error.
- [ ] **Step 4:** Rewrite root `README.md` for the app (what it does, install, first run, settings, data folder, known limitations, building from source).
- [ ] **Step 5:** Commit `Retire the Telegram bots, watchdog and old launchers`.

### Task 12: Real-world smoke run

- [ ] **Step 1:** Owner installs `StartupFinder-Setup.exe` on their machine, completes first-run sign-in for Wellfound and Apollo.
- [ ] **Step 2:** Settings: new startups 3, credits 1. Start. Expected: 3 new startups, websites checked, at most 1 credit used, Excel opens with the employees sheet first.
- [ ] **Step 3:** Start again with the same settings. Expected: none of the first 3 startups appear; no credit spent on them.
- [ ] **Step 4:** Close the window mid-run, reopen: the interrupted scan is offered for resume.
- [ ] **Step 5:** Record results in the plan; anything failing goes back through superpowers:systematic-debugging.
