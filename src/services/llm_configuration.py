"""Secure runtime LLM configuration persisted in the Agent .env file."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

import httpx

from schemas.requests import LLMModelsRequest, LLMSettingsUpdateRequest
from utils.config import Settings, get_settings

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_MANAGED_KEYS = ("LLM_SOURCE", "LLM_API_URL", "LLM_API_KEY", "LLM_MODEL")


class LLMConfigurationService:
    def __init__(self, env_path: Path | None = None) -> None:
        self.env_path = env_path or (_PROJECT_ROOT / ".env")

    @staticmethod
    def public_settings(settings: Settings | None = None) -> dict[str, Any]:
        current = settings or get_settings()
        return {
            "source": current.llm_source,
            "api_url": current.llm_api_url,
            "model": current.llm_model,
            "api_key_configured": bool(current.llm_api_key),
            "configured": current.llm_configured,
        }

    def snapshot(self) -> bytes | None:
        return self.env_path.read_bytes() if self.env_path.exists() else None

    @staticmethod
    def environment_snapshot() -> dict[str, str]:
        managed_keys = set(_MANAGED_KEYS)
        return {
            key: value
            for key, value in os.environ.items()
            if key.upper() in managed_keys
        }

    def restore(self, snapshot: bytes | None) -> None:
        if snapshot is None:
            self.env_path.unlink(missing_ok=True)
            return
        self._atomic_write(snapshot.decode("utf-8"))

    @staticmethod
    def restore_environment(snapshot: dict[str, str]) -> None:
        managed_keys = set(_MANAGED_KEYS)
        for key in list(os.environ):
            if key.upper() in managed_keys:
                os.environ.pop(key, None)
        os.environ.update(snapshot)

    def update(self, request: LLMSettingsUpdateRequest) -> None:
        current = get_settings()
        same_endpoint = (
            request.source == current.llm_source
            and request.api_url.rstrip("/") == current.llm_api_url.rstrip("/")
        )
        values = {
            "LLM_SOURCE": request.source,
            "LLM_API_URL": request.api_url.strip(),
            "LLM_MODEL": request.model.strip(),
        }
        if request.clear_api_key:
            values["LLM_API_KEY"] = ""
        elif request.api_key is not None and request.api_key.strip():
            values["LLM_API_KEY"] = request.api_key.strip()
        elif not same_endpoint:
            values["LLM_API_KEY"] = ""
        self._merge_values(values)
        managed_keys = set(_MANAGED_KEYS)
        for key in list(os.environ):
            if key.upper() in managed_keys:
                os.environ.pop(key, None)

    def discover_models(self, request: LLMModelsRequest) -> list[str]:
        current = get_settings()
        api_key = request.api_key.strip() if request.api_key and request.api_key.strip() else ""
        if (
            not api_key
            and request.source == current.llm_source
            and request.api_url.rstrip("/") == current.llm_api_url.rstrip("/")
        ):
            api_key = current.llm_api_key
        models_url = self._models_url(request.api_url)
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
            headers["api-key"] = api_key
        response = httpx.get(models_url, headers=headers, timeout=15.0)
        response.raise_for_status()
        models = self._parse_models(response.json())
        return sorted(set(models), key=str.lower)

    @staticmethod
    def _models_url(api_url: str) -> str:
        base = api_url.strip().rstrip("/")
        if base.lower().endswith("/models"):
            return base
        base = re.sub(r"/chat/completions$", "", base, flags=re.IGNORECASE)
        return f"{base}/models"

    @staticmethod
    def _parse_models(payload: Any) -> list[str]:
        if isinstance(payload, dict):
            candidates = payload.get("data", payload.get("models", payload.get("result", [])))
        else:
            candidates = payload
        if isinstance(candidates, dict):
            candidates = candidates.get("data", candidates.get("models", []))
        if not isinstance(candidates, list):
            return []
        models: list[str] = []
        for item in candidates:
            if isinstance(item, str) and item.strip():
                models.append(item.strip())
            elif isinstance(item, dict):
                model_id = item.get("id") or item.get("name") or item.get("model")
                if isinstance(model_id, str) and model_id.strip():
                    models.append(model_id.strip())
        return models

    def _merge_values(self, values: dict[str, str]) -> None:
        self.env_path.parent.mkdir(parents=True, exist_ok=True)
        lines = self.env_path.read_text(encoding="utf-8").splitlines() if self.env_path.exists() else []
        updated: list[str] = []
        remaining = dict(values)
        for line in lines:
            match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
            key = match.group(1) if match else None
            if key in remaining:
                updated.append(f"{key}={json.dumps(remaining.pop(key), ensure_ascii=False)}")
            else:
                updated.append(line)
        if remaining:
            if updated and updated[-1].strip():
                updated.append("")
            updated.append("# Managed by Workbench System Setting")
            for key in _MANAGED_KEYS:
                if key in remaining:
                    updated.append(f"{key}={json.dumps(remaining[key], ensure_ascii=False)}")
        self._atomic_write("\n".join(updated).rstrip() + "\n")

    def _atomic_write(self, content: str) -> None:
        self.env_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=".env.", dir=self.env_path.parent)
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as temporary_file:
                temporary_file.write(content)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.chmod(temporary_path, 0o600)
            os.replace(temporary_path, self.env_path)
            os.chmod(self.env_path, 0o600)
        finally:
            temporary_path.unlink(missing_ok=True)
