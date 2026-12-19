import json
import subprocess
import sys
from pathlib import Path

from app.engines import add_engine_paths, apollo_settings, wellfound_config
from app.paths import AppPaths
from app.settings import AppSettings

ROOT = Path(__file__).resolve().parents[2]


def test_apollo_env_points_into_home(app_home):
    # A fresh interpreter: apollo_tool.config reads the environment once at import.
    code = (
        "import json\n"
        "from app.engines import set_apollo_env, add_engine_paths\n"
        "from app.paths import AppPaths\n"
        "from app.settings import AppSettings\n"
        "paths = AppPaths.default(); paths.ensure()\n"
        "set_apollo_env(paths, AppSettings(people_pages=3, browser='chrome', exports_dir=str(paths.home / 'out')))\n"
        "add_engine_paths()\n"
        "import os, apollo_tool.config as c\n"
        "s = c.settings\n"
        "print(json.dumps({k: str(getattr(s, k)) for k in ('db_path','profile_dir','exports_dir','logs_dir','uploads_dir','imports_dir')}"
        " | {'pages': s.people_pages, 'browser': os.environ['APOLLO_BROWSER']}))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    data = json.loads(out.strip().splitlines()[-1])
    for key in ("db_path", "profile_dir", "exports_dir", "logs_dir", "uploads_dir", "imports_dir"):
        assert Path(data[key]).is_relative_to(app_home), key
    assert Path(data["exports_dir"]) == app_home / "out"
    assert data["pages"] == 3
    assert data["browser"] == "chrome"


def test_apollo_settings_follow_app_settings(app_home):
    add_engine_paths()
    paths = AppPaths.default()
    s = apollo_settings(paths, AppSettings(people_pages=4, exports_dir=str(app_home / "x")))
    assert s.db_path == paths.apollo_db
    assert s.profile_dir == paths.apollo_profile
    assert s.exports_dir == app_home / "x"
    assert s.people_pages == 4
    assert s.headless is False


def test_wellfound_config_follows_settings(app_home):
    add_engine_paths()
    paths = AppPaths.default()
    cfg = wellfound_config(
        paths, AppSettings(size_from="SIZE_1_10", size_to="SIZE_11_50", browser="chrome")
    )
    assert (cfg.target_size_min, cfg.target_size_max) == (1, 50)
    assert cfg.wellfound_size_ids == (
        "form-input--companySizes--SIZE_1_10",
        "form-input--companySizes--SIZE_11_50",
    )
    assert cfg.wellfound_size_labels == ("1-10 employees", "11-50 employees")
    assert cfg.browser_channel == "chrome"
    assert cfg.db_path == paths.wellfound_db
    assert cfg.browser_profile == paths.wellfound_profile
    assert cfg.enable_wellfound_browser is True
    assert cfg.startup_auto_scan is False


def test_add_engine_paths_idempotent():
    add_engine_paths()
    before = list(sys.path)
    add_engine_paths()
    assert sys.path == before
    assert any(Path(p).name == "Apollo" for p in sys.path)
    assert any(Path(p).name == "wellfound" for p in sys.path)


def test_apollo_settings_carry_the_api_key(app_home):
    add_engine_paths()
    s = apollo_settings(AppPaths.default(), AppSettings(apollo_api_key="k-1"))
    assert s.api_key == "k-1"
    assert "k-1" not in repr(s)
