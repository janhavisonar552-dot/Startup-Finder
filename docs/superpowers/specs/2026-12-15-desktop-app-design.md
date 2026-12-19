# Desktop app: one app for startups and emails

Status: approved by owner, 2026-12-15

## Why

Today the repo is two tools (Wellfound startup discovery and the Apollo email
finder), each driven by its own Telegram bot, each started automatically at
Windows logon, each needing Python, a venv and a hand-written `.env`. The owner
runs them from a phone against a laptop.

The goal is one installable Windows app that anyone can download, open, and use
with their own accounts: find small startups, get their website, get a contact
email and the team's emails, and get one Excel file. No terminal, no second
tool, no file shuffling, nothing running when the app is closed.

## Goals

- One window, one flow: **Start** finds new startups, verifies websites, finds
  emails, writes one Excel file.
- Never process the same startup twice, and never spend an Apollo credit twice
  on the same company.
- Every value that is personal today (team size 1-10, per-run limits, delays,
  browser, Telegram) is editable in Settings by the user.
- Telegram is optional: paste token, press Test, the chat id is detected, Save.
- Ships as an installer (`Setup.exe`). The user does not install Python.
- Runs only while the window is open. Closing the window stops everything.
- Feels like a calm, finished desktop tool, not an AI-generated web page.

## Non-goals (v1)

- Apollo API or any paid API. The app keeps using the user's own Apollo login
  in a browser window, as today. No API key is asked for.
- A cloud server, accounts, or sync. Everything lives on the user's machine.
- macOS or Linux builds.
- Auto-update and code signing (both listed under Known limitations).
- Scheduled or daily runs (they need the app to run in the background).

## Anti-goals (would be a failure even if it works)

- Spending an Apollo credit on a company that was already processed.
- Anything starting at Windows logon, or a process left running after the
  window closes.
- Getting past a CAPTCHA, verification page or login wall automatically. The
  app stops and asks the user, as both tools do today.
- Secrets in plain-text files.

## What the user sees

### First run: setup checklist

```
Welcome
  1. Sign in to Wellfound        [Open browser]  ✓ Signed in
  2. Sign in to Apollo           [Open browser]  ✓ Signed in
  3. Telegram (optional)         [Set up]        Skipped
  A short notice: uses your own accounts; you are responsible for the
  sites' terms; the app never bypasses a security check.
                                              [Continue]
```

"Open browser" opens that site's persistent browser profile. The user signs
in, comes back, presses "I'm signed in"; the app checks the page and marks the
step. Steps 1-2 can be skipped and redone later from Settings.

### Home (the one flow)

```
┌──────────┬───────────────────────────────────────────────────────┐
│ Home     │  Find new startups                                    │
│ Startups │  How many new startups   [ 25 ]                       │
│ Runs     │  Find emails too          [x]   up to [ 10 ] credits  │
│          │                                    [ Start ]          │
│          │                                                       │
│          │  Discover ●──── Websites ○──── Emails ○──── Excel ○   │
│          │  14 of 25 startups · 3 already known, skipped         │
│          │  Now: Acme Labs  · acme.io                            │
│          │  ...short live log...                                 │
│ Settings │  [ Pause ] [ Stop ]                                   │
└──────────┴───────────────────────────────────────────────────────┘
```

- One Start button runs all stages in order.
- When a site shows a verification or login page, a banner appears:
  "Wellfound wants you to verify. [Show browser]", then "[Continue]". The run
  resumes where it stopped.
- At the end: "[Open Excel]  [Show in folder]" plus counts (startups, websites
  verified, emails verified, emails guessed, credits used).
- "Use my own list" (small link): upload an `.xlsx/.csv/.json` company list and
  run only the Emails and Excel stages on it (the Apollo tool's current input).

### Startups

A table of every startup ever found: name, website, team size, website status,
email status, date. Search box, "Export all" button.

### Runs

Past runs with their counts and an "Open Excel" button each.

### Settings

| Group | Settings (default) |
|---|---|
| Search | Team size from/to, using Wellfound's size buckets (1-10 to 1-10); new startups per run (25); delay between pages in seconds (2); retries per page (2); retry incomplete startups first (on) |
| Emails | Find emails (on); max credits per run (10); people pages read per company (2) |
| Browser | Edge or Chrome (Edge); show the browser window while running (off) |
| Telegram | Bot token; chat id (auto-detected); notifications (on); [Test] |
| Data | Where Excel files are saved (Documents\Startup Finder); open data folder; "Reset a company" (existing Apollo recovery tool, with typed confirmation) |

Settings are validated on Save (the existing `ScanSettings.validate` ranges are
reused) and take effect on the next run. Settings are locked while a run is
active.

## How it works

### Stages of one run

1. **Discover**: the Wellfound collector opens the signed-in `/jobs` search,
   applies the team-size filter from Settings, and reads company cards. Cards
   for startups already in the database are skipped *while scrolling*, so the
   run keeps going until it has N new ones (today duplicates count towards N,
   so a run can return nothing new). If retry-incomplete is on, half the budget
   goes to earlier startups whose website was missing, as today.
2. **Websites**: each startup profile is opened and the website read and
   checked, using the existing checkpointed `ScanManager`. Pause, stop, crash
   and restart keep their progress, as today.
3. **Emails**: every startup with a verified website that is not yet in the
   Apollo ledger (this run's and earlier runs') is written to an input file and
   handed to the existing Apollo `RunManager`, with the credit cap from
   Settings. The ledger is what guarantees one credit per company, ever.
4. **Excel**: the Apollo workbook writer produces the final file
   (employees sheet first, then All data, team_emails, Run summary), saved in
   the exports folder. If emails are off, the Wellfound sheet export is used.

### Components

```
app/                         new: the desktop shell
  main.py        entry point: single-instance lock, start the local server on
                 a free 127.0.0.1 port in a thread, open the window, shut down
                 runs and browsers when the window closes
  server.py      FastAPI: serves the UI and /api/* (run, status, settings,
                 startups, runs, telegram test, login checks)
  pipeline.py    runs the four stages, owns the run state the UI polls
  settings.py    load/validate/save settings.json; turns settings into the
                 config objects both engines take
  secrets.py     Windows DPAPI encrypt/decrypt for the Telegram token
  telegram.py    optional notifier + /status /stop /run, only while app open
  ui/            index.html, app.css, app.js (no build step, no framework)
  tests/
Apollo/apollo_tool/                  reused engine (RunManager, db, excel_io)
wellfound/startup_agent/   reused engine (ScanManager, Store,
                                             WellfoundBrowserCollector)
packaging/       PyInstaller spec, Inno Setup script, build.ps1
```

Both engines run on the server's single asyncio event loop. The window is
pywebview (Edge WebView2, already on Windows 10/11) pointed at the local
server. The server binds to 127.0.0.1 only and every request must carry a
random per-launch token that the window receives at start, so other local
programs and web pages cannot drive the app.

### Data on disk

`%LOCALAPPDATA%\Startup Finder\`: `settings.json`, `data\startups.db`,
`data\apollo.db`, `profiles\wellfound\`, `profiles\apollo\`, `logs\`.
Excel files: `Documents\Startup Finder\` by default (changeable).

Both engines read paths from environment variables and module-level defaults
today. The app sets those variables to absolute paths under the data folder
before importing the engines, and builds the engines' config objects from
`settings.json`, so the engines need no `.env` file.

### Changes to the reused engines

- Wellfound collector: take the size buckets from settings instead of the
  hard-coded `SIZE_1_10` filter id; take `channel` (`msedge` or `chrome`) so it
  drives the installed browser and no Playwright Chromium download is needed;
  skip known profiles during discovery.
- Apollo browser: find Edge as well as Chrome.
- Both: no other behaviour change. The existing tests must keep passing.

### Telegram (optional)

Paste the token, press Test (calls `getMe`), then "Send /start to your bot":
the app reads `getUpdates` and fills the chat id. Only that chat id is obeyed.
It sends: run started, needs verification, finished (with the Excel file),
error. Commands: `/status`, `/stop`, `/run`. It runs only while the app is open.

### Closing the app

Closing the window while a run is active asks "Stop the run and quit?". On
quit: stop the run (checkpoints are kept), close both browsers, stop Telegram,
exit. Nothing is registered at logon. There is no tray icon.

## Retired

Removed once the app works end to end: both Telegram bots
(`Apollo/telegram_bot.py`, `startup_agent/telegram.py`, `startup_agent/app.py`,
`run.py`), the watchdog and Task Scheduler setup, `deploy/` (Docker, VPS,
systemd), `run_bot.cmd`, `setup*.py/ps1`, `Start Apollo Tool.cmd`,
`Apollo/desktop_window.py`, Apollo's old local UI (`web.py`, templates,
static), the legacy auto-apply bot `wfbot/`, and `Apollo/recon/`. Tests that
only cover removed code go with it; tests of the reused engines stay. Git
history keeps all of it.

## Approaches considered

| Approach | Trade-off | Verdict |
|---|---|---|
| **Python engines + pywebview window + PyInstaller installer** | Keeps all tested engine code; small new code; WebView2 is already on Windows | **Chosen** |
| Electron or Tauri with a new UI talking to a Python sidecar | Two runtimes, larger installer, more moving parts | Rejected: more to build and ship for no user gain |
| Rewrite everything in one new stack | Throws away ~300 passing tests and hard-won scraping logic | Rejected |

## New dependencies

- `pywebview` (runtime): the native window. Uses Edge WebView2.
- `pyinstaller` (build only): makes the app folder with `StartupFinder.exe`.
- Inno Setup (build machine tool, not a Python package): makes `Setup.exe`.

Name, link, downloads and last release of each are shown to the owner before
installing.

## Testing

- Unit: settings validation and size-bucket mapping, DPAPI round trip,
  skip-known-during-discovery, pipeline stage order and stop/resume with fake
  engines, "emails stage only picks companies not in the ledger", Telegram
  ignores other chat ids (mocked HTTP), API token check rejects requests
  without it.
- API: FastAPI TestClient over the endpoints.
- Existing suites (Apollo 55, Wellfound 252, all passing on 2026-12-15) stay
  green.
- Manual smoke checklist on a clean Windows user account: install, first-run
  setup, one small run (3 startups, 1 credit), close mid-run, reopen, uninstall.

## Known limitations

- Unsigned installer: Windows SmartScreen shows "unknown publisher" until a
  code-signing certificate is bought.
- Wellfound and Apollo change their pages; selectors will need updates over
  time.
- Wellfound and Apollo terms do not allow automated collection. Each user
  uses their own account at their own risk; the app says so on first run.
- Wellfound size-bucket ids other than `SIZE_1_10` are not verified yet; the
  builder must read them from the live filter panel.

## Calls made by the builder (owner can override)

- App name "Startup Finder" (placeholder, one constant to change).
- Excel files saved to `Documents\Startup Finder`.
- Telegram token encrypted with Windows DPAPI instead of a new keyring package.
- Old code is deleted at the end rather than kept in an `old/` folder.
- UI: light and dark following Windows, Segoe UI, one accent colour, no
  gradients or emoji icons; built with the `impeccable` and
  `frontend-design` skills.
