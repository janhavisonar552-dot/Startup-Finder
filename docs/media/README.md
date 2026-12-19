# Media

This folder holds the screenshots and demo video shown in the repository
[README](../../README.md). The README media sections are generated from these
files; edit the files here, not the marker blocks in `README.md`.

## Folders and formats

| Folder | Used for | Formats |
|---|---|---|
| `screenshots/` | Screenshots in the README gallery | `.png`, `.jpg`, `.jpeg`, `.webp`, `.gif` |
| `videos/` | Demo videos (and their poster images) | Videos: `.mp4`, `.webm`, `.mov`, `.m4v` · Posters: `.png`, `.jpg`, `.jpeg`, `.webp` |

Files are listed alphabetically (case-insensitive) by file name. Keep names
lower-case and web-friendly, using hyphens instead of spaces (for example
`run-details.png` and `startup-finder-demo.mp4`).

A poster in `videos/` is matched to a video when it has the same file stem
(`startup-finder-demo.jpg` for `startup-finder-demo.mp4`). For a single video,
a poster named `poster`, `thumbnail` or `cover` is also used. Each poster is
used at most once. Files starting with a dot (such as `.gitkeep`) are ignored.

Current media:

- `screenshots/home.png`, `startups.png`, `run-details.png`, `settings.png` —
  2560×1600 screenshots of the app using its built-in demo data
  (`STARTUP_FINDER_FAKE_ENGINES=1`), with example company names and domains and
  a `_dev` Excel file name.
- `videos/startup-finder-demo.mp4` — 69.7-second H.264 demo (1600×854).
- `videos/poster.jpg` — poster image for the demo video (1280×684).

## Update the README

From the repository root, with Python 3.14 available:

```powershell
py -3.14 scripts\update_readme_media.py
```

The script uses only the Python standard library and finds the repository root
from its own location, so it can also be run from another working directory.

It rewrites only the content between these marker pairs in `README.md`:

```html
<!-- media:screenshots:start -->
...
<!-- media:screenshots:end -->

<!-- media:videos:start -->
...
<!-- media:videos:end -->
```

Do not edit between the markers by hand: the next run overwrites it. Keep each
marker exactly once, in the order shown above; missing, duplicated or
misordered markers make the script exit with an error. The output is
deterministic and idempotent: running the script again reports that the README
is already up to date and rewrites nothing.

The generated sections contain plain Markdown images and links using relative
POSIX paths; no HTML is emitted.

If a folder is missing or empty, the script still succeeds and writes a short
placeholder in that README section. Videos larger than 25 MB trigger a warning
on stderr so they can be compressed before committing.

## Before adding media

- Screenshots and video frames should use the app's demo data
  (`STARTUP_FINDER_FAKE_ENGINES=1`) or contain no real names, email addresses,
  tokens, API keys, file paths or anything else personal. The current
  screenshots show made-up companies and `*.example` domains.
- Check that the new media has no secrets or real contact data; the repository
  history keeps old versions of committed files.
- Add files to the folders above and run the sync command. No other README edit
  is needed.
