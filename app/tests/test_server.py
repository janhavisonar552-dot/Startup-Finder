import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.engines import add_engine_paths
from app.paths import AppPaths
from app.runlog import RunLog
from app.settings import AppSettings, load_settings

add_engine_paths()

from app import server
from app.server import AppContext, build_app

TOKEN = "t0ken"


class FakePipeline:
    def __init__(self):
        self.running = False
        self.started = []
        self.attention = None

    def status(self):
        return {"running": self.running, "stage": "idle", "needs_attention": self.attention}

    async def start(self, new_startups, find_emails):
        if self.running:
            raise ValueError("A run is already active.")
        self.started.append((new_startups, find_emails))
        return self.status()

    async def start_from_file(self, path, credits):
        self.started.append((Path(path), credits))
        return self.status()

    async def stop(self):
        return None

    async def continue_run(self):
        raise ValueError("Nothing is waiting to continue.")

    async def resume_last(self):
        return self.status()


class FakeLogins:
    def __init__(self):
        self.opened = []

    async def open(self, site):
        self.opened.append(site)

    async def check(self, site):
        return True

    async def close(self, site):
        return None

    def busy(self):
        return False


class FakeStore:
    def __init__(self):
        self.calls = []

    def list_companies(self, *, limit=50, offset=0, search=""):
        self.calls.append((limit, offset, search))
        return [
            SimpleNamespace(
                name="Alpha",
                website="https://alpha.io",
                employee_count="1-10",
                website_status="verified",
                discovered_at="2026-12-15T10:00:00",
                wellfound_url="https://wellfound.com/company/alpha",
                source_id="alpha",
            )
        ]


class FakeLedger:
    def __init__(self):
        self.reset = []

    def find_company(self, domain, wfid=""):
        return {"status": "processed"} if domain == "alpha.io" else None

    def reset_domain(self, domain):
        self.reset.append(domain)
        return True


@pytest.fixture
def saved():
    return []


@pytest.fixture
def ctx(tmp_path, saved):
    paths = AppPaths.default()
    paths.ensure()
    c = AppContext(
        paths=paths,
        pipeline=FakePipeline(),
        logins=FakeLogins(),
        runlog=RunLog(paths.runs_file),
        store=FakeStore(),
        ledger=FakeLedger(),
        discovery=None,
        emails=None,
        settings=AppSettings(exports_dir=str(tmp_path / "out")),
        on_settings_saved=saved.append,
    )
    return c


@pytest.fixture
def client(ctx):
    return TestClient(build_app(ctx, TOKEN), headers={"X-App-Token": TOKEN})


def test_missing_token_is_401(ctx):
    assert TestClient(build_app(ctx, TOKEN)).get("/api/status").status_code == 401


def test_wrong_token_is_401(ctx):
    response = TestClient(build_app(ctx, TOKEN)).get("/api/status", headers={"X-App-Token": "nope"})
    assert response.status_code == 401


def test_ui_needs_no_token(ctx):
    assert TestClient(build_app(ctx, TOKEN)).get("/").status_code == 200


def test_page_limits_scripts_to_its_own_files(ctx):
    policy = TestClient(build_app(ctx, TOKEN)).get("/").headers["Content-Security-Policy"]
    directives = {part.split()[0]: part.split()[1:] for part in policy.split("; ")}
    assert directives["default-src"] == ["'self'"]
    assert directives["object-src"] == ["'none'"]
    assert "script-src" not in directives  # falls back to default-src 'self'
    assert "'unsafe-inline'" not in policy and "'unsafe-eval'" not in policy


def test_status_ok_with_token(client):
    data = client.get("/api/status").json()
    assert data["stage"] == "idle"
    assert data["setup"] == {"wellfound": False, "apollo": False, "dismissed": False}


def test_run_starts_pipeline(client, ctx):
    response = client.post("/api/run", json={"new_startups": 5, "find_emails": True})
    assert response.status_code == 200
    assert ctx.pipeline.started == [(5, True)]


def test_run_while_running_is_409(client, ctx):
    ctx.pipeline.running = True
    response = client.post("/api/run", json={"new_startups": 5, "find_emails": True})
    assert response.status_code == 409
    assert "already active" in response.json()["detail"]


def test_run_rejects_out_of_range(client):
    assert client.post("/api/run", json={"new_startups": 0, "find_emails": True}).status_code == 422


def test_continue_without_attention_is_409(client):
    assert client.post("/api/continue").status_code == 409


def test_settings_get_hides_token(client, ctx):
    ctx.settings.telegram_token = "secret"
    data = client.get("/api/settings").json()
    assert data["telegram_token"] == "set"


def test_settings_put_saves_and_applies(client, ctx, saved):
    response = client.put("/api/settings", json={"new_per_run": 40, "telegram_token": ""})
    assert response.status_code == 200
    assert load_settings(ctx.paths).new_per_run == 40
    assert saved[-1].new_per_run == 40


def test_settings_put_keeps_token_when_placeholder_sent(client, ctx):
    ctx.settings.telegram_token = "secret"
    client.put("/api/settings", json={"telegram_token": "set", "new_per_run": 30})
    assert ctx.settings.telegram_token == "secret"


def test_settings_put_validation_error_is_400(client):
    response = client.put("/api/settings", json={"new_per_run": 500})
    assert response.status_code == 400
    assert "between 1 and 200" in response.json()["detail"]


def test_settings_put_while_running_is_409(client, ctx):
    ctx.pipeline.running = True
    assert client.put("/api/settings", json={"new_per_run": 30}).status_code == 409


def test_startups_limit_capped_at_200(client, ctx):
    data = client.get("/api/startups", params={"limit": 5000, "q": "alp"}).json()
    assert ctx.store.calls[-1] == (200, 0, "alp")
    assert data["items"][0]["email_status"] == "processed"
    assert data["items"][0]["name"] == "Alpha"


def test_open_outside_exports_is_400(client, ctx, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(server, "open_path", opened.append)
    outside = tmp_path / "secret.xlsx"
    outside.write_text("x")
    ctx.runlog.add({"run_id": "r1", "output_path": str(outside)})
    assert client.post("/api/open", json={"run_id": "r1", "what": "file"}).status_code == 400
    assert opened == []


def test_open_inside_exports(client, ctx, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(server, "open_path", opened.append)
    out = Path(ctx.settings.exports_dir)
    out.mkdir(parents=True)
    (out / "run.xlsx").write_text("x")
    ctx.runlog.add({"run_id": "r2", "output_path": str(out / "run.xlsx")})
    assert client.post("/api/open", json={"run_id": "r2", "what": "folder"}).status_code == 200
    assert opened == [out.resolve()]


def test_open_exports_creates_and_opens_the_excel_folder(client, ctx, monkeypatch):
    opened = []
    monkeypatch.setattr(server, "open_path", opened.append)
    out = Path(ctx.settings.exports_dir)
    assert not out.exists()
    assert client.post("/api/open-exports").json() == {"ok": True}
    assert out.is_dir()
    assert opened == [out.resolve()]


def test_startups_export_opens_the_written_sheet(client, ctx, tmp_path, monkeypatch):
    opened, calls = [], []
    sheet = tmp_path / "startups.xlsx"

    async def export_sheet(kind, *, platform=""):
        calls.append((kind, platform))
        return SimpleNamespace(path=sheet)

    ctx.discovery = SimpleNamespace(export_sheet=export_sheet)
    monkeypatch.setattr(server, "open_path", opened.append)
    response = client.post("/api/startups/export")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "path": str(sheet)}
    assert calls == [("xlsx", "wellfound")]
    assert opened == [sheet.resolve()]


def test_resume_returns_the_run_status(client, ctx):
    response = client.post("/api/resume")
    assert response.status_code == 200
    assert response.json()["stage"] == "idle"


def test_resume_with_nothing_to_resume_is_409(client, ctx):
    async def resume_last():
        raise ValueError("There is no stopped run to resume.")

    ctx.pipeline.resume_last = resume_last
    response = client.post("/api/resume")
    assert response.status_code == 409
    assert response.json()["detail"] == "There is no stopped run to resume."


def test_upload_rejects_wrong_extension(client):
    response = client.post(
        "/api/run/file", data={"credits": "2"}, files={"file": ("list.exe", b"MZ")}
    )
    assert response.status_code == 400


def test_upload_valid_csv_starts_email_run(client, ctx):
    body = b"company_name,website\nAlpha,https://alpha.io\n"
    response = client.post(
        "/api/run/file", data={"credits": "2"}, files={"file": ("../../list.csv", body)}
    )
    assert response.status_code == 200
    path, credits = ctx.pipeline.started[0]
    assert credits == 2
    assert path.parent == ctx.paths.imports / "uploads"
    assert path.name.endswith("list.csv")


def test_upload_unreadable_list_is_400(client):
    response = client.post(
        "/api/run/file", data={"credits": "2"}, files={"file": ("list.csv", b"foo,bar\n1,2\n")}
    )
    assert response.status_code == 400


def test_login_open_and_check_records_setup(client, ctx):
    assert client.post("/api/login/apollo/open").status_code == 200
    assert client.post("/api/login/apollo/check").json() == {"signed_in": True}
    assert client.get("/api/status").json()["setup"]["apollo"] is True


def test_login_check_browser_failure_is_409_with_reason(client, ctx):
    async def broken(site):
        raise RuntimeError("Apollo showed a verification screen.")

    ctx.logins.check = broken
    response = client.post("/api/login/apollo/check")
    assert response.status_code == 409
    assert "verification screen" in response.json()["detail"]


def test_choose_folder_returns_picked_path(client, ctx, tmp_path):
    seen = []
    ctx.pick_folder = lambda start: seen.append(start) or str(tmp_path)
    response = client.post("/api/choose-folder")
    assert response.json() == {"path": str(tmp_path)}
    assert seen == [ctx.settings.exports_dir]


def test_choose_folder_cancelled_is_null(client, ctx):
    ctx.pick_folder = lambda start: None
    assert client.post("/api/choose-folder").json() == {"path": None}


def test_choose_folder_without_window_is_409(client, ctx):
    ctx.pick_folder = None
    assert client.post("/api/choose-folder").status_code == 409


def test_login_open_while_running_is_409(client, ctx):
    ctx.pipeline.running = True
    assert client.post("/api/login/wellfound/open").status_code == 409


def test_login_open_allowed_for_attention_site(client, ctx):
    ctx.pipeline.running = True
    ctx.pipeline.attention = {"site": "wellfound", "message": "verify"}
    assert client.post("/api/login/wellfound/open").status_code == 200
    assert ctx.logins.opened == ["wellfound"]


def test_login_unknown_site_is_404(client):
    assert client.post("/api/login/linkedin/open").status_code == 404


def test_reset_requires_confirm(client, ctx):
    assert (
        client.post("/api/reset-company", json={"domain": "alpha.io", "confirm": ""}).status_code
        == 400
    )
    assert ctx.ledger.reset == []
    assert (
        client.post(
            "/api/reset-company", json={"domain": "https://Alpha.io/", "confirm": "RESET"}
        ).status_code
        == 200
    )
    assert ctx.ledger.reset == ["alpha.io"]


def test_quit_calls_context_quit(client, ctx):
    calls = []
    ctx.quit = lambda: calls.append(1)
    assert client.post("/api/quit").status_code == 200
    assert calls == [1]


def test_quit_stops_the_run_before_closing(client, ctx):
    order = []

    async def stop():
        order.append("stop")

    ctx.pipeline.stop = stop
    ctx.quit = lambda: order.append("quit")
    assert client.post("/api/quit").status_code == 200
    assert order == ["stop", "quit"]


def test_quit_logs_a_failed_stop_and_still_closes(client, ctx, caplog):
    calls = []

    async def stop():
        raise RuntimeError("scan did not answer")

    ctx.pipeline.stop = stop
    ctx.quit = lambda: calls.append(1)
    with caplog.at_level(logging.ERROR, logger="app.server"):
        assert client.post("/api/quit").status_code == 200
    assert calls == [1]
    assert "scan did not answer" in caplog.text


def test_run_details_by_id_and_list_without_activity(client, ctx):
    ctx.runlog.add({"run_id": "r9", "status": "done", "activity": ["[10:00:01] hello"]})
    listed = client.get("/api/runs").json()["items"][0]
    assert listed["run_id"] == "r9" and "activity" not in listed
    detail = client.get("/api/runs/r9").json()
    assert detail["activity"] == ["[10:00:01] hello"]
    assert client.get("/api/runs/missing").status_code == 404


class _Emails:
    def __init__(self, window_open):
        self.window_open = window_open
        self.shown = 0

    async def show_browser(self):
        self.shown += 1
        return self.window_open


def test_show_apollo_window_uses_the_runs_own_window(client, ctx):
    ctx.emails = _Emails(window_open=True)
    ctx.pipeline.running = True
    ctx.pipeline.attention = {"site": "apollo", "message": "verify"}
    assert client.post("/api/login/apollo/open").status_code == 200
    assert ctx.emails.shown == 1 and ctx.logins.opened == []


def test_show_apollo_window_reopens_it_if_it_was_closed(client, ctx):
    # The user closed Apollo's window; the button must still put Apollo on screen.
    ctx.emails = _Emails(window_open=False)
    ctx.pipeline.running = True
    ctx.pipeline.attention = {"site": "apollo", "message": "verify"}
    assert client.post("/api/login/apollo/open").status_code == 200
    assert ctx.logins.opened == ["apollo"]


def test_settings_put_keeps_apollo_key_when_placeholder_sent(client, ctx):
    ctx.settings.apollo_api_key = "secret"
    assert client.get("/api/settings").json()["apollo_api_key"] == "set"
    client.put("/api/settings", json={"apollo_api_key": "set", "new_per_run": 30})
    assert ctx.settings.apollo_api_key == "secret"
