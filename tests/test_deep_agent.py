"""Tests for prompt agent helpers and streaming without a live LLM."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agents.deep_agent import (
    DeepAgent,
    _autocomplete_request,
    _interactive_request,
    autocomplete_mode,
    extract_final_prompt,
    request_system_prompt,
)
from langchain.agents.middleware import ModelRequest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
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


def test_extract_final_prompt_package_with_leading_heading_falls_back_to_full_body():
    # The 3D skill opens its deliverable with a Markdown heading and uses
    # internal rules; the single-prompt collector finds nothing, so the whole
    # post-marker package must still be returned for the copy card.
    text = (
        "【最终提示词】\n\n# 3D动画短片制作包\n\n> 可直接复制使用。\n\n---\n\n"
        "## 0. 执行顺序\n角色卡。\n\n---\n\n## 1. 分镜\nS01。\n\n---\n\n默认假设:16:9。"
    )
    extracted = extract_final_prompt(text)
    assert extracted is not None
    assert extracted.startswith("# 3D动画短片制作包")
    assert "## 1. 分镜" in extracted
    assert "【最终提示词】" not in extracted


def test_system_prompt_embeds_skill_content():
    agent = _agent_without_llm()
    # Both modes carry the skill spec and the copy marker, but are distinct prompts.
    assert "规范正文" in agent._interactive_system_prompt
    assert "【最终提示词】" in agent._interactive_system_prompt
    assert "规范正文" in agent._autocomplete_system_prompt
    assert "【最终提示词】" in agent._autocomplete_system_prompt
    assert agent._interactive_system_prompt != agent._autocomplete_system_prompt
    assert "多轮对话模式" in agent._interactive_system_prompt
    assert "自动完成模式" in agent._autocomplete_system_prompt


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


def test_autocomplete_request_appends_directive_only_when_enabled():
    request = ModelRequest(
        model=None,
        messages=[HumanMessage(content="旧想法"), AIMessage(content="旧回答"), HumanMessage(content="新想法")],
        system_message=SystemMessage(content="基础规范"),
    )
    assert _autocomplete_request(request) is request

    token = autocomplete_mode.set(True)
    try:
        modified = _autocomplete_request(request)
    finally:
        autocomplete_mode.reset(token)
    content = modified.system_message.content
    assert content.startswith("基础规范")
    assert "自动完成模式" in content
    assert "不要向用户提出任何问题" in content
    assert "【最终提示词】" in content
    # The note lands on the latest user message only, originals untouched.
    assert modified.messages[0].content == "旧想法"
    assert modified.messages[1].content == "旧回答"
    assert modified.messages[2].content.startswith("新想法")
    assert "自动完成模式已开启" in modified.messages[2].content
    assert request.messages[2].content == "新想法"
    assert request.system_message.content == "基础规范"


def test_autocomplete_request_preserves_multimodal_user_content():
    blocks = [
        {"type": "text", "text": "照着这张图改"},
        {"type": "image", "url": "https://example.com/a.png"},
    ]
    request = ModelRequest(
        model=None, messages=[HumanMessage(content=blocks)], system_message=None
    )
    token = autocomplete_mode.set(True)
    try:
        modified = _autocomplete_request(request)
    finally:
        autocomplete_mode.reset(token)
    new_blocks = modified.messages[0].content
    assert new_blocks[:2] == blocks
    assert "自动完成模式已开启" in new_blocks[-1]["text"]
    assert request.messages[0].content == blocks


def test_autocomplete_request_replaces_interactive_system_prompt_when_provided():
    request = ModelRequest(
        model=None,
        tools=[],
        system_message=SystemMessage(content="必须遵守:用编号列表向用户提问"),
        messages=[HumanMessage(content="想法")],
        response_format=None,
        tool_choice=None,
        state={},
        runtime=None,
        model_settings={},
    )
    replacement = "自动完成系统提示:禁止提问。<skill>规范正文</skill>"
    mode_token = autocomplete_mode.set(True)
    prompt_token = request_system_prompt.set(replacement)
    try:
        modified = _autocomplete_request(request)
    finally:
        autocomplete_mode.reset(mode_token)
        request_system_prompt.reset(prompt_token)
    content = modified.system_message.content
    # The interactive base workflow is dropped wholesale, not appended to.
    assert content == replacement
    assert "用编号列表向用户提问" not in content
    assert "自动完成模式已开启" in modified.messages[-1].content
    assert request_system_prompt.get() is None


def test_invoke_sets_request_system_prompt_per_mode():
    agent = _agent_without_llm()
    observed: list[str | None] = []

    def fake_invoke(payload, config=None):
        observed.append(request_system_prompt.get())
        return {"messages": [SimpleNamespace(content="ok")]}

    agent._agent.invoke = fake_invoke
    agent.invoke("你好", session_id="p1", autocomplete=True)
    assert observed[-1] == agent._autocomplete_system_prompt
    assert "禁止向用户提出任何问题" in agent._autocomplete_system_prompt
    assert "规范正文" in agent._autocomplete_system_prompt

    # Interactive mode swaps in its own complete prompt, not the autocomplete one.
    agent.invoke("你好", session_id="p2", autocomplete=False)
    assert observed[-1] == agent._interactive_system_prompt
    assert "多轮对话模式" in agent._interactive_system_prompt
    assert request_system_prompt.get() is None


def test_invoke_default_is_autocomplete():
    agent = _agent_without_llm()
    seen: list[tuple[bool, str | None]] = []

    def fake_invoke(payload, config=None):
        seen.append((autocomplete_mode.get(), request_system_prompt.get()))
        return {"messages": [SimpleNamespace(content="ok")]}

    agent._agent.invoke = fake_invoke
    agent.invoke("你好", session_id="d1")  # no autocomplete arg -> default ON
    assert seen == [(True, agent._autocomplete_system_prompt)]
    assert autocomplete_mode.get() is False
    assert request_system_prompt.get() is None


def test_interactive_request_uses_interactive_prompt_without_note():
    request = ModelRequest(
        model=None,
        messages=[HumanMessage(content="想法")],
        system_message=SystemMessage(content="自动完成系统提示:禁止提问"),
    )
    interactive = "多轮对话系统提示:可以提问。<skill>规范正文</skill>"
    prompt_token = request_system_prompt.set(interactive)
    try:
        modified = _interactive_request(request)  # autocomplete_mode defaults False
    finally:
        request_system_prompt.reset(prompt_token)
    assert modified.system_message.content == interactive
    # No one-shot note is injected in interactive mode.
    assert modified.messages[-1].content == "想法"
    assert "自动完成模式已开启" not in modified.messages[-1].content


def test_invoke_sets_autocomplete_mode_during_call_and_resets():
    agent = _agent_without_llm()
    seen = []

    def fake_invoke(payload, config=None):
        seen.append(autocomplete_mode.get())
        return {"messages": [SimpleNamespace(content="ok")]}

    agent._agent.invoke = fake_invoke
    agent.invoke("你好", session_id="a1", autocomplete=True)
    agent.invoke("你好", session_id="a2", autocomplete=False)
    assert seen == [True, False]
    assert autocomplete_mode.get() is False


def test_invoke_stream_propagates_autocomplete_mode_to_agent_thread():
    agent = _agent_without_llm()
    seen = []

    def fake_invoke(payload, config=None):
        seen.append(autocomplete_mode.get())
        return {"messages": [SimpleNamespace(content="ok")]}

    agent._agent.invoke = fake_invoke

    async def collect():
        return [
            event
            async for event in agent.invoke_stream("你好", session_id="a3", autocomplete=True)
        ]

    asyncio.run(collect())
    assert seen == [True]
    assert autocomplete_mode.get() is False