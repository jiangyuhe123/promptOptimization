"""MCP server that exposes the prompt skills to other agents (stdio transport).

Run with ``python -m mcp_server`` (PYTHONPATH=src) or the installed
``prompt-mcp-server`` console script. LLM settings are read from the project
.env exactly like the web app.
"""

import asyncio
import logging
import sys
from typing import Any
from uuid import uuid4

from mcp.server.fastmcp import FastMCP

from agents.deep_agent import PromptAgentManager
from utils.config import get_settings

# The stdio transport owns stdout; logs must go to stderr or they corrupt the
# protocol. Do NOT call utils.setup_logging here (it logs to stdout).
logging.basicConfig(
    level=getattr(logging, get_settings().log_level.upper(), logging.INFO),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stderr)],
)
logger = logging.getLogger("prompt-mcp")

mcp = FastMCP(
    "prompt-skills",
    instructions=(
        "Skill-guided prompt optimization. Call list_prompt_skills to discover "
        "skills, then optimize_prompt with a skill_id and the user's raw idea. "
        "By default (autocomplete=true) the result is a complete, copy-ready "
        "prompt in final_prompt with no follow-up questions. Pass "
        "autocomplete=false for guided multi-turn refinement: the response then "
        "contains questions; answer them by calling optimize_prompt again with "
        "the same session_id."
    ),
)

_manager: PromptAgentManager | None = None


def _get_manager() -> PromptAgentManager:
    global _manager
    if _manager is None:
        _manager = PromptAgentManager()
    return _manager


@mcp.tool()
async def list_prompt_skills() -> dict[str, Any]:
    """List available prompt skills with id, name and descriptions.

    Use the returned ``id`` as ``skill_id`` in optimize_prompt. ``display_name``
    and ``description_i18n`` carry zh-CN/en labels for humans.
    """
    return {
        "skills": [
            skill.public_payload() for skill in _get_manager().registry.list_skills()
        ]
    }


@mcp.tool()
async def optimize_prompt(
    idea: str,
    skill_id: str,
    autocomplete: bool = True,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Optimize a raw idea into a production-ready prompt using a prompt skill.

    Args:
        idea: The user's raw idea or request, e.g. "一个小和尚在河边和青蛙对话".
            May also be a follow-up reply when reusing a session_id.
        skill_id: Skill to apply; get valid ids from list_prompt_skills.
        autocomplete: True (default) fills in reasonable defaults and returns a
            complete copy-ready prompt in one turn, without asking questions.
            False enables guided multi-turn Q&A: the response asks numbered
            questions instead; reply via another call with the same session_id.
        session_id: Reuse a previous session_id to continue that conversation
            (refine the prompt or answer questions). Omit to start a new one.

    Returns:
        Dict with session_id (reuse for follow-ups), skill_id, autocomplete,
        final_prompt (the copy-ready prompt, or null while still asking
        questions) and response (the full assistant reply in Markdown).
    """
    manager = _get_manager()
    if manager.registry.get(skill_id) is None:
        raise ValueError(
            f"Unknown skill_id: {skill_id}. Call list_prompt_skills for valid ids."
        )
    if not get_settings().llm_configured:
        raise ValueError(
            "LLM is not configured. Set LLM_API_URL, LLM_MODEL and LLM_API_KEY "
            "in the project .env file."
        )
    agent = await manager.get_agent(skill_id)
    sid = session_id or str(uuid4())
    logger.info(
        "MCP optimize_prompt | skill=%s | session=%s | autocomplete=%s",
        skill_id, sid, autocomplete,
    )
    result = await asyncio.to_thread(
        agent.invoke, idea, session_id=sid, autocomplete=autocomplete
    )
    if result.metadata.get("error"):
        raise RuntimeError(result.metadata["error"])
    return {
        "session_id": sid,
        "skill_id": skill_id,
        "autocomplete": autocomplete,
        "final_prompt": result.metadata.get("final_prompt"),
        "response": result.response,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
