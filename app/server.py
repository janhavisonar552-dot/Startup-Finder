"""The local API the window talks to. Bound to 127.0.0.1 and locked with a
per-launch token, so other programs and web pages cannot drive the app."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .logins import SITES
from .paths import AppPaths
from .runlog import RunLog
from .settings import AppSettings, save_settings
from .telegram import TelegramClient, TelegramError, detect_chat_id

log = logging.getLogger(__name__)

UI_DIR = Path(__file__).resolve().parent / "ui"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
UPLOAD_SUFFIXES = {".xlsx", ".xlsm", ".csv", ".json"}


@dataclass
class AppContext:
    paths: AppPaths
    pipeline: Any
    logins: Any
    runlog: RunLog
    store: Any
    ledger: Any
    discovery: Any
    emails: Any
    settings: AppSettings
    on_settings_saved: Callable[[AppSettings], None] = lambda _s: None
    telegram_client: Callable[[str], Any] = TelegramClient
    quit: Callable[[], None] = lambda: None
    # Shows the Windows folder picker; None when there is no app window (dev server in a browser).
    pick_folder: Callable[[str], str | None] | None = None


class RunRequest(BaseModel):
    new_startups: int = Field(ge=1, le=200)
    find_emails: bool = True


class OpenRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=64)
    what: str = Field(pattern="^(file|folder)$")


class ResetRequest(BaseModel):
    domain: str = Field(min_length=1, max_length=253)
    confirm: str = ""


class TokenRequest(BaseModel):
    token: str = Field(default="", max_length=200)
    wait_seconds: int = Field(default=60, ge=1, le=120)


def open_path(path: Path) -> None:
    os.startfile(str(path))


def _safe_filename(name: str) -> str:
    name = Path((name or "list.xlsx").replace("\\", "/")).name
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return name or "list.xlsx"


def _setup_file(paths: AppPaths) -> Path:
    return paths.home / "setup.json"


def read_setup(paths: AppPaths) -> dict:
    state = {"wellfound": False, "apollo": False, "dismissed": False}
    try:
        stored = json.loads(_setup_file(paths).read_text(encoding="utf-8"))
        if isinstance(stored, dict):
            state.update({k: bool(stored[k]) for k in state if k in stored})
    except OSError, ValueError:
        pass
    return state


def write_setup(paths: AppPaths, **changes: bool) -> dict:
    state = {**read_setup(paths), **changes}
    _setup_file(paths).write_text(json.dumps(state), encoding="utf-8")
    return state


def _typed_update(current: AppSettings, body: dict) -> AppSettings:
    data = asdict(current)
    for f in fields(AppSettings):
        if f.name not in body:
            continue
        raw = body[f.name]
        if f.name in {"telegram_token", "apollo_api_key"} and raw == "set":
            continue  # the UI never sees the real secret; "set" means keep it
        default = data[f.name]
        try:
            if isinstance(default, bool):
                if not isinstance(raw, bool):
                    raise TypeError
                value = raw
            elif isinstance(default, int):
                if isinstance(raw, bool) or float(raw) != int(float(raw)):
                    raise ValueError
                value = int(raw)
            elif isinstance(default, float):
                value = float(raw)
            else:
                value = str(raw).strip()
        except TypeError, ValueError:
            raise ValueError(f"'{f.name}' has a value of the wrong type.") from None
        data[f.name] = value
    return AppSettings(**data).validate()


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except ValueError:
        return False
    return True


# Only the app's own files may run or load; app.css uses one data: SVG icon.
PAGE_POLICY = (
    "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def build_app(ctx: AppContext, token: str) -> FastAPI:
    app = FastAPI(title="Startup Finder", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            sent = request.headers.get("X-App-Token", "")
            if not secrets.compare_digest(sent.encode(), token.encode()):
                return JSONResponse({"detail": "Not allowed"}, status_code=401)
        return await call_next(request)

    def conflict(exc: Exception) -> HTTPException:
        return HTTPException(status_code=409, detail=str(exc))

    def not_running() -> None:
        if ctx.pipeline.running:
            raise HTTPException(status_code=409, detail="Stop the current run first.")

    # ----------------------------------------------------------------- UI
    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(
            UI_DIR / "index.html",
            headers={"Cache-Control": "no-store", "Content-Security-Policy": PAGE_POLICY},
        )

    app.mount("/ui", StaticFiles(directory=str(UI_DIR)), name="ui")

    # ---------------------------------------------------------------- runs
    @app.get("/api/status")
    async def status() -> dict:
        data = ctx.pipeline.status()
        data["setup"] = read_setup(ctx.paths)
        return data

    @app.post("/api/run")
    async def run(request: RunRequest) -> dict:
        try:
            return await ctx.pipeline.start(request.new_startups, request.find_emails)
        except ValueError as exc:
            raise conflict(exc) from exc

    @app.post("/api/run/file")
    async def run_file(
        file: Annotated[UploadFile, File()],
        credits: Annotated[int, Form(ge=0, le=100)],
    ) -> dict:
        from apollo_tool.excel_input import InputError, read_input

        name = _safe_filename(file.filename or "")
        if Path(name).suffix.lower() not in UPLOAD_SUFFIXES:
            raise HTTPException(
                status_code=400, detail="Upload an .xlsx, .xlsm, .csv or .json file."
            )
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if not data:
            raise HTTPException(status_code=400, detail="The file is empty.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail="The file is larger than 25 MB.")
        folder = ctx.paths.imports / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{time.strftime('%Y%m%d-%H%M%S')}_{secrets.token_hex(2)}_{name}"
        target.write_bytes(data)
        try:
            await asyncio.to_thread(read_input, target)
        except InputError as exc:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            return await ctx.pipeline.start_from_file(target, credits)
        except ValueError as exc:
            raise conflict(exc) from exc

    @app.post("/api/quit")
    async def quit_app() -> dict:
        # The window asked the user first. Stop here so the scan saves its checkpoint
        # while the window is still up; shutdown stops again if this fails.
        try:
            await ctx.pipeline.stop()
        except Exception:
            log.exception("stopping the run before quitting failed")
        ctx.quit()
        return {"ok": True}

    @app.post("/api/stop")
    async def stop() -> dict:
        await ctx.pipeline.stop()
        return ctx.pipeline.status()

    @app.post("/api/continue")
    async def continue_run() -> dict:
        try:
            await ctx.pipeline.continue_run()
        except ValueError as exc:
            raise conflict(exc) from exc
        return ctx.pipeline.status()

    @app.post("/api/resume")
    async def resume() -> dict:
        try:
            return await ctx.pipeline.resume_last()
        except ValueError as exc:
            raise conflict(exc) from exc

    @app.get("/api/runs")
    async def runs() -> dict:
        return {
            "items": [{k: v for k, v in e.items() if k != "activity"} for e in ctx.runlog.recent()]
        }

    @app.get("/api/runs/{run_id}")
    async def run_details(run_id: str) -> dict:
        entry = ctx.runlog.get(run_id)
        if entry is None:
            raise HTTPException(status_code=404, detail="That run is no longer in the history.")
        return entry

    @app.post("/api/open")
    async def open_output(request: OpenRequest) -> dict:
        entry = ctx.runlog.get(request.run_id)
        raw = (entry or {}).get("output_path") or ""
        if not raw:
            raise HTTPException(status_code=404, detail="This run has no Excel file.")
        path = Path(raw)
        if not _inside(path, Path(ctx.settings.exports_dir)):
            raise HTTPException(status_code=400, detail="The file is outside the Excel folder.")
        if not path.exists():
            raise HTTPException(status_code=404, detail="The Excel file was moved or deleted.")
        open_path((path if request.what == "file" else path.parent).resolve())
        return {"ok": True}

    @app.post("/api/choose-folder")
    async def choose_folder() -> dict:
        if ctx.pick_folder is None:
            raise HTTPException(
                status_code=409,
                detail="The folder picker works only in the app window. Type the folder path instead.",
            )
        picked = await asyncio.to_thread(ctx.pick_folder, ctx.settings.exports_dir)
        return {"path": picked or None}

    @app.post("/api/open-exports")
    async def open_exports() -> dict:
        folder = Path(ctx.settings.exports_dir)
        folder.mkdir(parents=True, exist_ok=True)
        open_path(folder.resolve())
        return {"ok": True}

    # ------------------------------------------------------------ startups
    @app.get("/api/startups")
    async def startups(q: str = "", offset: int = 0, limit: int = 50) -> dict:
        from apollo_tool.excel_input import normalize_domain

        limit = max(1, min(200, limit))
        rows = ctx.store.list_companies(limit=limit, offset=max(0, offset), search=q.strip()[:100])
        items = []
        for c in rows:
            ledger_row = (
                ctx.ledger.find_company(normalize_domain(c.website), c.source_id or "")
                if c.website
                else None
            )
            items.append(
                {
                    "name": c.name,
                    "website": c.website,
                    "team_size": c.employee_count,
                    "website_status": c.website_status,
                    "email_status": ledger_row["status"] if ledger_row else "",
                    "found": (c.discovered_at or "")[:10],
                    "wellfound_url": c.wellfound_url,
                }
            )
        return {"items": items, "offset": offset, "limit": limit}

    @app.post("/api/startups/export")
    async def export_startups() -> dict:
        result = await ctx.discovery.export_sheet("xlsx", platform="wellfound")
        open_path(Path(result.path).resolve())
        return {"ok": True, "path": str(result.path)}

    # ------------------------------------------------------------ settings
    @app.get("/api/settings")
    async def get_settings() -> dict:
        return ctx.settings.public_dict()

    @app.put("/api/settings")
    async def put_settings(request: Request) -> dict:
        not_running()
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Send the settings as an object.")
        try:
            updated = _typed_update(ctx.settings, body)
            save_settings(ctx.paths, updated)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        ctx.settings = updated
        ctx.on_settings_saved(updated)
        return updated.public_dict()

    @app.post("/api/setup/dismiss")
    async def dismiss_setup() -> dict:
        return write_setup(ctx.paths, dismissed=True)

    # -------------------------------------------------------------- logins
    def known_site(site: str) -> str:
        if site not in SITES:
            raise HTTPException(status_code=404, detail="Unknown site.")
        return site

    @app.post("/api/login/{site}/open")
    async def login_open(site: str) -> dict:
        site = known_site(site)
        if ctx.pipeline.running:
            attention = ctx.pipeline.status().get("needs_attention")
            if not attention or attention.get("site") != site:
                raise HTTPException(status_code=409, detail="Stop the current run first.")
            if site == "apollo" and await ctx.emails.show_browser():
                # The run kept Apollo's own window open; show it instead of a second one.
                return {"ok": True}
            # Its window was closed by hand: open Apollo on the same profile instead.
        try:
            await ctx.logins.open(site)
        except Exception as exc:  # e.g. no browser installed, profile locked
            raise HTTPException(
                status_code=409, detail=f"Could not open the browser: {exc}"
            ) from exc
        return {"ok": True}

    @app.post("/api/login/{site}/check")
    async def login_check(site: str) -> dict:
        site = known_site(site)
        try:
            signed_in = await ctx.logins.check(site)
        except ValueError as exc:
            raise conflict(exc) from exc
        except Exception as exc:  # browser failed to start or a verification page showed
            raise HTTPException(
                status_code=409, detail=f"Could not check the sign-in: {exc}"
            ) from exc
        if signed_in:
            write_setup(ctx.paths, **{site: True})
        return {"signed_in": signed_in}

    @app.post("/api/login/{site}/close")
    async def login_close(site: str) -> dict:
        await ctx.logins.close(known_site(site))
        return {"ok": True}

    # ------------------------------------------------------------ telegram
    def bot_token(request: TokenRequest) -> str:
        token = request.token.strip()
        if token in ("", "set"):
            token = ctx.settings.telegram_token
        if not token:
            raise HTTPException(
                status_code=400, detail="Paste the bot token from @BotFather first."
            )
        return token

    @app.post("/api/telegram/test")
    async def telegram_test(request: TokenRequest) -> dict:
        client = ctx.telegram_client(bot_token(request))
        try:
            me = await client.get_me()
        except TelegramError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        finally:
            await client.close()
        return {"ok": True, "username": me.get("username", "")}

    @app.post("/api/telegram/detect")
    async def telegram_detect(request: TokenRequest) -> dict:
        client = ctx.telegram_client(bot_token(request))
        try:
            chat_id = await detect_chat_id(client, wait_seconds=request.wait_seconds)
        except TelegramError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        finally:
            await client.close()
        return {"chat_id": chat_id}

    # ------------------------------------------------------------ recovery
    @app.post("/api/reset-company")
    async def reset_company(request: ResetRequest) -> dict:
        from apollo_tool.excel_input import normalize_domain

        if request.confirm.strip().upper() != "RESET":
            raise HTTPException(status_code=400, detail="Type RESET to confirm.")
        not_running()
        domain = normalize_domain(request.domain)
        if not domain or "." not in domain:
            raise HTTPException(
                status_code=400, detail="Enter a valid domain, for example linear.app"
            )
        removed = await asyncio.to_thread(ctx.ledger.reset_domain, domain)
        return {"ok": True, "domain": domain, "removed": removed}

    return app
