"""FastAPI application for the prompt optimization assistant."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncGenerator
from uuid import UUID, uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from agents.deep_agent import PromptAgentManager, extract_final_prompt
from schemas.requests import (
    ChatRequest,
    LLMModelsRequest,
    LLMSettingsUpdateRequest,
    SessionCreateRequest,
)
from schemas.response import AgentResponse
from services.llm_configuration import LLMConfigurationService
from services.session_store import SessionStore
from utils import setup_logging
from utils.config import get_settings
from utils.logger import get_logger

logger = get_logger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_WEB_DIR = _PROJECT_ROOT / "web"

_agent_manager: PromptAgentManager | None = None
_llm_configuration_service: LLMConfigurationService | None = None
_session_store: SessionStore | None = None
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


def _get_session_store() -> SessionStore:
    global _session_store
    if _session_store is None:
        _session_store = SessionStore()
    return _session_store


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
    session = _get_session_store().get(str(session_id))
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在或已过期")
    return session


def _public_runtime_llm_settings() -> dict[str, Any]:
    return LLMConfigurationService.public_settings()


def _chat_history(request: ChatRequest) -> list[dict[str, str]] | None:
    """Prefer the durable server transcript; fall back to browser-provided context."""
    stored = _get_session_store().get_messages(str(request.session_id))
    if stored:
        return [
            {"role": message["role"], "content": message["content"]}
            for message in stored
            if message.get("role") in {"user", "assistant"} and message.get("content")
        ]
    if request.context:
        return [message.model_dump() for message in request.context.history]
    return None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    setup_logging()
    logger.info("Starting Prompt Optimization Assistant")
    skills = _get_agent_manager().registry.list_skills()
    logger.info("Loaded prompt skills: %s", [skill.id for skill in skills])
    pruned = _get_session_store().prune_empty()
    if pruned:
        logger.info("Pruned %s empty conversation(s) left by previous runs", pruned)
    if not get_settings().llm_configured:
        logger.warning("LLM is not configured; chat is disabled until settings are completed")
    try:
        yield
    finally:
        logger.info("Shutting down Prompt Optimization Assistant")


def create_app() -> FastAPI:
    app = FastAPI(title="Prompt Optimization Assistant", lifespan=lifespan)

    @app.middleware("http")
    async def revalidate_web_assets(request: Request, call_next):
        # Force the browser to revalidate the UI assets (HTML/JS/CSS) on every
        # load. Without this, a cached app.js can keep running after the server
        # changes (e.g. the autocomplete default), so the toggle and the request
        # body fall out of sync. StaticFiles still answers 304 when unchanged.
        response = await call_next(request)
        path = request.url.path
        if not path.startswith("/api") and path != "/health":
            response.headers["Cache-Control"] = "no-cache"
        return response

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
        return {"sessions": _get_session_store().list_sessions()}

    @app.post("/api/sessions", tags=["Sessions"])
    async def create_session(request: SessionCreateRequest):
        skill = _get_agent_manager().registry.get(request.skill_id)
        if skill is None:
            raise HTTPException(status_code=404, detail=f"未知技能: {request.skill_id}")
        return _get_session_store().create(str(uuid4()), skill.id, request.title)

    @app.get("/api/sessions/{session_id}/messages", tags=["Sessions"])
    async def get_session_messages(session_id: UUID):
        _require_session(session_id)
        messages = _get_session_store().get_messages(str(session_id))
        for message in messages:
            # Backfill copy-card data for replies saved before extraction
            # learned to recognize marker-less delivery blocks.
            if (
                message.get("role") == "assistant"
                and not message.get("final_prompt")
                and message.get("content")
            ):
                final_prompt = extract_final_prompt(message["content"])
                if final_prompt:
                    message["final_prompt"] = final_prompt
        return {"messages": messages}

    @app.delete("/api/sessions/{session_id}", tags=["Sessions"])
    async def delete_session(session_id: UUID):
        _require_session(session_id)
        await _get_agent_manager().clear_session(str(session_id))
        _get_session_store().delete(str(session_id))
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
        _require_session(request.session_id)
        agent = await _get_skill_agent(request.skill_id)
        history = _chat_history(request)
        response = await asyncio.to_thread(
            agent.invoke,
            request.message,
            session_id=str(request.session_id),
            history=history,
            autocomplete=request.autocomplete,
        )
        _get_session_store().append_messages(
            str(request.session_id),
            [
                {"role": "user", "content": request.message},
                {
                    "role": "assistant",
                    "content": response.response,
                    "final_prompt": response.metadata.get("final_prompt"),
                },
            ],
        )
        return response

    @app.post("/api/chat/stream", tags=["Chat"])
    async def chat_with_agent_stream(request: ChatRequest):
        _require_session(request.session_id)
        agent = await _get_skill_agent(request.skill_id)
        history = _chat_history(request)

        async def event_generator():
            try:
                async for event in agent.invoke_stream(
                    request.message,
                    session_id=str(request.session_id),
                    history=history,
                    autocomplete=request.autocomplete,
                ):
                    event_data: dict[str, Any] = {
                        "type": event.type.value,
                        "content": event.content,
                    }
                    if event.metadata:
                        event_data["metadata"] = event.metadata
                    if event.type.value == "done":
                        _get_session_store().append_messages(
                            str(request.session_id),
                            [
                                {"role": "user", "content": request.message},
                                {
                                    "role": "assistant",
                                    "content": event.content,
                                    "final_prompt": event.metadata.get("final_prompt"),
                                },
                            ],
                        )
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