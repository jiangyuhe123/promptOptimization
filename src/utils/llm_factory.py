"""Construct the LLM configured through Workbench System Setting."""

from langchain_openai import ChatOpenAI

from utils.config import get_settings


def _required_setting(value: str, environment_name: str) -> str:
    if not value:
        raise ValueError(f"{environment_name} is not configured")
    return value


def create_llm() -> ChatOpenAI:
    settings = get_settings()
    return ChatOpenAI(
        model=_required_setting(settings.llm_model, "LLM_MODEL"),
        temperature=0,
        api_key=settings.llm_api_key or "not-required",
        base_url=_required_setting(settings.llm_api_url, "LLM_API_URL"),
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )
