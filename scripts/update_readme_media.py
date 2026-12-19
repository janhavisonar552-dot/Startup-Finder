#!/usr/bin/env python3
"""Sync media files under docs/media into the README.md media sections.

Usage (from anywhere):
    py -3.14 scripts/update_readme_media.py

Only the text between the media marker comments is rewritten. Image files in
docs/media/screenshots and video files in docs/media/videos are listed in
sorted order, and the output is deterministic so running this twice is a no-op.
Uses only the Python standard library.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import quote

SCREENSHOT_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".m4v"}
POSTER_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
LARGE_VIDEO_BYTES = 25 * 1024 * 1024
SCREENSHOT_MARKERS = (
    "<!-- media:screenshots:start -->",
    "<!-- media:screenshots:end -->",
)
VIDEO_MARKERS = (
    "<!-- media:videos:start -->",
    "<!-- media:videos:end -->",
)
SCREENSHOT_CAPTIONS = {
    "home.png": ("Home", "a finished run and what it found"),
    "startups.png": ("Startups", "every startup found, with its website check"),
    "run-details.png": ("Run details", "what one run found and what it spent"),
    "settings.png": ("Settings", "search, email, browser and notification options"),
}
SCREENSHOT_NOTE = (
    "The screenshots in this repository use the app's built-in demo data; "
    "the company names and domains are made up."
)


class SyncError(RuntimeError):
    """A README or filesystem problem that should stop the sync."""


def repo_root() -> Path:
    """Find the repository root by walking up from this script's folder."""
    here = Path(__file__).resolve()
    start = here.parents[1] if len(here.parents) > 1 else here.parent
    for candidate in (start, *start.parents):
        if (candidate / "README.md").is_file():
            return candidate
    raise SyncError("Could not find README.md in a parent folder of this script.")


def media_files(folder: Path, suffixes: set[str]) -> list[Path]:
    """Return visible files with the given suffixes, sorted by name."""
    if not folder.is_dir():
        return []
    return sorted(
        (
            path
            for path in folder.iterdir()
            if path.is_file() and not path.name.startswith(".") and path.suffix.lower() in suffixes
        ),
        key=lambda path: (path.name.casefold(), path.name),
    )


def rel_link(path: Path, root: Path) -> str:
    """Return a URL-safe POSIX path relative to the repository root."""
    relative = path.relative_to(root).as_posix()
    return quote(relative, safe="/")


def display_size(size: int) -> str:
    return f"{size / (1024 * 1024):.1f} MB"


def video_label(video: Path) -> str:
    words = [word for word in re.split(r"[-_\s]+", video.stem) if word]
    if not words:
        return video.name
    return " ".join(word[:1].upper() + word[1:] for word in words)


def _screenshot_caption(path: Path) -> tuple[str, str]:
    caption = SCREENSHOT_CAPTIONS.get(path.name.lower())
    if caption is not None:
        return caption
    label = re.sub(r"[-_]+", " ", path.stem).strip().title() or path.name
    return label, ""


def md_text(value: str) -> str:
    """Escape characters that Markdown would read as formatting."""
    for char in "\\[]*_`<>":
        value = value.replace(char, "\\" + char)
    return value


def render_screenshots(files: list[Path], root: Path) -> str:
    if not files:
        return (
            "No screenshots yet. Add image files to `docs/media/screenshots/` and run "
            "`py -3.14 scripts/update_readme_media.py`."
        )

    blocks = []
    for image in files:
        link = rel_link(image, root)
        label, description = _screenshot_caption(image)
        alt = f"{label} screenshot" + (f": {description}" if description else "")
        caption = md_text(label) + (f": {md_text(description)}" if description else "")
        blocks.append(f"![{md_text(alt)}]({link})\n\n*{caption}*")
    blocks.append(f"*{md_text(SCREENSHOT_NOTE)}*")
    return "\n\n".join(blocks)


def _find_poster(
    video: Path, videos: list[Path], posters: list[Path], used: set[Path]
) -> Path | None:
    for poster in posters:
        if poster not in used and poster.stem.casefold() == video.stem.casefold():
            return poster
    if len(videos) == 1:
        for poster in posters:
            if poster not in used and poster.stem.casefold() in {
                "poster",
                "thumbnail",
                "cover",
            }:
                return poster
    return None


def assign_posters(videos: list[Path], posters: list[Path]) -> dict[Path, Path | None]:
    """Match each video to at most one poster, never reusing a poster."""
    assignments: dict[Path, Path | None] = {}
    used: set[Path] = set()
    for video in videos:
        poster = _find_poster(video, videos, posters, used)
        if poster is not None:
            used.add(poster)
        assignments[video] = poster
    return assignments


def render_videos(videos: list[Path], posters: list[Path], root: Path) -> str:
    if not videos:
        return (
            "No demo videos yet. Add a video file (`.mp4`, `.webm`, `.mov` or `.m4v`) to "
            "`docs/media/videos/` and run `py -3.14 scripts/update_readme_media.py`."
        )

    blocks = []
    assignments = assign_posters(videos, posters)
    for video in videos:
        link = rel_link(video, root)
        label = md_text(video_label(video))
        suffix = video.suffix.lstrip(".").upper()
        size = display_size(video.stat().st_size)
        poster = assignments[video]
        if poster is not None:
            blocks.append(
                f"[![Watch product walkthrough — {label}]({rel_link(poster, root)})]({link})"
            )
        link_text = (
            "Watch product walkthrough"
            if len(videos) == 1
            else f"Watch product walkthrough ({label})"
        )
        blocks.append(f"[{link_text}]({link}) — {label} ({suffix}, {size})")
    return "\n\n".join(blocks)


def replace_block(text: str, start_marker: str, end_marker: str, content: str) -> str:
    """Replace exactly one marker-bounded block, preserving newline style."""
    start_count = text.count(start_marker)
    end_count = text.count(end_marker)
    if start_count != 1 or end_count != 1:
        raise SyncError(
            "README.md must contain each media marker exactly once; "
            f"found {start_count} of {start_marker!r} and {end_count} of {end_marker!r}."
        )
    pattern = re.compile(
        re.escape(start_marker) + r"(.*?)" + re.escape(end_marker),
        re.DOTALL,
    )
    if pattern.search(text) is None:
        raise SyncError(
            f"README.md has {end_marker!r} before {start_marker!r}; markers must be in order."
        )
    newline = "\r\n" if "\r\n" in text else "\n"
    body = content.replace("\n", newline)
    replacement = f"{start_marker}{newline}{body}{newline}{end_marker}"
    return pattern.sub(lambda _match: replacement, text, count=1)


def _describe_folder(
    name: str, folder: Path, root: Path, files: list[Path], *, extra: list[str] | None = None
) -> None:
    try:
        rel_folder = folder.relative_to(root).as_posix()
    except ValueError:
        rel_folder = str(folder)
    if not folder.is_dir():
        print(f"{name}: {rel_folder} (folder missing; treating as empty)")
    elif not files:
        print(f"{name}: {rel_folder} (empty; no matching files)")
    else:
        print(f"{name}: {rel_folder} ({len(files)} file{'s' if len(files) != 1 else ''})")
        for path in files:
            print(f"  - {path.relative_to(root).as_posix()} ({display_size(path.stat().st_size)})")
    for line in extra or []:
        print(f"  {line}")


def sync() -> int:
    root = repo_root()
    readme_path = root / "README.md"
    screenshots_dir = root / "docs" / "media" / "screenshots"
    videos_dir = root / "docs" / "media" / "videos"

    screenshots = media_files(screenshots_dir, SCREENSHOT_SUFFIXES)
    videos = media_files(videos_dir, VIDEO_SUFFIXES)
    posters = media_files(videos_dir, POSTER_SUFFIXES)

    try:
        original = readme_path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SyncError(f"Could not read {readme_path}: {exc}") from exc

    print(f"Repository: {root}")
    _describe_folder("screenshots", screenshots_dir, root, screenshots)
    poster_notes = []
    if posters:
        poster_notes.append(
            "posters: " + ", ".join(p.relative_to(root).as_posix() for p in posters)
        )
    if not videos and posters:
        poster_notes.append("no video files found; poster images are ignored until a video exists")
    _describe_folder("videos", videos_dir, root, videos, extra=poster_notes)

    poster_assignments = assign_posters(videos, posters)
    for video in videos:
        size = video.stat().st_size
        if size > LARGE_VIDEO_BYTES:
            print(
                f"Warning: {video.relative_to(root).as_posix()} is {display_size(size)}, "
                "over the 25 MB large-video warning threshold; consider compressing it.",
                file=sys.stderr,
            )
        if len(videos) > 1 and poster_assignments[video] is None:
            print(
                f"Note: no poster image for {video.relative_to(root).as_posix()} "
                "(images in videos/ are matched by file stem when there are several videos)."
            )

    updated = replace_block(original, *SCREENSHOT_MARKERS, render_screenshots(screenshots, root))
    updated = replace_block(updated, *VIDEO_MARKERS, render_videos(videos, posters, root))

    summary = f"screenshots: {len(screenshots)}, videos: {len(videos)}"
    if updated == original:
        print(f"README.md: already up to date ({summary}).")
        return 0
    temp_path = readme_path.with_name(readme_path.name + ".tmp")
    try:
        temp_path.write_bytes(updated.encode("utf-8"))
        temp_path.replace(readme_path)
    except OSError as exc:
        temp_path.unlink(missing_ok=True)
        raise SyncError(f"Could not write {readme_path}: {exc}") from exc
    print(f"README.md: updated ({summary}).")
    return 0


def main() -> int:
    try:
        return sync()
    except SyncError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
