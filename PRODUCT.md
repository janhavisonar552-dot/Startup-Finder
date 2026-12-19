# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

(Rendered inside a native Windows window through pywebview / Edge WebView2. The design language is web, the shell is a desktop app.)

## Stack

Existing codebase: Python engines (FastAPI local server) with a plain HTML/CSS/JS interface, no build step and no framework, served to a pywebview window.

## Users

People looking for work at very small startups, mostly students and early-career developers hunting internships, who cold-email founders. The owner built it for their own internship search and is making it public. Inferred (not interviewed): users are comfortable with a laptop but not with terminals, Python or config files; they run it on their own Windows laptop with their own Wellfound and Apollo accounts.

## Product Purpose

One desktop app that finds new 1-10 person startups on Wellfound, checks each company's real website, finds one verified contact email per company through the user's own Apollo login (one free credit at most per company, ever), guesses the rest of the team's emails from the pattern, and hands back one Excel file. Success: press Start, come back later, open the Excel, start emailing founders.

## Positioning

It spends the user's scarce Apollo credits with a ledger that never pays twice for the same company, and it never re-processes a startup it already found. It drives the user's own signed-in browser and stops for the user at any verification page instead of trying to get around it.

## Operating Context

- Runs only while its window is open; nothing starts at Windows logon.
- A run takes minutes to an hour (deliberate delays between pages). Users start it and glance back, sometimes from a phone through optional Telegram.
- Sometimes a site shows a verification or sign-in page; the run pauses and the user must act in a browser window, then press Continue.
- Output is an Excel workbook: employees sheet first (name, company, members, website, title, email), plus full data, team emails and a run summary.

## Capabilities and Constraints

- Settings: team-size range (Wellfound buckets, default 1-10), new startups per run, delay, retries, retry incomplete first, find emails on/off, credits per run, people pages, Edge or Chrome, show browser, Telegram token and chat id, Excel folder.
- "Use my own list": upload xlsx/csv/json and run only the email stage.
- Apollo has no API key here; the user signs in once in a browser window.
- Terminology: startup, run, credit, verified email, guessed email, sign-in window.

## Brand Commitments

- Name: "Startup Finder" (placeholder the owner may rename).
- Owner asked that it must not look AI-generated and must avoid clutter and confusion ("jhanjhat"); one app, one flow.

## Evidence on Hand

No screenshots, logos, testimonials or user counts exist. Never invent customers, numbers of users, or success claims.

## Product Principles

1. One button does the whole job; options live in Settings, not on the main screen.
2. Never spend a credit or re-process a startup twice, and say so where it matters.
3. When the app needs the person, say exactly what to do and where, in one sentence.
4. Calm while it works: progress is readable at a glance from across the room.

## Accessibility & Inclusion

Keyboard operable, visible focus, WCAG AA contrast in light and dark. Copy in plain English for non-native speakers.
