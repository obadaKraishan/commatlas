import os
from pathlib import Path

import pytest

from commatlas import __version__
from commatlas.config import MissingKeyError, Paths, load_api_key, user_agent


def write_secrets(path: Path, text: str, mode: int = 0o600) -> Path:
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


def test_environment_wins(monkeypatch, tmp_path):
    secrets = write_secrets(tmp_path / "s.env", "OPENALEX_API_KEY=from-file\n")
    monkeypatch.setenv("COMMATLAS_SECRETS_FILE", str(secrets))
    monkeypatch.setenv("OPENALEX_API_KEY", "from-env")
    assert load_api_key() == "from-env"


def test_reads_only_the_named_key(monkeypatch, tmp_path):
    secrets = write_secrets(
        tmp_path / "s.env",
        "# comment\nexport OTHER_PROVIDER_KEY=should-not-load\n"
        'export OPENALEX_API_KEY="quoted-value"\nOPENALEX_API_KEY_OLD=nope\n',
    )
    monkeypatch.setenv("COMMATLAS_SECRETS_FILE", str(secrets))
    monkeypatch.delenv("OTHER_PROVIDER_KEY", raising=False)
    assert load_api_key() == "quoted-value"
    assert "OTHER_PROVIDER_KEY" not in os.environ
    assert "OPENALEX_API_KEY" not in os.environ


def test_missing_key_message_names_the_variable_only(monkeypatch, tmp_path):
    secrets = write_secrets(tmp_path / "s.env", "SOME_OTHER=secret-value-123\n")
    monkeypatch.setenv("COMMATLAS_SECRETS_FILE", str(secrets))
    with pytest.raises(MissingKeyError) as info:
        load_api_key()
    message = str(info.value)
    assert "OPENALEX_API_KEY" in message
    assert "secret-value-123" not in message


def test_missing_file_is_a_missing_key():
    with pytest.raises(MissingKeyError):
        load_api_key()


def test_warns_when_secrets_file_is_readable_by_others(monkeypatch, tmp_path, capsys):
    secrets = write_secrets(tmp_path / "s.env", "OPENALEX_API_KEY=abc\n", mode=0o644)
    monkeypatch.setenv("COMMATLAS_SECRETS_FILE", str(secrets))
    assert load_api_key() == "abc"
    err = capsys.readouterr().err
    assert "chmod 600" in err
    assert "abc" not in err


def test_user_agent_names_the_client_and_no_contact_by_default():
    agent = user_agent()
    assert agent.startswith(f"commatlas/{__version__} pyalex/")
    assert "@" not in agent and "(+" not in agent


def test_user_agent_contact_is_opt_in(monkeypatch):
    monkeypatch.setenv("COMMATLAS_CONTACT", "https://example.org/project")
    assert user_agent().endswith("(+https://example.org/project)")


def test_paths_follow_the_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("COMMATLAS_DATA_DIR", str(tmp_path / "d"))
    paths = Paths.default()
    assert paths.raw == tmp_path / "d" / "raw"
    assert paths.usage_log.name == "usage_log.csv"
    assert paths.journals.name == "journals.csv"
    assert paths.interim.name == "interim"
