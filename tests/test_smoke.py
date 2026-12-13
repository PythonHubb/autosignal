from autosignal import config


def test_config_paths(monkeypatch):
    assert config.RAW_ZIP.exists()
    for k in ("HOST", "PORT", "USER", "PASSWORD", "FROM"):
        monkeypatch.delenv("SMTP_" + k, raising=False)
    assert config.smtp() is None
