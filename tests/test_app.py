"""API tests with a stubbed skill agent (no live LLM)."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

import app as app_module
from schemas.response import AgentResponse, StreamEvent, StreamEventType

SKILL_ID = "z-image-turbo-prompt"


class StubAgent:
    def __init__(self):
        self.calls = []

    def invoke(self, message, session_id="default", history=None):
        self.calls.append((message, session_id, history))
        return AgentResponse(
            response=f"echo:{message}",
            metadata={"skill_id": SKILL_ID},
        )

    async def invoke_stream(self, message, session_id="default", history=None):
        self.calls.append((message, session_id, history))
        yield StreamEvent(type=StreamEventType.TEXT, content="思考中")
        yield StreamEvent(
            type=StreamEventType.DONE,
            content="【最终提示词】\n正文\n\n---\n说明",
            metadata={"skill_id": SKILL_ID, "final_prompt": "正文"},
        )

    async def clear_session(self, session_id):
        self.calls.append(("clear", session_id, None))


@pytest.fixture()
def client():
    app_module._sessions.clear()
    stub = StubAgent()
    manager = SimpleNamespace(
        registry=app_module._get_agent_manager().registry,
        get_agent=AsyncMock(return_value=stub),
        clear_session=AsyncMock(side_effect=stub.clear_session),
        reset=lambda: None,
    )
    with (
        patch.object(app_module, "_agent_manager", manager),
        patch.object(app_module, "_require_llm_configured", lambda: None),
    ):
        with TestClient(app_module.create_app()) as test_client:
            test_client.stub = stub
            yield test_client
    app_module._sessions.clear()


def _create_session(client, skill_id=SKILL_ID):
    response = client.post("/api/sessions", json={"skill_id": skill_id})
    assert response.status_code == 200
    return response.json()


def test_health_and_skills(client):
    assert client.get("/health").json()["status"] == "healthy"
    skills = client.get("/api/skills").json()["skills"]
    assert any(skill["id"] == SKILL_ID for skill in skills)


def test_create_session_rejects_unknown_skill(client):
    response = client.post("/api/sessions", json={"skill_id": "nope"})
    assert response.status_code == 404


def test_chat_requires_existing_session(client):
    response = client.post(
        "/api/chat",
        json={
            "message": "你好",
            "session_id": "00000000-0000-0000-0000-000000000000",
            "skill_id": SKILL_ID,
        },
    )
    assert response.status_code == 404


def test_chat_roundtrip_and_title_update(client):
    session = _create_session(client)
    response = client.post(
        "/api/chat",
        json={"message": "一只猫在窗台上", "session_id": session["id"], "skill_id": SKILL_ID},
    )
    assert response.status_code == 200
    assert response.json()["response"] == "echo:一只猫在窗台上"
    assert client.stub.calls[0][1] == session["id"]

    sessions = client.get("/api/sessions").json()["sessions"]
    assert sessions[0]["title"] == "一只猫在窗台上"


def test_chat_stream_emits_final_prompt_metadata(client):
    session = _create_session(client)
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"message": "一只猫", "session_id": session["id"], "skill_id": SKILL_ID},
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        events = [
            json.loads(line.removeprefix("data: "))
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]
    assert [event["type"] for event in events] == ["text", "done"]
    assert events[-1]["metadata"]["final_prompt"] == "正文"


def test_delete_session_clears_agent_memory(client):
    session = _create_session(client)
    response = client.delete(f"/api/sessions/{session['id']}")
    assert response.status_code == 200
    assert client.get("/api/sessions").json()["sessions"] == []
    assert ("clear", session["id"], None) in client.stub.calls


def test_llm_not_configured_returns_503():
    app_module._sessions.clear()
    with TestClient(app_module.create_app()) as test_client:
        with patch.object(app_module, "_require_llm_configured", side_effect=app_module.HTTPException(
            status_code=503, detail=app_module._LLM_NOT_CONFIGURED_DETAIL
        )):
            session = test_client.post("/api/sessions", json={"skill_id": SKILL_ID}).json()
            response = test_client.post(
                "/api/chat",
                json={"message": "hi", "session_id": session["id"], "skill_id": SKILL_ID},
            )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "LLM_NOT_CONFIGURED"
    app_module._sessions.clear()


def test_static_frontend_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Prompt Studio" in response.text