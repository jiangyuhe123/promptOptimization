"""Tests for UI-driven LLM configuration persisted to the local .env file."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import app as app_module
from schemas.requests import LLMSettingsUpdateRequest
from services.llm_configuration import LLMConfigurationService
from services.session_store import SessionStore
from utils.config import Settings, get_settings


@pytest.fixture()
def env_path(tmp_path):
    return tmp_path / ".env"


def _service(env_path):
    return LLMConfigurationService(env_path=env_path)


def _settings(**overrides):
    base = {
        "llm_api_url": "https://api.example.com/v1",
        "llm_api_key": "old-key",
        "llm_model": "model-a",
    }
    base.update(overrides)
    return Settings(**base)


def test_update_writes_env_without_llm_source(env_path):
    service = _service(env_path)
    with patch("services.llm_configuration.get_settings", return_value=_settings()):
        service.update(LLMSettingsUpdateRequest(
            api_url="https://new.example.com/v1",
            api_key="new-key",
            model="model-b",
        ))
    content = env_path.read_text(encoding="utf-8")
    assert 'LLM_API_URL="https://new.example.com/v1"' in content
    assert 'LLM_API_KEY="new-key"' in content
    assert 'LLM_MODEL="model-b"' in content
    assert "LLM_SOURCE" not in content


def test_update_keeps_key_when_endpoint_unchanged(env_path):
    service = _service(env_path)
    with patch("services.llm_configuration.get_settings", return_value=_settings()):
        service.update(LLMSettingsUpdateRequest(
            api_url="https://api.example.com/v1/",
            model="model-b",
        ))
    content = env_path.read_text(encoding="utf-8")
    assert "LLM_API_KEY" not in content  # untouched, existing value stays in env


def test_update_clears_key_when_endpoint_changes_without_new_key(env_path):
    service = _service(env_path)
    with patch("services.llm_configuration.get_settings", return_value=_settings()):
        service.update(LLMSettingsUpdateRequest(
            api_url="https://other.example.com/v1",
            model="model-b",
        ))
    assert 'LLM_API_KEY=""' in env_path.read_text(encoding="utf-8")


def test_update_preserves_unmanaged_env_lines(env_path):
    env_path.write_text("API_PORT=9000\nLLM_MODEL=\"old\"\n", encoding="utf-8")
    service = _service(env_path)
    with patch("services.llm_configuration.get_settings", return_value=_settings()):
        service.update(LLMSettingsUpdateRequest(
            api_url="https://api.example.com/v1",
            model="model-b",
        ))
    content = env_path.read_text(encoding="utf-8")
    assert "API_PORT=9000" in content
    assert 'LLM_MODEL="model-b"' in content
    assert 'LLM_MODEL="old"' not in content


def test_public_settings_has_no_source():
    payload = LLMConfigurationService.public_settings(_settings())
    assert payload == {
        "api_url": "https://api.example.com/v1",
        "model": "model-a",
        "api_key_configured": True,
        "configured": True,
    }


def test_settings_api_roundtrip(tmp_path, env_path):
    service = _service(env_path)
    store = SessionStore(tmp_path / "conversation")
    # Isolate from the developer's real .env / exported environment.
    fake_settings = Settings(
        llm_api_url="https://api.example.com/v1",
        llm_api_key="secret",
        llm_model="model-x",
    )
    with (
        patch.object(app_module, "_llm_configuration_service", service),
        patch.object(app_module, "_session_store", store),
        patch.object(app_module, "get_settings", return_value=fake_settings),
        patch("services.llm_configuration.get_settings", return_value=fake_settings),
    ):
        with TestClient(app_module.create_app()) as client:
            response = client.put("/api/settings/llm", json={
                "api_url": "https://api.example.com/v1",
                "api_key": "secret",
                "model": "model-x",
            })
            assert response.status_code == 200
            body = response.json()
            assert body["configured"] is True
            assert body["model"] == "model-x"
            assert "source" not in body

            fetched = client.get("/api/settings/llm").json()
            assert fetched["api_url"] == "https://api.example.com/v1"
            assert fetched["api_key_configured"] is True

    content = env_path.read_text(encoding="utf-8")
    assert 'LLM_MODEL="model-x"' in content
    assert "LLM_SOURCE" not in content
    get_settings.cache_clear()