import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_TIMEOUT_S"):
        monkeypatch.delenv(name, raising=False)


def load_settings() -> Settings:
    """Load settings from the environment only, never from the developer's real .env."""
    return Settings(_env_file=None)


def test_reads_values_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "secret-value")
    monkeypatch.setenv("OPENAI_MODEL", "other-model")

    settings = load_settings()

    assert settings.openai_api_key.get_secret_value() == "secret-value"
    assert settings.openai_model == "other-model"


def test_api_key_is_masked_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "secret-value")

    assert "secret-value" not in repr(load_settings())


@pytest.mark.parametrize("value", [None, ""], ids=["missing", "empty"])
def test_api_key_is_required(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    if value is not None:
        monkeypatch.setenv("OPENAI_API_KEY", value)

    with pytest.raises(ValidationError, match="openai_api_key|OPENAI_API_KEY"):
        load_settings()
