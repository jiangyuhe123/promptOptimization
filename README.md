# Prompt Studio · 提示词优化助手

基于 [deepagents](https://github.com/langchain-ai/deepagents) 框架的提示词优化助手,包含 FastAPI 后端与轻量前端。选择提示词技能后,在对话框输入想法,Agent 会按技能规范引导你补全主体、动作、场景、构图、摄影风格等信息(附通俗解释与可选选项),最终生成可一键复制的优质提示词。

内置技能:
- **z-image-turbo-prompt** — Z-Image-Turbo 文生图正向提示词
- **minimax-h3-prompt-standardizer** — MiniMax H3 视频提示词(文生视频/图生视频、分镜分段、对白与声音对齐)
- **h3-prompt-writing** — MiniMax H3 官方提示词写作(T2VA / I2VA / FL2VA / L2VA / Ref2VA 五种模式,含官方参考指南)
- 8 个风格化视频创作技能:3D 动画短片、品牌宣传短片、双人游戏开场、手绘实拍融合、极简产品广告、音乐 MV 动态字幕、纸拼贴讲解动画、纸艺定格科普。提取自 [ComfyUI_Qwen_H3_Prompt](https://github.com/chflame163/ComfyUI_Qwen_H3_Prompt) 内置的 MiniMax H3 官方技能,已适配纯聊天场景:输出可一键复制的提示词与制作方案,不直接生成图片/视频/音频(署名与许可见 `skills/THIRD_PARTY_NOTICES.md`)。

## 快速开始

```bash
# 1. 安装依赖(建议 Python 3.12)
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. 配置模型(也可以启动后在页面右上角「设置」中填写)
cp .env.example .env
# 编辑 .env:LLM_API_URL / LLM_API_KEY / LLM_MODEL(OpenAI 兼容接口)

# 3. 启动(前后端同一服务)
PYTHONPATH=src .venv/bin/python -m app
# 打开 http://localhost:8000
```

VS Code 中也可以直接在「运行和调试」面板选择 **Prompt Studio: 启动服务**(或热重载的开发模式),按 F5 启动、Shift+F5 停止,配置见 `.vscode/launch.json`。

## 使用流程

1. 左侧选择技能(如 `z-image-turbo-prompt`),点击「新的对话」。
2. 输入想法,例如「一只猫在窗台上晒太阳」。
3. 默认开启「自动完成」:Agent 不提问,直接依据你的输入与技能规范补全合理默认值,一次性输出 `【最终提示词】`,前端渲染为独立卡片,点击「复制」即可粘贴到 ComfyUI 等生成工具(默认假设列在分隔线之后)。
4. 关闭右上角「自动完成」开关则进入多轮问答引导:Agent 对照技能规范指出缺失的关键信息,每轮最多 3 个问题,专业词汇附通俗解释和可挑选的选项;信息足够后再输出 `【最终提示词】`。
5. 继续对话可要求修改,Agent 会重新输出完整提示词。

右上角「自动完成」开关(默认开启):开启时 Agent 不再提问,自动用合理默认值补全缺失细节,一次性输出可复制的最终提示词;关闭则进入多轮问答引导。两种模式各自使用独立的系统提示,互不干扰。开关状态保存在浏览器本地,对下一条消息生效。

界面支持多语言(简体中文 / English):在「模型设置」弹窗中切换,选择保存在浏览器本地;首次访问按浏览器语言自动选择。助手回复语言跟随用户输入语言。

对话记录持久化在项目根目录 `conversation/`(每个会话一个 JSON 文件,含完整消息与最终提示词),服务重启后自动恢复;该目录已加入 `.gitignore`,不会提交到 git。切换技能不会新建对话——新技能应用于下一条消息,想从头开始请点「新的对话」。

## 添加新技能

在 `skills/` 下新建目录并放置 `SKILL.md`(YAML frontmatter 提供 `name` 与 `description`;可选 `display_name` 与 `description_i18n` 按语言提供菜单显示名和描述,如 `zh-CN` / `en`,缺省回退到 `name` / `description`):

```text
skills/
  my-new-skill/
    SKILL.md
```

重启服务后,新技能自动出现在左侧技能列表;每个技能对应一个独立的 Deep Agent 实例与会话记忆。

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查与模型配置状态 |
| GET | `/api/skills` | 技能列表 |
| GET/POST | `/api/sessions` | 会话列表 / 创建会话 |
| GET | `/api/sessions/{id}/messages` | 读取会话完整对话记录 |
| DELETE | `/api/sessions/{id}` | 删除会话并清理 Agent 记忆 |
| POST | `/api/chat` | 同步对话 |
| POST | `/api/chat/stream` | SSE 流式对话(`thinking` / `text` / `done` / `error`) |
| GET/PUT | `/api/settings/llm` | 读取 / 更新模型配置(写入 `.env`) |
| POST | `/api/settings/llm/models` | 探测 OpenAI 兼容服务的模型列表 |

`done` 事件的 `metadata.final_prompt` 为提取出的可复制提示词正文。`/api/chat` 与 `/api/chat/stream` 支持 `autocomplete` 参数(默认 `true`):为 `true` 时本轮不向用户提问,直接补全默认值并输出最终提示词;显式传 `false` 则进入多轮问答引导。

## MCP Server(供其他 Agent 调用)

内置一个标准 MCP server(stdio),让 Claude、Copilot CLI、Cursor 等任意 MCP 客户端直接调用提示词技能,无需经过 Web API:

| 工具 | 说明 |
|---|---|
| `list_prompt_skills` | 返回 `skills` 列表(id、名称、中英文描述),`id` 用于下一个工具 |
| `optimize_prompt` | 传入 `idea`(原始想法)与 `skill_id`,返回 `final_prompt`(可复制成品)与 `response`(完整回复) |

`optimize_prompt` 参数:`autocomplete` 默认 `true`(一次性直出,不提问);传 `false` 进入多轮引导,此时 `final_prompt` 为 `null`、`response` 为编号问题,用返回的 `session_id` 再次调用即可回答或继续修改。模型配置与 Web 应用共用项目 `.env`。

客户端配置示例(把路径换成本项目绝对路径):

```json
{
  "mcpServers": {
    "prompt-skills": {
      "command": "/path/to/promptOptimization/.venv/bin/python",
      "args": ["-m", "mcp_server"],
      "env": { "PYTHONPATH": "/path/to/promptOptimization/src" }
    }
  }
}
```

也可在 `pip install -e .` 后直接使用控制台命令 `prompt-mcp-server`。手动启动:`PYTHONPATH=src .venv/bin/python -m mcp_server`。

## 测试

```bash
.venv/bin/pip install pytest pytest-asyncio
.venv/bin/python -m pytest tests -q
```

## Docker 本地运行

需要本机安装 Docker(Docker Desktop 或 OrbStack)。推荐用 Compose:

```bash
docker compose up -d --build   # 构建并后台启动,打开 http://localhost:8000
docker compose logs -f         # 查看日志
docker compose restart         # 修改 skills/ 后重启即可生效
docker compose down            # 停止
```

`compose.yaml` 已挂载 `.env`(页面「设置」保存的模型配置持久化到宿主机)和 `skills/`(改技能无需重新 build)。

也可以不用 Compose:

```bash
docker build -t prompt-studio .
docker run -d -p 8000:8000 --env-file .env \
  -v "$(pwd)/.env:/app/.env" -v "$(pwd)/skills:/app/skills" prompt-studio
```

## 项目结构

```text
src/
  app.py                    # FastAPI 应用与 API 路由
  mcp_server.py             # MCP server(stdio,供其他 Agent 调用技能)
  agents/deep_agent.py      # 提示词优化 Deep Agent(按技能实例化)
  services/prompt_skills.py # SKILL.md 技能注册表
  services/session_store.py # 会话与对话记录持久化(conversation/)
  services/agent_backend.py # 限定在 skills 目录的文件后端
  services/llm_configuration.py # 运行时模型配置(.env 持久化)
  schemas/                  # 请求 / 响应模型
  utils/                    # 配置、日志、LLM 工厂
skills/                     # 提示词技能(SKILL.md)
web/                        # 前端(原生 HTML/CSS/JS,由后端托管)
tests/                      # pytest 测试
```