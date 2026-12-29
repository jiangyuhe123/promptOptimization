"""MCP server tests with a stubbed skill agent (no live LLM)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest

import mcp_server
from schemas.response import AgentResponse

SKILL_ID = "z-image-turbo-prompt"


class StubAgent:
    def __init__(self):
        self.calls = []

    def invoke(self, message, session_id="default", history=None, autocomplete=True):
        self.calls.append((message, session_id, history, autocomplete))
        return AgentResponse(
            response="【最终提示词】\n正文\n\n---\n说明",
            metadata={"skill_id": SKILL_ID, "final_prompt": "正文"},
        )


@pytest.fixture()
def stub_manager():
    stub = StubAgent()
    manager = SimpleNamespace(
        registry=mcp_server.PromptAgentManager().registry,
        get_agent=AsyncMock(return_value=stub),
    )
    with (
        patch.object(mcp_server, "_manager", manager),
        patch.object(
            mcp_server, "get_settings", lambda: SimpleNamespace(llm_configured=True)
        ),
    ):
        yield stub


async def test_tools_are_registered():
    names = {tool.name for tool in await mcp_server.mcp.list_tools()}
    assert {"list_prompt_skills", "optimize_prompt"} <= names


async def test_list_prompt_skills_returns_registry_payloads(stub_manager):
    skills = (await mcp_server.list_prompt_skills())["skills"]
    ids = {skill["id"] for skill in skills}
    assert SKILL_ID in ids
    assert "3d-animation-short-generator" in ids
    assert all({"id", "name", "description"} <= set(skill) for skill in skills)


async def test_optimize_prompt_defaults_to_autocomplete(stub_manager):
    result = await mcp_server.optimize_prompt("一只猫", SKILL_ID)
    assert stub_manager.calls == [("一只猫", result["session_id"], None, True)]
    assert result["final_prompt"] == "正文"
    assert result["autocomplete"] is True
    UUID(result["session_id"])  # a fresh session id is generated


async def test_optimize_prompt_reuses_session_and_forwards_flag(stub_manager):
    result = await mcp_server.optimize_prompt(
        "1-1-3", SKILL_ID, autocomplete=False, session_id="session-abc"
    )
    assert stub_manager.calls == [("1-1-3", "session-abc", None, False)]
    assert result["session_id"] == "session-abc"
    assert result["autocomplete"] is False


async def test_optimize_prompt_unknown_skill_raises(stub_manager):
    with pytest.raises(ValueError, match="Unknown skill_id"):
        await mcp_server.optimize_prompt("一只猫", "no-such-skill")
    assert stub_manager.calls == []


async def test_optimize_prompt_requires_llm_configuration(stub_manager):
    with (
        patch.object(
            mcp_server, "get_settings", lambda: SimpleNamespace(llm_configured=False)
        ),
        pytest.raises(ValueError, match="LLM is not configured"),
    ):
        await mcp_server.optimize_prompt("一只猫", SKILL_ID)
