# Contributing

Thanks for helping. Startup Finder is a small project, so a short issue first saves us both
time: say what you want to change and why.

## Set up

Windows 10 or 11, Python 3.14 and Edge or Chrome:

```powershell
py -3.14 -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-build.txt -r requirements-dev.txt -c requirements-lock.txt
$env:STARTUP_FINDER_FAKE_ENGINES = "1"   # demo data, no real sites, no credits
.venv\Scripts\python -m app
```

## Before you open a pull request

- Run every check: `powershell -ExecutionPolicy Bypass -File scripts\dev.ps1`
  (ruff lint, ruff format, pyright and all three test suites).
- Add a test that fails without your change.
- Keep one logical change per commit, with an imperative message
  ("Stop the scan when its window is closed", not "fixed stuff").
- Never commit real names, emails, API keys, tokens or anything from your
  `%LOCALAPPDATA%\Startup Finder` folder. Test data should look obviously fake.

## Ground rules for the engines

- Never add code that gets past CAPTCHAs, security checks or rate limits, or hides that the
  browser is automated. When a site asks a person to verify, the run waits for that person.
- Any change that can spend Apollo credits must keep the ledger write before the paid
  lookup, and must come with a test that proves nothing is charged twice.
