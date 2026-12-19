---
version: 1
slug: "app-ui-index-html"
primary_target: "app/ui/index.html"
related_targets: ["app/ui/app.css","app/ui/app.js"]
---

# Surface: Startup Finder desktop app (app/ui)

Mode: Operate. One window, four views (Home, Startups, Runs with Run details, Settings) plus a first-run checklist.
Audience/job: internship seekers who press Start, glance back during a long run, then open the Excel.
Constraints: plain HTML/CSS/JS, no build step, Edge WebView2, keyboard operable, light and dark from Windows.
Owner preference: no option menus; Claude picks the direction. Owner rejected the earlier pink "post office" look as unprofessional and AI-looking (2026-12-15) and asked for a professional theme colour. Owner then supplied a full redesign brief (2026-12-16): Warm Minimal + Modern Tech, fixed palette (#F6F5F1 ground, #287C78 accent), no gradients or glass, labelled forms with inline errors, errors explained with recovery steps and raw text folded.

## Direction contract

THESIS: A quiet work tool. The owner's palette and rules are pinned; personality lives in precise details (the four-step progress line, the credit panel, plain-language errors), not decoration.

OWN-WORLD: Warm off-white ground, white panels with 1px borders, light sage sidebar, one teal for action and progress, soft status washes for success, warning, error and info. Segoe UI Variable, tabular figures, mono only for logs.

STORY: Set the numbers and press Start run; watch four numbered steps fill their bars while the credit panel counts up; if a site needs you, a warning callout says what to do; when it ends, a callout offers the Excel, or explains the problem and offers Try again. Every past run opens into its own details page.

FIRST VIEWPORT: Sidebar left (brand, Home, Startups, Runs, Settings at the bottom). Main: heading and one-line purpose, the run form panel, then the "This run" panel with steps and credits.

FINISH: tested in the dev server with fake engines at 1280 and 960 wide, light and dark; DESIGN.md replaced to match.
