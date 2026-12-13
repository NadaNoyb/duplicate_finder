"""Tester for konfigurasjon og logging."""

from app.configuration import AppConfig, load_config, save_config


def test_load_config_defaults(tmp_path):
    config = load_config(data_dir=tmp_path)
    assert config.data_dir == tmp_path
    assert config.log_level == "INFO"
    assert config.database_path == tmp_path / "duplicate_finder.db"


def test_save_and_load_roundtrip(tmp_path):
    config = AppConfig(data_dir=tmp_path, log_level="DEBUG", log_max_bytes=42)
    save_config(config)

    loaded = load_config(data_dir=tmp_path)
    assert loaded.log_level == "DEBUG"
    assert loaded.log_max_bytes == 42


def test_config_file_contains_no_secrets(tmp_path):
    save_config(AppConfig(data_dir=tmp_path))
    text = (tmp_path / "config.ini").read_text(encoding="utf-8")
    assert "password" not in text.lower()