"""The ID lookup hash has its own key, never derived from the sign-in signing key (docs/DECISIONS.md D-PRIV-3)."""

import pytest
from pydantic import SecretStr, ValidationError

from app.core import config
from app.core.config import DEV_PAN_LOOKUP_KEY, Settings
from app.core.crypto import lookup_hash

PAN = "ABCDE1234F"  # fictitious, valid shape


def _settings(monkeypatch: pytest.MonkeyPatch, **kw: str) -> None:
    for k, v in kw.items():
        monkeypatch.setenv(f"CRM_{k.upper()}", v)
    config.get_settings.cache_clear()


def test_the_hash_follows_the_lookup_key_not_the_signing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        _settings(monkeypatch, pan_lookup_key="k" * 40, jwt_signing_key="a" * 40)
        first = lookup_hash(PAN)
        assert lookup_hash(" abcde1234f ") == first  # normalised
        _settings(monkeypatch, jwt_signing_key="b" * 40)
        assert lookup_hash(PAN) == first  # a new signing key changes nothing
        _settings(monkeypatch, pan_lookup_key="m" * 40)
        assert lookup_hash(PAN) != first
    finally:
        config.get_settings.cache_clear()


def _prod(**kw: object) -> Settings:
    base: dict[str, object] = {"env": "prod", "pdf_engine": "weasyprint", "fixed_today": None}
    return Settings(**(base | kw))  # type: ignore[arg-type]


def test_staging_and_prod_need_their_own_key() -> None:
    with pytest.raises(ValidationError, match="pan-lookup-key"):
        _prod(pan_lookup_key=SecretStr(DEV_PAN_LOOKUP_KEY))
    with pytest.raises(ValidationError, match="pan-lookup-key"):
        _prod(pan_lookup_key=SecretStr("short"))
    with pytest.raises(ValidationError, match="must not be the sign-in signing key"):
        _prod(pan_lookup_key=SecretStr("s" * 64), jwt_signing_key=SecretStr("s" * 64))
    assert _prod(pan_lookup_key=SecretStr("p" * 64), jwt_signing_key=SecretStr("j" * 64)).env == "prod"
