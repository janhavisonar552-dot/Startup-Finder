import pytest


@pytest.fixture(autouse=True)
def app_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("STARTUP_FINDER_HOME", str(home))
    return home
