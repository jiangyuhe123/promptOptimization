"""FastAPI application for the prompt optimization assistant."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator
from uuid import UUID, uuid4

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from agents.deep_agent import PromptAgentManager
from schemas.requests import (
    ChatRequest,
    LLMModelsRequest,
    LLMSettingsUpdateRequest,
    SessionCreateRequest,
)
from schemas.response import AgentResponse
from services.llm_configuration import LLMConfigurationService
from utils import setup_logging
from utils.config import get_settings
from utils.logger import get_logger

logger = get_logger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_WEB_DIR = _PROJECT_ROOT / "web"

_agent_manager: PromptAgentManager | None = None
_llm_configuration_service: LLMConfigurationService | None = None
_sessions: dict[str, dict[str, Any]] = {}
_agent_reconfigure_lock = asyncio.Lock()

_LLM_NOT_CONFIGURED_DETAIL = {
    "code": "LLM_NOT_CONFIGURED",
    "message": "尚未配置模型。请打开右上角「设置」,填写 API URL、API Key(如需要)和模型名称。",
}


def _get_agent_manager() -> PromptAgentManager:
    global _agent_manager
    if _agent_manager is None:
        _agent_manager = PromptAgentManager()
    return _agent_manager


def _get_llm_configuration_service() -> LLMConfigurationService:
    global _llm_configuration_service
    if _llm_configuration_service is None:
        _llm_configuration_service = LLMConfigurationService()
    return _llm_configuration_service


def _require_llm_configured() -> None:
    if not get_settings().llm_configured:
        raise HTTPException(status_code=503, detail=_LLM_NOT_CONFIGURED_DETAIL)


async def _get_skill_agent(skill_id: str):
    _require_llm_configured()
    try:
        return await _get_agent_manager().get_agent(skill_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"未知技能: {skill_id}") from None
    except Exception as e:
        logger.exception("Agent initialization failed | skill=%s", skill_id)
        raise HTTPException(
            status_code=503,
            detail={"code": "AGENT_INIT_FAILED", "message": f"Agent 初始化失败:{e}"},
        ) from e


def _require_session(session_id: UUID) -> dict[str, Any]:
    session = _sessions.get(str(session_id))
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在或已过期")
    return session


def _public_runtime_llm_settings() -> dict[str, Any]:
    return LLMConfigurationService.public_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    setup_logging()
    logger.info("Starting Prompt Optimization Assistant")
    skills = _get_agent_manager().registry.list_skills()
    logger.info("Loaded prompt skills: %s", [skill.id for skill in skills])
    if not get_settings().llm_configured:
        logger.warning("LLM is not configured; chat is disabled until settings are completed")
    try:
        yield
    finally:
        logger.info("Shutting down Prompt Optimization Assistant")


def create_app() -> FastAPI:
    app = FastAPI(title="Prompt Optimization Assistant", lifespan=lifespan)

    @app.get("/health", tags=["Health"])
    async def health_check():
        return {
            "status": "healthy",
            "llm_configured": get_settings().llm_configured,
        }

    @app.get("/api/skills", tags=["Skills"])
    async def list_skills():
        skills = _get_agent_manager().registry.list_skills()
        return {"skills": [skill.public_payload() for skill in skills]}

    @app.get("/api/sessions", tags=["Sessions"])
    async def list_sessions():
        sessions = sorted(
            _sessions.values(), key=lambda item: item["updated_at"], reverse=True
        )
        return {"sessions": sessions}

    @app.post("/api/sessions", tags=["Sessions"])
    async def create_session(request: SessionCreateRequest):
        skill = _get_agent_manager().registry.get(request.skill_id)
        if skill is None:
            raise HTTPException(status_code=404, detail=f"未知技能: {request.skill_id}")
        session_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        session = {
            "id": session_id,
            "skill_id": skill.id,
            "title": request.title,
            "created_at": now,
            "updated_at": now,
        }
        _sessions[session_id] = session
        return session

    @app.delete("/api/sessions/{session_id}", tags=["Sessions"])
    async def delete_session(session_id: UUID):
        _require_session(session_id)
        await _get_agent_manager().clear_session(str(session_id))
        _sessions.pop(str(session_id), None)
        return {"deleted": True}

    @app.get("/api/settings/llm", tags=["Settings"])
    async def get_llm_settings():
        return _public_runtime_llm_settings()

    @app.post("/api/settings/llm/models", tags=["Settings"])
    async def discover_llm_models(request: LLMModelsRequest):
        try:
            models = _get_llm_configuration_service().discover_models(request)
        except Exception as e:
            raise HTTPException(
                status_code=502,
                detail={"code": "MODEL_DISCOVERY_FAILED", "message": f"获取模型列表失败:{e}"},
            ) from e
        return {"models": models}

    @app.put("/api/settings/llm", tags=["Settings"])
    async def update_llm_settings(request: LLMSettingsUpdateRequest):
        service = _get_llm_configuration_service()
        env_snapshot = service.snapshot()
        environment_snapshot = service.environment_snapshot()
        async with _agent_reconfigure_lock:
            service.update(request)
            get_settings.cache_clear()
            try:
                _require_llm_configured()
            except HTTPException:
                service.restore(env_snapshot)
                service.restore_environment(environment_snapshot)
                get_settings.cache_clear()
                raise
            _get_agent_manager().reset()
        return _public_runtime_llm_settings()

    @app.post("/api/chat", response_model=AgentResponse, tags=["Chat"])
    async def chat_with_agent(request: ChatRequest):
        session = _require_session(request.session_id)
        agent = await _get_skill_agent(request.skill_id)
        history = (
            [message.model_dump() for message in request.context.history]
            if request.context
            else None
        )
        response = await asyncio.to_thread(
            agent.invoke,
            request.message,
            session_id=str(request.session_id),
            history=history,
        )
        session["updated_at"] = datetime.now(timezone.utc).isoformat()
        if session["title"] == "新的对话":
            session["title"] = request.message.strip()[:40]
        return response

    @app.post("/api/chat/stream", tags=["Chat"])
    async def chat_with_agent_stream(request: ChatRequest):
        session = _require_session(request.session_id)
        agent = await _get_skill_agent(request.skill_id)
        history = (
            [message.model_dump() for message in request.context.history]
            if request.context
            else None
        )

        async def event_generator():
            try:
                async for event in agent.invoke_stream(
                    request.message,
                    session_id=str(request.session_id),
                    history=history,
                ):
                    event_data: dict[str, Any] = {
                        "type": event.type.value,
                        "content": event.content,
                    }
                    if event.metadata:
                        event_data["metadata"] = event.metadata
                    if event.type.value == "done":
                        session["updated_at"] = datetime.now(timezone.utc).isoformat()
                        if session["title"] == "新的对话":
                            session["title"] = request.message.strip()[:40]
                    yield f"data: {json.dumps(event_data, ensure_ascii=False)}\n\n"
            except Exception as e:
                logger.error("Stream generation error: %s", e)
                error_event = {"type": "error", "content": str(e)}
                yield f"data: {json.dumps(error_event, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    if _WEB_DIR.is_dir():
        app.mount("/", StaticFiles(directory=_WEB_DIR, html=True), name="web")

    return app


class Application:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.app = create_app()

    def run(self) -> None:
        uvicorn.run(self.app, host=self.settings.api_host, port=self.settings.api_port)


def main() -> None:
    Application().run()


if __name__ == "__main__":
    main()