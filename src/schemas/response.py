"""Pydantic response schemas for the prompt optimization assistant."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class AgentResponse(BaseModel):
    response: str = Field(..., description="Agent's response")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")


class StreamEventType(str, Enum):
    THINKING = "thinking"
    TEXT = "text"
    DONE = "done"
    ERROR = "error"


class StreamEvent(BaseModel):
    type: StreamEventType
    content: str = Field(default="")
    metadata: dict[str, Any] = Field(default_factory=dict)