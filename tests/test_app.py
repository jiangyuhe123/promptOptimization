"""API tests with a stubbed skill agent (no live LLM)."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

import app as app_module
from schemas.response import AgentResponse, StreamEvent, StreamEventType
from services.session_store import SessionStore

SKILL_ID = "z-image-turbo-prompt"


class StubAgent:
    def __init__(self):
        self.calls = []

    def invoke(self, message, session_id="default", history=None, autocomplete=False):
        self.calls.append((message, session_id, history, autocomplete))
        return AgentResponse(
            response=f"echo:{message}",
            metadata={"skill_id": SKILL_ID},
        )

    async def invoke_stream(self, message, session_id="default", history=None, autocomplete=False):
        self.calls.append((message, session_id, history, autocomplete))
        yield StreamEvent(type=StreamEventType.TEXT, content="思考中")
        yield StreamEvent(
            type=StreamEventType.DONE,
            content="【最终提示词】\n正文\n\n---\n说明",
            metadata={"skill_id": SKILL_ID, "final_prompt": "正文"},
        )

    async def clear_session(self, session_id):
        self.calls.append(("clear", session_id, None))


@pytest.fixture()
def client(tmp_path):
    stub = StubAgent()
    manager = SimpleNamespace(
        registry=app_module._get_agent_manager().registry,
        get_agent=AsyncMock(return_value=stub),
        clear_session=AsyncMock(side_effect=stub.clear_session),
        reset=lambda: None,
    )
    with (
        patch.object(app_module, "_agent_manager", manager),
        patch.object(app_module, "_session_store", SessionStore(tmp_path / "conversation")),
        patch.object(app_module, "_require_llm_configured", lambda: None),
    ):
        with TestClient(app_module.create_app()) as test_client:
            test_client.stub = stub
            yield test_client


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


def test_chat_forwards_autocomplete_flag(client):
    session = _create_session(client)
    # Autocomplete is ON by default: omitting the flag forwards True.
    client.post(
        "/api/chat",
        json={"message": "一只猫", "session_id": session["id"], "skill_id": SKILL_ID},
    )
    assert client.stub.calls[-1][3] is True

    # Explicitly turning it off enters multi-turn mode.
    client.post(
        "/api/chat",
        json={
            "message": "改成夜晚",
            "session_id": session["id"],
            "skill_id": SKILL_ID,
            "autocomplete": False,
        },
    )
    assert client.stub.calls[-1][3] is False


def test_chat_stream_forwards_autocomplete_flag(client):
    session = _create_session(client)
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={
            "message": "一只猫",
            "session_id": session["id"],
            "skill_id": SKILL_ID,
            "autocomplete": True,
        },
    ) as response:
        list(response.iter_lines())
    assert client.stub.calls[-1][3] is True


def test_delete_session_clears_agent_memory(client):
    session = _create_session(client)
    response = client.delete(f"/api/sessions/{session['id']}")
    assert response.status_code == 200
    assert client.get("/api/sessions").json()["sessions"] == []
    assert ("clear", session["id"], None) in client.stub.calls


def test_llm_not_configured_returns_503(client):
    session = _create_session(client)
    with patch.object(app_module, "_require_llm_configured", side_effect=app_module.HTTPException(
        status_code=503, detail=app_module._LLM_NOT_CONFIGURED_DETAIL
    )):
        response = client.post(
            "/api/chat",
            json={"message": "hi", "session_id": session["id"], "skill_id": SKILL_ID},
        )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "LLM_NOT_CONFIGURED"


def test_transcript_persisted_and_reloaded(client):
    session = _create_session(client)
    client.post(
        "/api/chat",
        json={"message": "一只猫", "session_id": session["id"], "skill_id": SKILL_ID},
    )
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[0]["content"] == "一只猫"
    assert messages[1]["content"] == "echo:一只猫"

    # A follow-up turn bootstraps agent history from the durable transcript.
    client.post(
        "/api/chat",
        json={"message": "改成夜晚", "session_id": session["id"], "skill_id": SKILL_ID},
    )
    history = client.stub.calls[-1][2]
    assert history[0] == {"role": "user", "content": "一只猫"}
    assert history[1] == {"role": "assistant", "content": "echo:一只猫"}


def test_stream_transcript_persisted_with_final_prompt(client):
    session = _create_session(client)
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"message": "一只猫", "session_id": session["id"], "skill_id": SKILL_ID},
    ) as response:
        list(response.iter_lines())
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["messages"]
    assert messages[-1]["final_prompt"] == "正文"
    assert client.get("/api/sessions").json()["sessions"][0]["title"] == "一只猫"


def test_static_frontend_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Prompt Studio" in response.text


def test_web_assets_revalidate_but_api_does_not(client):
    # UI assets must revalidate so a stale app.js can't outlive a server change
    # (e.g. the autocomplete default) and desync the toggle from the request.
    for path in ("/", "/app.js", "/i18n.js", "/styles.css"):
        assert client.get(path).headers.get("cache-control") == "no-cache"
    assert client.get("/api/skills").headers.get("cache-control") is None