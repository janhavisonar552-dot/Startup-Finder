# Design

Startup Finder is a calm work tool: warm off-white surfaces, one teal for action and progress, and a small status palette that only appears when something needs saying. The owner set this direction (2026-12-16, "Warm Minimal + Modern Tech") after rejecting a pink theme and a green field-book theme.

Source of truth: `app/ui/app.css` (tokens in `:root`, dark values in the `prefers-color-scheme: dark` block).

## Colour

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | #F6F5F1 | #151817 | Page ground |
| `--surface` | #FFFFFF | #1C2120 | Panels, tables, inputs, dialog, toasts |
| `--surface-2` | #F0F2EF | #191D1C | Sidebar, table headers, credit panel, progress track |
| `--text` / `--text-2` | #25313A / #69757D | #E6EAE8 / #9AA5A0 | Text, secondary text |
| `--border` / `--border-strong` | #E4E7E5 / #C9D0CC | #2B3230 / #414A47 | Hairlines / control edges |
| `--accent` / `--accent-hover` | #287C78 / #216A67 | #5BB3AB / #74C2BB | Primary buttons, links, focus, progress fill, active nav |
| `--accent-soft` | #E7F2EF | #1C3331 | Active nav background, active step |
| `--success` | #23835B | #4CB287 | Finished runs, checked websites |
| `--warning` | #B47A2A (text #8A5A16) | #D9A257 | Stopped runs, "needs you" |
| `--error` | #C4514C (text #A8403B) | #E8807A | Failed runs, field errors |
| `--info` | #477DA5 | #7FAED3 | Neutral notices (resume, first-run note) |

Each status colour has a `-soft` background. Teal is the only action colour. No gradients, glass, neon or decorative shadows.

## Type

- Segoe UI Variable (Text for UI, Display for headings and big figures). Inter is not bundled because the app runs offline.
- Body 14px, labels and help 13px, headings 24px. Sentence case everywhere; no all-caps labels.
- All figures tabular. Cascadia Mono only for activity log lines and technical details.

## Shape, depth, motion

- Radii: 6px controls, 10px panels, round pills for status.
- Panels are flat: 1px border, no shadow. Only toasts and the dialog float with a shadow.
- Motion 140-200ms on hover, focus, view change, toasts and dialog; progress fill 400ms. Nothing loops except the small "working" dot. `prefers-reduced-motion` turns all of it off.

## Components

- Buttons: primary (teal), secondary (white with border), quiet (text only), danger (red text). Every button disables and shows a small spinner while its request runs.
- Fields: label above, help text below, inline error under the field with `aria-invalid`; numbers check min, max and step on blur and on submit. Placeholders are examples only, never labels.
- Callouts: one system for info, success, warning and error, each with an icon, a title that says what happened, a line that says what to do, and folded "Technical details" for the raw error.
- Status: dot plus word in tables (`.status`), pill in headers (`.pill`).
- Toasts bottom-right, typed (success, info, error), dismissable; errors stay longer.

## Screens

- Shell: 232px light sidebar on `--surface-2` (60px, icons only, under 860px), active item on soft teal with a 3px teal edge. Main column max 1080px, left-aligned.
- Home: run form (New startups, Find emails, Credit limit, Start run), then "This run": four numbered steps on a line, each with its count and a progress bar, and the credit panel on the right (below the steps under 1100px). Result, attention and error callouts sit under it; the activity log after that.
- Startups: search with icon, export, sticky-header table, result count, empty states with one action.
- Runs: clickable rows open Run details: status pill, four figures, the problem explained, the Excel file with Open and Show in folder, and the saved activity log folded.
- Settings: five groups (Search, Email discovery, Browser and sign-ins, Telegram, Files) with label and help on the left and the control on the right, a sticky save bar, and the reset tool folded under Advanced.

## Icon

Teal rounded tile with a white magnifier (`app/ui/icon.svg`, `app/ui/icon.ico`), the same mark as the sidebar brand.
