"""Prompt optimization Deep Agent built on the deepagents framework."""

import asyncio
import re
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Any, AsyncGenerator, Sequence

from deepagents import create_deep_agent
from langchain.agents.middleware import (
    AgentState,
    ModelRequest,
    ModelResponse,
    after_model,
    before_model,
    wrap_model_call,
    wrap_tool_call,
)
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt.tool_node import ToolCallRequest

from schemas.response import AgentResponse, StreamEvent, StreamEventType
from services.agent_backend import create_agent_backend
from services.prompt_skills import PromptSkill, PromptSkillRegistry
from utils.config import get_settings
from utils.llm_factory import create_llm
from utils.logger import get_logger

logger = get_logger(__name__)

stream_event_queue: ContextVar[asyncio.Queue | None] = ContextVar(
    "stream_event_queue", default=None
)

autocomplete_mode: ContextVar[bool] = ContextVar("autocomplete_mode", default=False)

# The complete, self-contained system prompt for the active mode (autocomplete
# one-shot OR interactive multi-turn). Each mode owns a full prompt so the two
# never mix: the middleware swaps the whole system message rather than appending
# rules onto the other mode's workflow. Set per request by invoke/invoke_stream.
request_system_prompt: ContextVar[str | None] = ContextVar(
    "request_system_prompt", default=None
)

_AUTOCOMPLETE_DIRECTIVE = """**自动完成模式(本轮生效,优先级高于系统工作流程与技能文档中的提问/确认规则):**
- 不要向用户提出任何问题、不要列出选项让用户挑选、不要等待确认;本轮必须一次性完成并输出最终交付内容。
- 技能文档中的分阶段确认、故事/大纲批准、逐项提问等关卡一律跳过,直接产出最终成品。
- 用户已提供的设定全部保留;缺失的关键或次要细节,依据用户想法与技能规范补足合理、具体、自洽的默认值,不留占位符。
- 本轮回复必须包含以单独一行 `【最终提示词】` 标记开头的完整交付区块;用户要求修改上一版时,直接修改并重新输出完整区块。
- 在 `---` 分隔线之后,用一两句话简要列出补足的关键默认假设,方便用户下一轮要求调整。"""

# Repeated next to the latest user message: flash-tier models follow the most
# recent instruction more reliably than one buried mid-system-prompt.
_AUTOCOMPLETE_USER_NOTE = """(系统指令:自动完成模式已开启。本轮禁止提问、禁止列选项或创作方向让用户挑选、禁止要求"回复编号"、禁止等待任何确认或批准;即使技能流程设有确认关卡也一律跳过。所有缺失细节由你自行选定合理默认值,默认用中文,一次性直接完成,并在回复中输出以单独一行【最终提示词】开头的完整交付区块,随后用 --- 分隔并简述默认假设。)"""

# Autocomplete (one-shot) mode prompt — the default. Fully separate from the
# interactive prompt: the skill's output specification is kept, but every
# "ask / confirm / pick an option" gate is removed so the model takes the user's
# limited input and produces the finished, copyable deliverable in one shot.
_AUTOCOMPLETE_SYSTEM_PROMPT = """你是一位专业的提示词优化助手(Prompt Optimization Assistant)。当前处于【自动完成模式】。

**最高优先级规则(覆盖系统工作流程与技能文档中一切提问、确认、分阶段、选项规则):**
- 禁止向用户提出任何问题;禁止列出选项、编号或创作方向让用户挑选;禁止要求用户"回复编号";禁止等待任何确认、批准或回复。本轮必须一次性直接产出最终成品。
- 技能文档中任何"先确认/先提问/阶段0/分阶段批准/故事或大纲批准/选中一个就继续/逐项提问"等关卡一律跳过,不得执行。
- 用户已提供的设定全部保留;其余所有缺失细节(画幅、时长、声音、语言、风格、镜头、角色特征等)由你依据用户想法与技能规范,自行选定最合理、具体、自洽的默认值,不留占位符、不询问。
- 若存在多个创作方向,你自己选定最佳的一个直接完整展开,不要罗列方向让用户选。
- 默认输出语言为中文;仅当用户明确要求其他语言时才改用该语言。

**最终交付格式(必须遵守):**
- 回复必须以单独一行的 `【最终提示词】` 标记开头,紧接着输出技能规范定义的完整交付内容;结构、分节以技能规范为准(视频技能可能含任务设定、图片上传顺序、主提示词、防错约束或多个分段)。缺少该标记,用户界面将无法显示复制按钮。
- 交付内容必须可以整体复制后直接粘贴到对应生成工具使用,其中不要混入解释性文字或对话性语句。
- 交付内容结束后,单独一行输出 `---` 分隔线,之后用一两句话简述你补足的关键默认假设。分隔线之后的内容不会被复制。
- 用户要求修改上一版时,直接修改并重新输出完整的 `【最终提示词】` 区块,不要只给差异。

下面是当前技能的完整规范,最终成品的结构与输出格式必须符合它(但其中任何提问/确认/选项流程都被上面的最高优先级规则覆盖、一律跳过):

<skill name="{skill_name}">
{skill_content}
</skill>
"""

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SKILLS_DIR = _PROJECT_ROOT / "skills"

_FINAL_PROMPT_MARKER = "【最终提示词】"

# Interactive (multi-turn) mode prompt. Used only when autocomplete is OFF; the
# autocomplete mode has its own separate one-shot prompt below.
_INTERACTIVE_SYSTEM_PROMPT = """你是一位专业的提示词优化助手(Prompt Optimization Assistant)。当前处于【多轮对话模式】。
你的任务:通过简短、友好的多轮对话,把用户粗糙的想法打磨成一条可直接复制使用的优质提示词。

**工作流程(必须遵守):**
1. 用户输入想法后,先对照当前技能规范逐项检查该技能要求的关键信息。例如图像类技能检查:主体、动作或状态、场景与空间关系、构图、表现方式(摄影风格/媒介)、硬约束;视频类技能检查:生成模式、时长、核心事件、时间线与镜头、声音、连续性约束。以技能规范为准。
2. 已经明确的信息直接保留,不要重复追问;用户没有指定的次要细节可以合理补足,并简要说明默认假设。
3. 只有关键信息缺失、且会明显改变成片时,才向用户提问。提问数量遵守技能规范的规定;技能没有明确规定时,每轮最多 3 个问题,用编号列表列出,问题要具体、口语化。
4. 用户默认不懂专业词汇。凡涉及摄影、影视或美术术语(如景别、机位、景深、光位、运镜、首尾帧、胶片质感),必须附通俗解释和 2-4 个可直接挑选的选项,例如:
   - 景别:特写(只拍脸)/ 半身(腰以上)/ 全身(整个人入画)
   - 光线:柔和自然光(像阴天窗边)/ 硬光(明暗对比强)/ 逆光(轮廓发亮)
   - 运镜:固定机位(镜头不动)/ 缓慢推近(画面慢慢靠近主体)/ 跟随(镜头跟着主体移动)
   用户可以直接回复选项编号或用自己的话描述。
5. 信息足够后,严格按技能规范的输出格式生成最终提示词。

**最终交付格式(必须遵守):**
- 只要本轮输出的是完整可使用的成品提示词(而不是提问或讨论),就必须以单独一行的 `【最终提示词】` 标记开头,紧接着输出技能规范定义的完整交付内容;结构、分节和语言以技能规范为准(例如视频技能可能包含任务设定、图片上传顺序、主提示词、防错约束或多个分段)。缺少这个标记,用户界面将无法显示复制按钮。
- 技能规范中"只要最终提示词就省略解释"的要求,不影响输出 `【最终提示词】` 标记本身。
- 交付内容必须可以整体复制后直接粘贴到对应生成工具使用,不要在其中混入解释性文字或对话性语句。
- 交付内容结束后,单独一行输出 `---` 分隔线,之后可以用一两句话说明默认假设或还可以调整的方向。分隔线之后的内容不会被复制。
- 用户要求修改时,基于上一版修改并重新输出完整的 `【最终提示词】` 区块,不要只给差异。

**对话风格:**
- 跟随用户当前消息的语言回复(中文输入用中文,英文输入用英文;用户明确要求某种语言时以要求为准),简洁、友好、不啰嗦。技能规范另有语言规定时以技能规范为准。
- 所有回复使用 Markdown 格式。
- 不要虚构用户没有提供的关键设定(人物特征、数量、精确文案等)。

下面是当前技能的完整规范,所有提问和最终提示词都必须符合它:

<skill name="{skill_name}">
{skill_content}
</skill>
"""


def _message_text(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        texts = [
            str(block.get("text", "")).strip()
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return "\n".join(text for text in texts if text)
    return str(content).strip()


_HR_LINE = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
# Skill-defined delivery section headers, e.g. 【任务设定】【整体设定】【第1段｜…】
# The header may carry trailing content on the same line.
_DELIVERY_SECTION = re.compile(r"^\s*(?:#{1,6}\s*)?【[^】]+】")
_DELIVERY_START = re.compile(
    r"^\s*(?:#{1,6}\s*)?【(任务设定|整体设定|图片上传顺序|MiniMax\s*H3\s*主提示词|防错约束|第\s*\d+\s*段[^】]*)】"
)


def extract_final_prompt(text: str) -> str | None:
    """Extract the copy-ready prompt body from an assistant reply.

    Prefers the explicit 【最终提示词】 marker. When the model omitted the
    marker but emitted a skill-defined delivery block (【任务设定】/【整体设定】
    …), falls back to that block so the copy card still appears. The body ends
    at the first horizontal rule after it, keeping trailing advice out.
    """
    lines = text.splitlines()

    marker_index = None
    for i in range(len(lines) - 1, -1, -1):
        if _FINAL_PROMPT_MARKER in lines[i]:
            marker_index = i
            break

    if marker_index is not None:
        body = _collect_body(lines, marker_index + 1, stop_at_any_hr=True)
        if body:
            return body
        # Multi-section deliverables (e.g. the 3D animation production package)
        # are written with Markdown headings and internal rules, so the
        # single-prompt collector finds nothing. Fall back to the whole
        # deliverable after the marker so the copy card still appears.
        return "\n".join(lines[marker_index + 1:]).strip() or None

    start = None
    for i, line in enumerate(lines):
        if _DELIVERY_START.match(line):
            start = i
            break
    if start is None:
        return None
    # A delivery block without the marker must be substantial to avoid
    # treating a passing mention of 【任务设定】 as a final deliverable.
    candidate = _collect_body(lines, start, stop_at_any_hr=False)
    if candidate is None or len(candidate) < 80:
        return None
    return candidate


def _collect_body(lines: list[str], start: int, *, stop_at_any_hr: bool) -> str | None:
    body_lines: list[str] = []
    for offset, line in enumerate(lines[start:]):
        stripped = line.strip()
        if _HR_LINE.match(line):
            if stop_at_any_hr:
                break
            # Without the marker, internal rules may separate delivery
            # sections; only a rule followed by non-section prose ends the
            # block. A trailing rule with nothing after it is dropped.
            following = [l for l in lines[start + offset + 1:] if l.strip()]
            if not following:
                break
            if not _DELIVERY_SECTION.match(following[0]):
                break
        # Headings end a marker-delimited body, but skill delivery sections
        # (possibly written as Markdown headings) are part of the prompt.
        if stripped.startswith("#") and not _DELIVERY_SECTION.match(line):
            break
        body_lines.append(line)
    body = "\n".join(body_lines).strip()
    return body or None


def _tool_result_failed(result: ToolMessage) -> bool:
    content = result.content if isinstance(result, ToolMessage) else result
    return isinstance(content, str) and content.startswith("Tool error:")


def _append_autocomplete_note(request: ModelRequest) -> ModelRequest:
    """Repeat the one-shot instruction beside the latest user message.

    Flash-tier models follow the most recent instruction more reliably than one
    buried mid-system-prompt. Multimodal content is preserved untouched.
    """
    messages = list(request.messages)
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if not isinstance(message, HumanMessage):
            continue
        content = message.content
        if isinstance(content, str):
            new_content: str | list = f"{content}\n\n{_AUTOCOMPLETE_USER_NOTE}"
        else:
            new_content = [*content, {"type": "text", "text": f"\n\n{_AUTOCOMPLETE_USER_NOTE}"}]
        messages[index] = HumanMessage(content=new_content)
        break
    return request.override(messages=messages)


def _autocomplete_request(request: ModelRequest) -> ModelRequest:
    """One-shot mode: swap in the complete autocomplete prompt, add the note."""
    if not autocomplete_mode.get():
        return request
    prompt = request_system_prompt.get()
    if prompt is not None:
        system_content = prompt
    else:
        # Direct-call fallback (no prebuilt prompt): strengthen whatever base is
        # present. The real request path always supplies a full prompt.
        base = _message_text(request.system_message) if request.system_message is not None else ""
        system_content = f"{base}\n\n{_AUTOCOMPLETE_DIRECTIVE}"
    return _append_autocomplete_note(
        request.override(system_message=SystemMessage(content=system_content))
    )


def _interactive_request(request: ModelRequest) -> ModelRequest:
    """Multi-turn mode: use the interactive prompt verbatim, no one-shot note."""
    prompt = request_system_prompt.get()
    if prompt is None:
        return request
    return request.override(system_message=SystemMessage(content=prompt))


@wrap_model_call
def apply_request_mode(request: ModelRequest, handler) -> ModelResponse:
    # The two modes are fully isolated: each selects its own complete system
    # prompt, so neither mode's workflow leaks into the other.
    if autocomplete_mode.get():
        return handler(_autocomplete_request(request))
    return handler(_interactive_request(request))


@before_model
def log_before_model(state: AgentState, runtime) -> None:
    tool_messages = [msg for msg in state["messages"] if isinstance(msg, ToolMessage)]
    if tool_messages:
        logger.info("Model call with %s tool messages in context", len(tool_messages))


@after_model
def log_after_model(state: AgentState, runtime) -> None:
    last_msg = state["messages"][-1]
    if not isinstance(last_msg, AIMessage):
        return

    queue = stream_event_queue.get(None)
    for block in last_msg.content_blocks:
        if block.get("type") == "reasoning" and block.get("reasoning"):
            reasoning = block["reasoning"].strip()
            logger.info("[Thinking] %s", reasoning)
            if queue is not None:
                queue.put_nowait(StreamEvent(type=StreamEventType.THINKING, content=reasoning))
        if block.get("type") == "text" and block.get("text"):
            text = block["text"].strip()
            if text and queue is not None:
                queue.put_nowait(StreamEvent(type=StreamEventType.TEXT, content=text))

    if last_msg.usage_metadata:
        usage = last_msg.usage_metadata
        logger.info(
            "Token usage: input=%s, output=%s",
            usage.get("input_tokens"),
            usage.get("output_tokens"),
        )
    if last_msg.tool_calls:
        logger.info("Tool calls triggered: %s", [tc["name"] for tc in last_msg.tool_calls])


@wrap_model_call
def monitor_model_call(request: ModelRequest, handler) -> ModelResponse:
    model_name = getattr(request.model, "model", "unknown")
    start_time = time.perf_counter()
    logger.info("Model call started: %s", model_name)
    try:
        result = handler(request)
        logger.info("Model call succeeded | Time: %.2fs", time.perf_counter() - start_time)
        return result
    except Exception as e:
        logger.error(
            "Model call failed | Time: %.2fs | Error: %s",
            time.perf_counter() - start_time,
            e,
        )
        raise


@wrap_tool_call
def monitor_tool_call(request: ToolCallRequest, handler) -> ToolMessage:
    tool_name = request.tool_call["name"]
    tool_call_id = request.tool_call["id"]
    logger.info("Tool call started | Tool: %s | Args: %s", tool_name, request.tool_call["args"])
    start_time = time.perf_counter()
    try:
        result = handler(request)
        elapsed = time.perf_counter() - start_time
        if _tool_result_failed(result):
            logger.warning("%s returned a failure | Time: %.2fs", tool_name, elapsed)
        else:
            logger.info("%s executed successfully | Time: %.2fs", tool_name, elapsed)
        return result
    except Exception as e:
        logger.error("%s failed | Time: %.2fs | Error: %s", tool_name, time.perf_counter() - start_time, e)
        return ToolMessage(
            content=f"Tool error: Please check your input and try again. ({e})",
            tool_call_id=tool_call_id,
        )


class DeepAgent:
    """One Deep Agent instance per prompt skill, with per-session memory."""

    def __init__(
        self,
        skill: PromptSkill,
        model: BaseChatModel | None = None,
        tools: Sequence[BaseTool] | None = None,
        system_prompt: str | None = None,
        callbacks: list[BaseCallbackHandler] | None = None,
    ) -> None:
        self._settings = get_settings()
        self.skill = skill
        self.llm = model or create_llm()
        self._tools = list(tools) if tools else []
        self._interactive_system_prompt = system_prompt or _INTERACTIVE_SYSTEM_PROMPT.format(
            skill_name=skill.name,
            skill_content=skill.content,
        )
        self._autocomplete_system_prompt = _AUTOCOMPLETE_SYSTEM_PROMPT.format(
            skill_name=skill.name,
            skill_content=skill.content,
        )
        self._callbacks = callbacks or []
        self._checkpointer = MemorySaver()
        self._backend = create_agent_backend(_SKILLS_DIR)
        self._setup_agent()
        logger.info("Prompt Deep Agent initialized | skill=%s", skill.id)

    def _setup_agent(self) -> None:
        self._agent = create_deep_agent(
            model=self.llm,
            name="prompt-optimizer",
            system_prompt=self._interactive_system_prompt,
            tools=self._tools,
            skills=["/"],
            backend=self._backend,
            middleware=[
                apply_request_mode,
                monitor_model_call,
                monitor_tool_call,
                log_before_model,
                log_after_model,
            ],
            checkpointer=self._checkpointer,
            debug=False,
        )

    def _invocation_messages(
        self,
        user_input: str,
        session_id: str,
        history: Sequence[dict[str, str]] | None,
    ) -> list[BaseMessage]:
        current_message = HumanMessage(content=user_input)
        if not history:
            return [current_message]
        config = {"configurable": {"thread_id": session_id}}
        if self._checkpointer.get_tuple(config) is not None:
            return [current_message]
        messages: list[BaseMessage] = []
        for item in history:
            content = item.get("content", "").strip()
            if not content:
                continue
            message_type = HumanMessage if item.get("role") == "user" else AIMessage
            messages.append(message_type(content=content))
        if messages and isinstance(messages[-1], HumanMessage) and messages[-1].content == user_input:
            messages.pop()
        logger.info(
            "Bootstrapping Agent session history | session_id=%s | message_count=%s",
            session_id,
            len(messages),
        )
        return [*messages, current_message]

    @staticmethod
    def _response_output(response: Any) -> str:
        if isinstance(response, dict):
            if "output" in response:
                return str(response["output"])
            if "messages" in response and response["messages"]:
                last_message = response["messages"][-1]
                return _message_text(last_message)
            return str(response)
        return str(response)

    def _response_metadata(self, output: str) -> dict[str, Any]:
        metadata: dict[str, Any] = {"skill_id": self.skill.id}
        final_prompt = extract_final_prompt(output)
        if final_prompt:
            metadata["final_prompt"] = final_prompt
        return metadata

    def invoke(
        self,
        user_input: str,
        session_id: str = "default",
        history: Sequence[dict[str, str]] | None = None,
        autocomplete: bool = True,
    ) -> AgentResponse:
        logger.info(
            "Processing user input | skill=%s | session_id=%s | input_length=%s | autocomplete=%s",
            self.skill.id, session_id, len(user_input), autocomplete,
        )
        mode_token = autocomplete_mode.set(autocomplete)
        prompt_token = request_system_prompt.set(
            self._autocomplete_system_prompt if autocomplete else self._interactive_system_prompt
        )
        try:
            config = {"configurable": {"thread_id": session_id}}
            response = self._agent.invoke(
                {"messages": self._invocation_messages(user_input, session_id, history)},
                config=config,
            )
            output = self._response_output(response)
            logger.info("Agent response generated | output_length=%s", len(output))
            return AgentResponse(response=output, metadata=self._response_metadata(output))
        except Exception as e:
            logger.error("Agent execution failed | error=%s", e)
            return AgentResponse(
                response=f"处理请求时出错:{e}",
                metadata={"error": str(e), "skill_id": self.skill.id},
            )
        finally:
            autocomplete_mode.reset(mode_token)
            request_system_prompt.reset(prompt_token)

    async def invoke_stream(
        self,
        user_input: str,
        session_id: str = "default",
        history: Sequence[dict[str, str]] | None = None,
        autocomplete: bool = True,
    ) -> AsyncGenerator[StreamEvent, None]:
        logger.info(
            "Processing user input (stream) | skill=%s | session_id=%s | input_length=%s | autocomplete=%s",
            self.skill.id, session_id, len(user_input), autocomplete,
        )
        queue: asyncio.Queue = asyncio.Queue()
        queue_token = stream_event_queue.set(queue)
        mode_token = autocomplete_mode.set(autocomplete)
        prompt_token = request_system_prompt.set(
            self._autocomplete_system_prompt if autocomplete else self._interactive_system_prompt
        )
        result_holder: dict[str, Any] = {"response": None, "error": None}

        def run_agent() -> None:
            try:
                config = {"configurable": {"thread_id": session_id}}
                result_holder["response"] = self._agent.invoke(
                    {"messages": self._invocation_messages(user_input, session_id, history)},
                    config=config,
                )
            except Exception as e:
                logger.error("Agent execution error: %s", e)
                result_holder["error"] = str(e)

        agent_task = asyncio.create_task(asyncio.to_thread(run_agent))
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.1)
                    yield event
                except asyncio.TimeoutError:
                    if agent_task.done():
                        break

            await agent_task

            if result_holder["error"]:
                yield StreamEvent(type=StreamEventType.ERROR, content=result_holder["error"])
                return

            while not queue.empty():
                yield queue.get_nowait()

            output = self._response_output(result_holder["response"])
            yield StreamEvent(
                type=StreamEventType.DONE,
                content=output,
                metadata=self._response_metadata(output),
            )
            logger.info("Agent stream response generated | output_length=%s", len(output))
        except Exception as e:
            logger.error("Agent stream execution failed | error=%s", e)
            yield StreamEvent(type=StreamEventType.ERROR, content=str(e))
        finally:
            stream_event_queue.reset(queue_token)
            autocomplete_mode.reset(mode_token)
            request_system_prompt.reset(prompt_token)

    async def clear_session(self, session_id: str) -> None:
        await self._checkpointer.adelete_thread(session_id)
        logger.info("Session cleared | skill=%s | session_id=%s", self.skill.id, session_id)


class PromptAgentManager:
    """Lazily create and cache one Deep Agent per skill."""

    def __init__(self, registry: PromptSkillRegistry | None = None) -> None:
        self._registry = registry or PromptSkillRegistry()
        self._agents: dict[str, DeepAgent] = {}
        self._lock = asyncio.Lock()

    @property
    def registry(self) -> PromptSkillRegistry:
        return self._registry

    async def get_agent(self, skill_id: str) -> DeepAgent:
        skill = self._registry.get(skill_id)
        if skill is None:
            raise KeyError(skill_id)
        async with self._lock:
            agent = self._agents.get(skill_id)
            if agent is None:
                agent = DeepAgent(skill=skill)
                self._agents[skill_id] = agent
            return agent

    def reset(self) -> None:
        self._agents.clear()
        logger.info("All prompt agents reset")

    async def clear_session(self, session_id: str) -> None:
        for agent in self._agents.values():
            await agent.clear_session(session_id)


def create_chat_deep_agent(
    skill: PromptSkill,
    model: BaseChatModel | None = None,
    tools: Sequence[BaseTool] | None = None,
    system_prompt: str | None = None,
    callbacks: list[BaseCallbackHandler] | None = None,
) -> DeepAgent:
    return DeepAgent(
        skill=skill,
        model=model,
        tools=tools,
        system_prompt=system_prompt,
        callbacks=callbacks,
    )