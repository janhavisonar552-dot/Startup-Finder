# Security policy

## Supported versions

Only the latest release gets fixes.

## Reporting a problem

Please do not open a public issue for a security problem. Use
[Report a vulnerability](https://github.com/AtulSharmx/Internship-Automation/security/advisories/new)
on the Security tab instead, with:

- what the problem is and what an attacker could do with it,
- steps to reproduce it, and
- the app version (shown on the Releases page you downloaded from).

You should get a first reply within a week.

## What the app protects

- The local API listens only on `127.0.0.1` and needs a token made fresh at every launch.
- The Apollo API key and the Telegram token are encrypted with Windows DPAPI and kept out
  of the logs.
- People's names and emails stay in `%LOCALAPPDATA%\Startup Finder` on your computer.
