"""Request schemas for API endpoints."""

from typing import Literal, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator


class ChatHistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=16000)


class ChatContext(BaseModel):
    history: list[ChatHistoryMessage] = Field(default_factory=list, max_length=60)


class ChatRequest(BaseModel):
    message: str = Field(..., description="User message to the agent", min_length=1, max_length=16000)
    session_id: UUID = Field(..., description="Session ID for conversation isolation")
    skill_id: str = Field(..., min_length=1, max_length=120, description="Active prompt skill")
    context: Optional[ChatContext] = Field(
        default=None,
        description="Browser chat history used to bootstrap Agent memory after restart",
    )
    autocomplete: bool = Field(
        default=True,
        description="Default true: take the user's input and produce the final copyable prompt in one turn "
        "without questions. Set false to enter guided multi-turn dialogue.",
    )
    request_id: UUID = Field(default_factory=uuid4)


class SessionCreateRequest(BaseModel):
    skill_id: str = Field(..., min_length=1, max_length=120)
    title: str = Field(default="新的对话", min_length=1, max_length=120)


class LLMSettingsUpdateRequest(BaseModel):
    api_url: str = Field(..., min_length=1, max_length=2000)
    api_key: Optional[str] = Field(default=None, max_length=8000)
    clear_api_key: bool = False
    model: str = Field(..., min_length=1, max_length=255)

    @field_validator("api_url")
    @classmethod
    def validate_api_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if not normalized.lower().startswith(("http://", "https://")):
            raise ValueError("API URL must use HTTP or HTTPS")
        return normalized


class LLMModelsRequest(BaseModel):
    api_url: str = Field(..., min_length=1, max_length=2000)
    api_key: Optional[str] = Field(default=None, max_length=8000)

    @field_validator("api_url")
    @classmethod
    def validate_api_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if not normalized.lower().startswith(("http://", "https://")):
            raise ValueError("API URL must use HTTP or HTTPS")
        return normalized