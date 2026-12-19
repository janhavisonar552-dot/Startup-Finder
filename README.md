<div align="center">

# Startup Finder

**Find small startups on Wellfound, verify their websites, and collect contact emails in Excel.**

[![Latest release](https://img.shields.io/github/v/release/AtulSharmx/Internship-Automation?style=flat&color=287C78&label=release)](https://github.com/AtulSharmx/Internship-Automation/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-287C78?style=flat)](LICENSE)

[Video Guide](#video-guide) · [Quick Start](#quick-start) · [What It Does](#what-it-does) · [Screenshots](#screenshots) · [How to Use](#how-to-use) · [Troubleshooting](#troubleshooting) · [License](#license)

</div>

---

## Video Guide

Watch the complete first-time setup and end-to-end walkthrough on YouTube — from launching `StartupFinder.exe` and signing in to Wellfound and Apollo, to running discovery and opening your Excel results.

<div align="center">

[![Watch Full Setup Guide of Startup Finder on YouTube](https://i.ytimg.com/vi/0XhoUK0yf1I/maxresdefault.jpg)](https://youtu.be/0XhoUK0yf1I)

**[Watch Full Setup Guide on YouTube (FULL SETUP GUIDE OF INTERNSHIP AUTOMATION)](https://youtu.be/0XhoUK0yf1I)**

</div>

<details>
<summary>Repository demo clip (69.7s MP4, 2.5 MB)</summary>

<div align="center">

<!-- media:videos:start -->
[![Watch product walkthrough — Startup Finder Demo](docs/media/videos/poster.jpg)](docs/media/videos/startup-finder-demo.mp4)

[Watch product walkthrough](docs/media/videos/startup-finder-demo.mp4) — Startup Finder Demo (MP4, 2.5 MB)
<!-- media:videos:end -->

</div>

> GitHub does not play repository `.mp4` files inline. Click the thumbnail or **Watch product walkthrough** above to open the video file.

</details>

---

## Quick Start

Needs **Windows 10 or 11 (64-bit)** and **Microsoft Edge or Google Chrome**. Pick one option, copy the single command, and paste it into **PowerShell**:

### Option 1: Download & open the Windows app (no Python needed)

Downloads the `v1.0.0` portable release (`StartupFinder-1.0.0-windows.zip`), extracts it, enters `StartupFinder\`, and launches `StartupFinder.exe`:

```powershell
$ProgressPreference = 'SilentlyContinue'; Invoke-WebRequest -Uri "https://github.com/AtulSharmx/Internship-Automation/releases/download/v1.0.0/StartupFinder-1.0.0-windows.zip" -OutFile "StartupFinder-1.0.0-windows.zip"; Expand-Archive .\StartupFinder-1.0.0-windows.zip -DestinationPath . -Force; Set-Location .\StartupFinder; .\StartupFinder.exe
```

- **First launch warning:** `StartupFinder.exe` is not code-signed, so Windows SmartScreen may pop up. Click **More info** -> **Run anyway**.
- **Keep `_internal\` next to `StartupFinder.exe`:** Both live inside the extracted `StartupFinder\` folder.
- **No installer is published in `v1.0.0`:** Only the portable ZIP (`67,690,846` bytes, SHA-256 `5abba70608f0c2807bb4e235ebaf145f6666eea2a61697e6210b67c2e71859bb`) is published. You can verify the hash with `Get-FileHash .\StartupFinder-1.0.0-windows.zip -Algorithm SHA256`.

### Option 2: Clone, set up & run from source (1 command)

Requires **Git** and **Python 3.14** (if missing, run `winget install Python.Python.3.14 Git.Git` first). This clones the repo, enters it, creates `.venv`, installs locked dependencies, and opens the app:

```powershell
git clone https://github.com/AtulSharmx/Internship-Automation.git; Set-Location Internship-Automation; py -3.14 -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt -c requirements-lock.txt; .\.venv\Scripts\python.exe -m app
```

<details>
<summary>Option 3: Clone & build your own standalone EXE or installer locally (1 command)</summary>

This clones the repo, installs runtime + build dependencies, runs `packaging\build.ps1` (pytest + PyInstaller), and launches the locally built EXE at `dist\StartupFinder\StartupFinder.exe`:

```powershell
git clone https://github.com/AtulSharmx/Internship-Automation.git; Set-Location Internship-Automation; py -3.14 -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-build.txt -c requirements-lock.txt; powershell -ExecutionPolicy Bypass -File packaging\build.ps1; .\dist\StartupFinder\StartupFinder.exe
```

If [Inno Setup 6](https://jrsoftware.org/isdl.php) (`ISCC.exe`) is installed, `packaging\build.ps1` also creates a per-user installer at `dist\StartupFinder-Setup.exe` (installs to `%LOCALAPPDATA%\Programs\Startup Finder` without an admin prompt).

| Package | Location |
|---|---|
| Released portable ZIP (`v1.0.0`) | `StartupFinder\StartupFinder.exe` + `_internal\` |
| Locally built PyInstaller EXE | `dist\StartupFinder\StartupFinder.exe` + `_internal\` |
| Locally built Inno Setup 6 installer | `dist\StartupFinder-Setup.exe` |

</details>

---

## What it does

```mermaid
flowchart LR
    A[Wellfound profile] --> B[Find new startups]
    B --> C[Check official websites]
    C --> D{Find emails?}
    D -- yes --> E[Apollo browser or API]
    E --> F[Guess team emails + MX check]
    D -- no --> G[Compact Wellfound sheet]
    F --> H[Full Apollo Excel workbook]
```

- **Finds small startups on Wellfound:** Searches your selected team-size range (`1-10` by default) and skips startups already verified in earlier runs.
- **Checks every website:** Confirms each company's published website responds with real HTML on the same domain (or subdomain) before sending anything to Apollo.
- **Finds one verified email per company in Apollo:** Works either in your own Edge/Chrome window or via Apollo's official API (`api.apollo.io/api/v1`) when you save an API key.
- **Guesses teammate emails:** Learns the email format from the verified address, applies it to teammates, checks syntax and DNS MX records, and marks every guess clearly.
- **Never charges twice automatically:** Writes every lookup to a SQLite credit ledger (`apollo.db`) before clicking **Access email** or calling `/people/match`.
- **Writes ready-to-use Excel files:** Produces a colour-coded 4-sheet workbook (or a compact 4-column Wellfound sheet when emails are skipped).

---

## Screenshots

Captured using the app's built-in demo data (`STARTUP_FINDER_FAKE_ENGINES=1`, with example `*.example` domains).

<!-- media:screenshots:start -->
![Home screenshot: a finished run and what it found](docs/media/screenshots/home.png)

*Home: a finished run and what it found*

![Run details screenshot: what one run found and what it spent](docs/media/screenshots/run-details.png)

*Run details: what one run found and what it spent*

![Settings screenshot: search, email, browser and notification options](docs/media/screenshots/settings.png)

*Settings: search, email, browser and notification options*

![Startups screenshot: every startup found, with its website check](docs/media/screenshots/startups.png)

*Startups: every startup found, with its website check*

*The screenshots in this repository use the app's built-in demo data; the company names and domains are made up.*
<!-- media:screenshots:end -->

---

## How to Use

### 1. First-time setup (sign in once)
1. On **Set up Startup Finder**, click **Open Wellfound**, sign in inside the browser window, then click **I have signed in**.
2. Click **Open Apollo**, sign in, and click **I have signed in** (skip Apollo if you plan to use an API key in Settings).
3. Close any sign-in window (clicking **I have signed in** or **Cancel** closes it automatically) and click **Continue to Startup Finder**.

Your logins stay saved in Startup Finder's own Edge/Chrome profiles under `%LOCALAPPDATA%\Startup Finder\profiles\`.

### 2. Start a run
1. On **Home**, enter **New startups** (`1–200`, default `25`) and leave **Find emails in Apollo** checked if you want emails.
2. Click **Start run**.
3. Follow live progress across the four stages (`Find startups`, `Check websites`, `Find emails`, `Excel file`), **Apollo credits used**, and the **Activity** log.
4. Click **Stop run** anytime to stop cleanly after the current page/company without losing saved results.

With **First retry startups whose website was missing last time** enabled in Settings, the scan gives up to half of its budget (`min(candidates, max(1, N // 2))`) to incomplete/unverified-website startups before finding new ones.

### 3. Browser mode vs. API mode & Apollo credits

| Mode | How it works |
|---|---|
| **Browser mode** *(default, no key)* | Opens `app.apollo.io` in Startup Finder's browser profile (hidden off-screen unless **Show the Apollo window while a run works** is on). Reads up to `People pages per company` (`1–5`) plus leadership/talent titles, skips masked last names, clicks **Access email** on one contact, and reads remaining credits when shown. |
| **API mode** *(API key saved in Settings)* | Calls `https://api.apollo.io/api/v1` (`/mixed_people/api_search` + `/people/match`); no browser opens. Can pick contacts whose search last name is obfuscated (`has_email=true`) and requests **work email only** (`reveal_personal_emails`, `reveal_phone_number`, and waterfall flags all `false`). Remove the key in Settings to return to browser mode. |

> [!IMPORTANT]
> **How Apollo credits and the ledger work**
> - **Credit cap:** A Home run for `N` startups caps Apollo credit attempts at `N`. An own-list run caps at the limit you enter (`0–100`). A resumed run uses **New startups per run** from Settings.
> - **Reserved before lookup:** Right before clicking **Access email** or calling `/people/match`, the ledger writes `status = 'attempting'` with `credit_spent = 1`.
> - **Failed/uncertain reveals are NOT refunded:** If a browser click fails to capture an email or hits a login/challenge mid-click, or if API `/people/match` returns no `verified` email, the company is marked `unknown`. That reserved credit still counts against the run's cap and is not retried automatically.
> - **No candidate costs `0` credits:** If Apollo has no revealable candidate, the company is marked `no_candidate` (`0` credits) and skipped for 7 days.

### 4. Security checks, Continue & Resume
- **Never bypassed:** Startup Finder never solves or bypasses CAPTCHAs, Cloudflare Turnstile checks, logins, or plan walls.
- **Wellfound check / login:** The scan pauses at its checkpoint; click **Show the Wellfound window**, complete the check/sign-in, then click **Continue**.
- **Apollo "Verify you are human":** Browser mode brings up the Apollo window and waits (up to 15 minutes) while you tick the box, then resumes automatically (up to 3 checks per company). If Apollo shows a `"widget error"` (`Security challenge did not complete`), the run stops cleanly.
- **Apollo sign-in or plan wall:** Sign in or pick the free plan in the Apollo window, then click **Continue**.
- **Resume after crash/close:** If the app closes while a Wellfound scan is active, the next launch shows **Your last search stopped before it finished** with **Resume that run**, continuing from the saved checkpoint.

### 5. Excel outputs, Startups, Runs & Own-list import
- **Open Excel / Show in folder:** Opens the generated `.xlsx` workbook or its folder (`Documents\Startup Finder` by default).
  - **Full Apollo workbook (`*_apollo_<run-id>.xlsx`):** Written whenever the email step runs. Includes `employees` (or `employee_list`) first with colour coding (**Green** = verified by Apollo, **Yellow** = high-confidence guess, **Orange** = low-confidence/partial guess, **Grey** = deliberate blank with hover reason), original input sheet with `email`/`email_source`/`notes`, `team_emails` (syntax + DNS MX validation), and `Run summary`. Text starting with `=` is saved as plain text. If the file is locked in Excel, a timestamped `_HHMMSS.xlsx` fallback is saved beside it.
  - **Compact Wellfound sheet (`wellfound-sheet-<timestamp>.xlsx`):** Written when emails are turned off, no verified startups qualify for Apollo, or via **Startups > Export all** (`Startup Name`, `Website`, `Platform`, `Members`).
- **Startups & Runs tabs:** Browse/search all discovered startups and their website/email status, or inspect up to 500 past runs and their 150-line activity logs.
- **Use my own list instead:** Expand on **Home** to upload `.xlsx`, `.xlsm`, `.csv`, or `.json` (≤ 25 MB) with company name and website/domain columns, set a credit limit (`0–100`), and run only the email step (`0` rebuilds from existing ledger data with no lookups). Uploaded files are pruned after 90 days.

### 6. Optional Telegram & Company Reset
- **Telegram:** Create a bot with `@BotFather`, paste the token in **Settings > Telegram**, click **Find my chat**, and send `/start` in private chat within 60s (or enter your numeric **Chat id** and click **Test**), then **Save settings**. While Startup Finder is open, it sends run alerts + finished Excel attachments (when notifications are on) and accepts `/status`, `/run`, and `/stop` only from your configured chat id.
- **Reset a company:** In **Settings > Advanced: let Apollo check a company again**, enter a domain and type `RESET` (blocked while a run is active). This deletes that domain from `apollo.db` (`companies` and `people`), allowing a future run to spend **another Apollo credit** on it (does not delete Wellfound `startups.db`).

<details>
<summary>All Settings reference</summary>

Open **Settings** and click **Save settings** (disabled during active runs). Saved API keys and Telegram tokens are encrypted with Windows DPAPI and never sent back to the UI in clear text.

| Setting | Default | Range / Options |
|---|---|---|
| Team size | `1` to `10` | `1-10`, `11-50`, `51-200`, `201-500`, `501-1000`, `1001-5000`, `5000+` |
| New startups per run | `25` | `1–200` (also credit cap on Resume and `/run`) |
| Pause between pages | `2` s | `0.5–60` |
| Retries per page | `2` | `0–5` |
| First retry startups whose website was missing last time | On | On / Off |
| Find emails after finding startups | On | On / Off |
| People pages per company | `2` | `1–5` |
| Apollo API key | Blank | Optional (DPAPI-encrypted) |
| Browser to use | `msedge` | `msedge` or `chrome` |
| Show the Apollo window while a run works | Off | On / Off |
| Telegram bot token / chat id | Blank | Optional (token DPAPI-encrypted; numeric chat id) |
| Message me when a run finishes or needs me | On | On / Off (controls outbound alerts) |
| Excel folder | `Documents\Startup Finder` | Any folder (`%STARTUP_FINDER_HOME%\Excel` in dev override) |

</details>

---

## Troubleshooting

- **EXE doesn't open / exits right away:** Only one instance can run at a time (`Local\StartupFinder` mutex). Also keep `_internal\` beside `StartupFinder.exe` and ensure Microsoft Edge WebView2 Runtime is installed.
- **SmartScreen warning:** `v1.0.0` is unsigned; verify the ZIP hash, then choose **More info > Run anyway**.
- **Python / dependency errors:** Source runs require **Python 3.14** (`py -3.14 --version`).
- **Browser won't launch:** Ensure Edge or Chrome is installed, switch **Browser to use** in Settings, or close stray browser windows using Startup Finder's profile.
- **Expired Wellfound or Apollo login:** Open the site window when prompted (or via **Settings > Browser and sign-ins**), sign in, and click **Continue**.
- **Apollo API errors (`401` / `403` / `429`):** `401` = invalid key; `403` = plan/key lacks endpoint access (check Apollo API Key settings or click **Remove key** for browser mode); `429` = rate limit persisted after up to 3 waits/retries—wait before trying again.
- **Security challenge / widget error:** Complete Wellfound checks and click **Continue**; tick Apollo's Turnstile box when the window opens. If Apollo displays `"widget error"`, wait and try later.
- **Excel file locked / missing:** If a full Apollo workbook is open in Excel, a complete `_HHMMSS.xlsx` fallback is saved next to it. Check **Settings > Files > Excel folder**.
- **Empty startup results:** All startups in your team-size range may already be verified, or the range is too narrow; inspect the **Startups** tab or widen **Team size**.
- **`unknown` email status:** An Apollo lookup attempt failed or returned no verified email after reserving a credit; review manually in Apollo (never retried automatically unless you use **Advanced reset**).
- **Resume banner missing:** Appears only when an active scan (`running`, `paused`, `stopping`, `interrupted`) was interrupted by closing/crashing; manually stopped, finished, or failed runs just start fresh.
- **Telegram silent:** App must be open; verify **Test** and **Find my chat** in Settings and confirm **Message me when a run finishes or needs me** is enabled.

Logs live at `%LOCALAPPDATA%\Startup Finder\logs\app.log` (secrets redacted; check for company names before sharing).

---

<details>
<summary>Developer guide (architecture, tests, media sync, env vars, data paths)</summary>

### Architecture & stack
- **Desktop shell:** `pywebview` (Edge WebView2) + local FastAPI/Uvicorn server on `127.0.0.1` (`X-App-Token`, strict CSP, Windows mutex).
- **UI:** Plain HTML/CSS/JS in [`app/ui/`](app/ui/).
- **Engines:** [`wellfound/startup_agent/`](wellfound/startup_agent/) (Playwright collector, checkpointed `ScanManager`, `httpx` `WebsiteVerifier`, SQLite `Store`, OOXML exporter) and [`Apollo/apollo_tool/`](Apollo/apollo_tool/) (Playwright driver, `ApolloApi`, `RunManager`, SQLite credit ledger, pattern inference, `dnspython` MX check, `openpyxl` writer).

### Run checks & fake-engine mode
Install dev tools with `.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-build.txt -r requirements-dev.txt -c requirements-lock.txt` and `npm install -g pyright`, then run:

```powershell
# Run lint, format check, pyright, and all 3 pytest suites (app, Apollo, wellfound)
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1

# Run UI safely with built-in demo data in an isolated temp folder
$env:STARTUP_FINDER_HOME = "$env:TEMP\startup-finder-dev"; $env:STARTUP_FINDER_FAKE_ENGINES = "1"; .\.venv\Scripts\python.exe -m app

# Sync README media blocks after adding files to docs/media/
py -3.14 scripts\update_readme_media.py
```

- **CLI flags:** `python -m app --no-window --port 8765` serves the local UI without a desktop window.
- **Env vars:** `STARTUP_FINDER_HOME`, `STARTUP_FINDER_FAKE_ENGINES=1`, `STARTUP_FINDER_FAKE_TROUBLE` (`resume`, `challenge`, `check_failed`, `closed`, `errors`), `APOLLO_CHROME_PATH`, plus internal `APOLLO_*` overrides set by [`app/engines.py`](app/engines.py).
- **Local data (`%LOCALAPPDATA%\Startup Finder`):** `settings.json` (DPAPI-encrypted secrets), `setup.json`, `data\startups.db`, `data\apollo.db`, `data\runs.jsonl` (max 500 runs), `profiles\wellfound`, `profiles\apollo`, `imports\` (90-day pruning), `logs\app.log` (2 MB rotating, 30-day diagnostic pruning).

</details>

---

## Privacy & Legal Disclaimers

- **Local only:** Credentials (`apollo_api_key_protected`, `telegram_token_protected`) are encrypted with Windows DPAPI; people and company data stay on your machine. Uninstalling or deleting the portable folder leaves `%LOCALAPPDATA%\Startup Finder` intact—delete it manually to remove all local data.
- **No affiliation & Terms of Service:** Independent project, **not affiliated with or endorsed by Wellfound or Apollo.io**. Using automation on your accounts is at your own risk and subject to each platform's Terms of Service. Validate pattern-guessed emails and follow applicable privacy/outreach laws.
- **Security & Contributing:** Report security bugs privately via [`SECURITY.md`](SECURITY.md). See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CHANGELOG.md`](CHANGELOG.md).

<<<<<<< HEAD
## 👩‍💻 About the Developer

=======
---

## 👩‍💻 About the Developer

>>>>>>> d102747 (Add developer information to README)
**Janhavi Sonar**  
Computer Science Engineering Student  
Dr. D. Y. Patil Technical Campus, Talegaon Dabhade

I'm an aspiring software developer interested in building practical applications and exploring new technologies. I enjoy working on software projects that solve real-world problems and improve productivity.

### Connect With Me

- 💼 **LinkedIn:** [Janhavi Sonar](https://www.linkedin.com/in/janhavi-nitin-sonar-605134384/)
- 💻 **GitHub:** [janhavisonar552-dot](https://github.com/janhavisonar552-dot)

---

⭐ If you find this repository interesting, consider giving it a star!
An aspiring software developer interested in building practical applications and exploring modern technologies.

### 🔗 Connect With Me

- **GitHub:** [janhavisonar552-dot](https://github.com/janhavisonar552-dot)
- **LinkedIn:** [Janhavi Sonar](https://www.linkedin.com/in/janhavi-nitin-sonar-605134384/)

---
