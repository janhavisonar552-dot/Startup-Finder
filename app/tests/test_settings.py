import json
from pathlib import Path

import pytest

from app.paths import AppPaths
from app.settings import AppSettings, load_settings, save_settings


@pytest.fixture
def paths():
    p = AppPaths.default()
    p.ensure()
    return p


def test_defaults_round_trip(paths):
    save_settings(paths, AppSettings())
    assert load_settings(paths) == AppSettings()


def test_missing_file_loads_defaults(paths):
    assert load_settings(paths) == AppSettings()


def test_size_ids_span_buckets():
    s = AppSettings(size_from="SIZE_1_10", size_to="SIZE_51_200")
    assert s.size_ids() == (
        "form-input--companySizes--SIZE_1_10",
        "form-input--companySizes--SIZE_11_50",
        "form-input--companySizes--SIZE_51_200",
    )
    assert s.size_range() == (1, 200)
    assert s.size_labels() == ("1-10 employees", "11-50 employees", "51-200 employees")


def test_reversed_size_range_rejected():
    with pytest.raises(ValueError, match="Team size"):
        AppSettings(size_from="SIZE_51_200", size_to="SIZE_1_10").validate()


def test_unknown_size_bucket_rejected():
    with pytest.raises(ValueError, match="Team size"):
        AppSettings(size_from="SIZE_9").validate()


def test_out_of_range_new_per_run_rejected():
    with pytest.raises(ValueError, match="between 1 and 200"):
        AppSettings(new_per_run=201).validate()


def test_bad_browser_rejected():
    with pytest.raises(ValueError, match="Browser"):
        AppSettings(browser="firefox").validate()


def test_corrupt_file_loads_defaults(paths):
    paths.settings_file.write_text("{not json", encoding="utf-8")
    assert load_settings(paths) == AppSettings()


def test_bad_field_falls_back(paths):
    paths.settings_file.write_text(
        json.dumps({"new_per_run": "abc", "delay_seconds": 3, "people_pages": 999}),
        encoding="utf-8",
    )
    s = load_settings(paths)
    assert s.new_per_run == 25
    assert s.delay_seconds == 3.0
    assert s.people_pages == 2


def test_token_encrypted_on_disk(paths):
    token = "123456:ABC-secret-token"
    save_settings(paths, AppSettings(telegram_token=token, telegram_chat_id="42"))
    raw = paths.settings_file.read_text(encoding="utf-8")
    assert token not in raw
    loaded = load_settings(paths)
    assert loaded.telegram_token == token
    assert loaded.telegram_chat_id == "42"


def test_save_rejects_invalid(paths):
    with pytest.raises(ValueError):
        save_settings(paths, AppSettings(retries=9))
    assert not paths.settings_file.exists()


def test_public_dict_hides_token():
    data = AppSettings(telegram_token="secret").public_dict()
    assert data["telegram_token"] == "set"
    assert "secret" not in json.dumps(data)
    assert AppSettings().public_dict()["telegram_token"] == ""


def test_paths_live_under_home(paths, app_home):
    assert paths.home == app_home
    assert paths.apollo_db.is_relative_to(app_home)
    assert paths.wellfound_profile.is_dir()


def test_moved_data_folder_also_keeps_excel_files_out_of_documents(app_home):
    # Dev and smoke runs set STARTUP_FINDER_HOME; their Excel files must not land in the user's real folder.
    assert Path(AppSettings().exports_dir) == app_home / "Excel"


def test_apollo_api_key_encrypted_on_disk_and_hidden(paths):
    key = "fake-apollo-test-value"
    save_settings(paths, AppSettings(apollo_api_key=key))
    assert key not in paths.settings_file.read_text(encoding="utf-8")
    assert load_settings(paths).apollo_api_key == key
    data = AppSettings(apollo_api_key=key).public_dict()
    assert data["apollo_api_key"] == "set"
    assert key not in json.dumps(data)


def test_a_settings_file_from_before_the_credit_setting_was_removed_still_loads(paths):
    paths.settings_file.write_text(
        json.dumps({"new_per_run": 12, "credits_per_run": 5}), encoding="utf-8"
    )
    s = load_settings(paths)
    assert s.new_per_run == 12
    assert "credits_per_run" not in s.public_dict()
