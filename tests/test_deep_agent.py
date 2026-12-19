"""Tests for prompt agent helpers and streaming without a live LLM."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agents.deep_agent import DeepAgent, extract_final_prompt
from schemas.response import StreamEventType
from services.prompt_skills import PromptSkill


def _skill() -> PromptSkill:
    return PromptSkill(
        id="demo",
        name="demo",
        description="示例",
        content="规范正文",
        path=Path("skills/demo/SKILL.md"),
    )


def _agent_without_llm() -> DeepAgent:
    with patch("agents.deep_agent.create_llm"), patch.object(DeepAgent, "_setup_agent"):
        agent = DeepAgent(skill=_skill())
    agent._agent = SimpleNamespace()
    return agent


def test_extract_final_prompt_stops_at_separator():
    text = "引导说明\n【最终提示词】\n第一段\n\n第二段\n\n---\n还可以调整光线。"
    assert extract_final_prompt(text) == "第一段\n\n第二段"


def test_extract_final_prompt_without_separator_keeps_body():
    assert extract_final_prompt("【最终提示词】\n正文") == "正文"


def test_extract_final_prompt_absent_marker():
    assert extract_final_prompt("还没有最终提示词") is None


def test_extract_final_prompt_uses_last_marker():
    text = "【最终提示词】\n旧版\n---\n【最终提示词】\n新版"
    assert extract_final_prompt(text) == "新版"


def test_system_prompt_embeds_skill_content():
    agent = _agent_without_llm()
    assert "规范正文" in agent._system_prompt
    assert "【最终提示词】" in agent._system_prompt


def test_invoke_stream_yields_done_with_final_prompt():
    agent = _agent_without_llm()
    output = "【最终提示词】\n第一段\n\n第二段\n\n---\n补充说明"
    agent._agent.invoke = lambda *args, **kwargs: {
        "messages": [SimpleNamespace(content=output)]
    }

    async def collect():
        return [event async for event in agent.invoke_stream("你好", session_id="t1")]

    events = asyncio.run(collect())
    done = [event for event in events if event.type == StreamEventType.DONE]
    assert len(done) == 1
    assert done[0].content == output
    assert done[0].metadata["final_prompt"] == "第一段\n\n第二段"
    assert done[0].metadata["skill_id"] == "demo"


def test_invoke_stream_reports_error():
    agent = _agent_without_llm()

    def boom(*args, **kwargs):
        raise RuntimeError("llm down")

    agent._agent.invoke = boom

    async def collect():
        return [event async for event in agent.invoke_stream("你好", session_id="t2")]

    events = asyncio.run(collect())
    assert events[-1].type == StreamEventType.ERROR
    assert "llm down" in events[-1].content


def test_invocation_messages_bootstrap_history_once():
    agent = _agent_without_llm()
    history = [
        {"role": "user", "content": "旧问题"},
        {"role": "assistant", "content": "旧回答"},
        {"role": "user", "content": "新问题"},
    ]
    messages = agent._invocation_messages("新问题", "s1", history)
    assert [m.content for m in messages] == ["旧问题", "旧回答", "新问题"]
    assert agent._invocation_messages("再来", "s1", None)[0].content == "再来"