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


def test_extract_final_prompt_fallback_delivery_block_without_marker():
    body = "一只橘猫从沙发跳到窗台。" * 10
    text = f"时长和对话都记下了,我先写两句占位。\n\n【任务设定】\n5秒｜16:9\n\n【MiniMax H3 主提示词】\n{body}\n\n【防错约束】\n同一只猫。\n\n---\n想改随时说。"
    extracted = extract_final_prompt(text)
    assert extracted.startswith("【任务设定】")
    assert "【防错约束】" in extracted
    assert "想改随时说" not in extracted
    assert "占位" not in extracted


def test_extract_final_prompt_fallback_multi_segment_heading_sections():
    body = "清晨土路,两个男孩指着太阳争辩。" * 10
    text = f"## 【整体设定】\n角色与场景。\n\n## 【第1段｜10秒｜争辩】\n{body}\n\n---\n可以继续写第2段。"
    extracted = extract_final_prompt(text)
    assert extracted.startswith("## 【整体设定】")
    assert "【第1段｜10秒｜争辩】" in extracted
    assert "可以继续写" not in extracted


def test_extract_final_prompt_fallback_keeps_internal_rules_between_segments():
    body = "草庐内,诸葛亮在地图上划出三分。" * 8
    text = (
        f"## 【整体设定】\n角色与场景。\n\n---\n\n## 【第1段｜10秒｜定场】\n{body}\n\n"
        f"---\n\n【第2段｜12秒｜对策】\n{body}\n\n---\n\n**默认设定说明**:想调整随时说。"
    )
    extracted = extract_final_prompt(text)
    assert "【第1段｜10秒｜定场】" in extracted
    assert "【第2段｜12秒｜对策】" in extracted
    assert "默认设定说明" not in extracted


def test_extract_final_prompt_fallback_ignores_short_mention():
    assert extract_final_prompt("我会按【任务设定】的格式输出,先问你一个问题:时长多少?") is None


def test_marker_body_keeps_skill_sections_but_stops_at_plain_heading():
    text = "【最终提示词】\n【任务设定】\n5秒\n\n【主提示词】\n正文\n\n## 修改说明\n略"
    extracted = extract_final_prompt(text)
    assert "【任务设定】" in extracted and "【主提示词】" in extracted
    assert "修改说明" not in extracted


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