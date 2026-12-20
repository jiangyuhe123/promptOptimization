/* Prompt Studio frontend */
"use strict";

const $ = (id) => document.getElementById(id);

const state = {
  skills: [],
  activeSkillId: localStorage.getItem("ps.skillId") || null,
  sessions: [],
  sessionId: null,
  messages: [],          // {role, content, finalPrompt?, thinking?, error?}
  streaming: false,
  llmConfigured: false,
};

const EXAMPLES = [
  "一只猫在窗台上晒太阳",
  "雨夜街角的时装人像,电影感",
  "一张咖啡店新品海报,顶部要写“秋日限定”",
];

/* ---------------- Markdown (small safe subset) ---------------- */

function escapeHtml(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function renderInline(text) {
  let html = escapeHtml(text);
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  return html;
}

function renderMarkdown(text) {
  const lines = String(text || "").split("\n");
  const out = [];
  let listType = null;   // "ul" | "ol"
  let listStart = 1;
  let inCode = false;
  let codeLines = [];
  let paragraph = [];

  const flushParagraph = () => {
    if (paragraph.length) {
      out.push(`<p>${paragraph.map(renderInline).join("<br>")}</p>`);
      paragraph = [];
    }
  };
  const closeList = () => {
    if (listType) { out.push(`</${listType}>`); listType = null; listStart = 1; }
  };

  for (let lineIndex = 0; lineIndex < lines.length; lineIndex++) {
    const raw = lines[lineIndex];
    const line = raw.trimEnd();
    if (line.trim().startsWith("```")) {
      if (inCode) {
        out.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
        codeLines = []; inCode = false;
      } else {
        flushParagraph(); closeList(); inCode = true;
      }
      continue;
    }
    if (inCode) { codeLines.push(raw); continue; }

    const trimmed = line.trim();
    const orderedMatch = trimmed.match(/^(\d+)[.)]\s+(.*)$/);
    const unorderedMatch = trimmed.match(/^[-*•]\s+(.*)$/);
    const optionMatch = trimmed.match(/^[A-Z][.)、]\s*(.*)$/);
    const isListItem = Boolean(orderedMatch || unorderedMatch || optionMatch);

    if (!trimmed) {
      flushParagraph();
      // Blank lines between items keep the list open (loose lists).
      if (listType) {
        const next = lines[lineIndex + 1]?.trim() || "";
        if (!/^(\d+[.)]\s|[-*•]\s|[A-Z][.)、]\s)/.test(next)) closeList();
      }
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      flushParagraph(); closeList(); out.push("<hr>"); continue;
    }
    const heading = trimmed.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      flushParagraph(); closeList();
      const level = Math.min(heading[1].length + 2, 4);
      out.push(`<h${level}>${renderInline(heading[2])}</h${level}>`);
      continue;
    }
    if (isListItem) {
      flushParagraph();
      const wanted = orderedMatch ? "ol" : "ul";
      const start = orderedMatch ? parseInt(orderedMatch[1], 10) : 1;
      if (listType !== wanted || (orderedMatch && start !== listStart)) {
        closeList();
        out.push(orderedMatch && start !== 1 ? `<ol start="${start}">` : `<${wanted}>`);
        listType = wanted;
      }
      if (orderedMatch) listStart = start + 1;
      const itemText = orderedMatch ? orderedMatch[2] : unorderedMatch ? unorderedMatch[1] : trimmed;
      out.push(`<li>${renderInline(itemText)}</li>`);
      continue;
    }
    // Indented continuation lines belong to the open list item.
    if (listType && /^\s{2,}/.test(raw)) {
      out.push(`<li style="list-style:none">${renderInline(trimmed)}</li>`);
      continue;
    }
    closeList();
    paragraph.push(trimmed);
  }
  if (inCode) out.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
  flushParagraph(); closeList();
  return out.join("");
}

/* ---------------- API helpers ---------------- */

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    let detail = `请求失败 (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
      else if (body.detail?.message) detail = body.detail.message;
    } catch { /* ignore */ }
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.remove("hidden");
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => el.classList.add("hidden"), 2200);
}

/* ---------------- Skills & sessions ---------------- */

async function loadSkills() {
  const data = await api("/api/skills");
  state.skills = data.skills || [];
  if (!state.skills.some((s) => s.id === state.activeSkillId)) {
    state.activeSkillId = state.skills[0]?.id || null;
  }
  renderSkills();
}

function renderSkills() {
  const list = $("skill-list");
  list.innerHTML = "";
  for (const skill of state.skills) {
    const card = document.createElement("button");
    card.className = "skill-card" + (skill.id === state.activeSkillId ? " active" : "");
    card.innerHTML = `<div class="skill-name">${escapeHtml(skill.name)}</div>
      <div class="skill-desc">${escapeHtml(skill.description)}</div>`;
    card.onclick = () => switchSkill(skill.id);
    list.appendChild(card);
  }
  const active = state.skills.find((s) => s.id === state.activeSkillId);
  $("skill-badge").textContent = active ? active.name : "未选择技能";
  $("chat-subtitle").textContent = active ? active.description.slice(0, 60) + (active.description.length > 60 ? "…" : "") : "";
}

function switchSkill(skillId) {
  if (skillId === state.activeSkillId) return;
  state.activeSkillId = skillId;
  localStorage.setItem("ps.skillId", skillId);
  renderSkills();
  renderSessions();
  // Keep the current conversation; the newly selected skill applies to the
  // next message (or click 「新的对话」 to start fresh with it).
}

async function loadSessions() {
  const data = await api("/api/sessions");
  state.sessions = data.sessions || [];
  renderSessions();
}

function renderSessions() {
  const list = $("session-list");
  list.innerHTML = "";
  const visible = state.sessions;
  if (!visible.length) {
    list.innerHTML = `<div class="session-empty">暂无对话</div>`;
    return;
  }
  for (const session of visible) {
    const item = document.createElement("button");
    item.className = "session-item" + (session.id === state.sessionId ? " active" : "");
    const skill = state.skills.find((s) => s.id === session.skill_id);
    if (skill) item.title = `技能:${skill.name}`;
    const title = document.createElement("span");
    title.className = "session-title";
    title.textContent = session.title;
    const del = document.createElement("span");
    del.className = "session-delete";
    del.textContent = "✕";
    del.title = "删除对话";
    del.onclick = async (event) => {
      event.stopPropagation();
      await api(`/api/sessions/${session.id}`, { method: "DELETE" });
      if (session.id === state.sessionId) {
        state.sessionId = null;
        state.messages = [];
        $("chat-title").textContent = "新的对话";
        renderMessages();
      }
      await loadSessions();
    };
    item.append(title, del);
    item.onclick = () => openSession(session);
    list.appendChild(item);
  }
}

async function openSession(session) {
  state.sessionId = session.id;
  $("chat-title").textContent = session.title;
  renderSessions();
  try {
    const data = await api(`/api/sessions/${session.id}/messages`);
    state.messages = (data.messages || []).map((m) => ({
      role: m.role,
      content: m.content,
      finalPrompt: m.final_prompt || undefined,
    }));
  } catch {
    state.messages = [];
    toast("加载对话记录失败");
  }
  renderMessages();
}

async function newChat() {
  if (!state.activeSkillId) return;
  // Reuse an existing untouched empty session instead of piling up new ones.
  const empty = state.sessions.find(
    (s) => s.skill_id === state.activeSkillId && s.title === "新的对话"
  );
  if (empty) {
    await openSession(empty);
    $("input").focus();
    return;
  }
  if (state.sessionId && !state.messages.length) {
    // Current session is already empty; just keep it.
    $("input").focus();
    return;
  }
  const session = await api("/api/sessions", {
    method: "POST",
    body: JSON.stringify({ skill_id: state.activeSkillId }),
  });
  state.sessionId = session.id;
  state.messages = [];
  $("chat-title").textContent = session.title;
  await loadSessions();
  renderMessages();
  $("input").focus();
}

/* ---------------- Messages rendering ---------------- */

function renderMessages() {
  const container = $("messages");
  container.innerHTML = "";
  if (!state.messages.length) {
    container.appendChild(buildWelcome());
    return;
  }
  state.messages.forEach((message, index) => {
    container.appendChild(buildMessage(message, index));
  });
  container.scrollTop = container.scrollHeight;
}

function buildWelcome() {
  const welcome = document.createElement("div");
  welcome.className = "welcome";
  welcome.innerHTML = `
    <div class="welcome-icon">✦</div>
    <h2>把想法变成优质提示词</h2>
    <p>直接描述你想要的内容,助手会按技能规范引导你补全细节,最终生成可一键复制的提示词。</p>
    <div class="welcome-examples"></div>`;
  const examples = welcome.querySelector(".welcome-examples");
  for (const example of EXAMPLES) {
    const chip = document.createElement("button");
    chip.className = "example-chip";
    chip.textContent = example;
    chip.onclick = () => { $("input").value = example; $("input").focus(); autosize(); };
    examples.appendChild(chip);
  }
  return welcome;
}

function buildMessage(message, index) {
  const row = document.createElement("div");
  row.className = `msg ${message.role}`;
  row.dataset.index = index;
  const bubble = document.createElement("div");
  bubble.className = "bubble" + (message.error ? " error" : "");

  if (message.role === "user") {
    bubble.textContent = message.content;
  } else {
    if (message.thinking) {
      const thinking = document.createElement("div");
      thinking.className = "thinking";
      thinking.textContent = message.thinking;
      bubble.appendChild(thinking);
    }
    const body = document.createElement("div");
    body.className = "md-body";
    body.innerHTML = message.content
      ? renderMarkdown(stripFinalBlock(message.content, message.finalPrompt))
      : `<span class="typing"><span></span><span></span><span></span></span>`;
    bubble.appendChild(body);
    if (message.finalPrompt) bubble.appendChild(buildFinalCard(message.finalPrompt));
  }
  row.appendChild(bubble);
  return row;
}

function stripFinalBlock(content, finalPrompt) {
  if (!finalPrompt) return content;
  const marker = "【最终提示词】";
  const index = content.lastIndexOf(marker);
  let before, rest;
  if (index >= 0) {
    before = content.slice(0, index).trim();
    rest = content.slice(index + marker.length);
  } else {
    // Fallback delivery block (e.g. 【任务设定】…) without the marker.
    const blockIndex = content.indexOf(finalPrompt);
    if (blockIndex < 0) return content;
    before = content.slice(0, blockIndex).trim();
    rest = content.slice(blockIndex + finalPrompt.length);
  }
  const afterLines = [];
  let started = false;
  for (const line of rest.split("\n")) {
    const trimmed = line.trim();
    if (!started) {
      if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) started = true;
      continue;
    }
    afterLines.push(line);
  }
  const after = afterLines.join("\n").trim();
  return [before, after].filter(Boolean).join("\n\n---\n\n");
}

function buildFinalCard(promptText) {
  const card = document.createElement("div");
  card.className = "final-card";
  const header = document.createElement("div");
  header.className = "final-card-header";
  header.innerHTML = `<span>✦ 最终提示词</span>`;
  const copyBtn = document.createElement("button");
  copyBtn.className = "copy-btn";
  copyBtn.textContent = "复制";
  copyBtn.onclick = async () => {
    try {
      await navigator.clipboard.writeText(promptText);
    } catch {
      const area = document.createElement("textarea");
      area.value = promptText;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    copyBtn.textContent = "已复制 ✓";
    copyBtn.classList.add("copied");
    setTimeout(() => { copyBtn.textContent = "复制"; copyBtn.classList.remove("copied"); }, 2000);
  };
  header.appendChild(copyBtn);
  const body = document.createElement("div");
  body.className = "final-card-body";
  body.textContent = promptText;
  card.append(header, body);
  return card;
}

function updateStreamingMessage(message) {
  const container = $("messages");
  const index = state.messages.length - 1;
  const existing = container.querySelector(`.msg[data-index="${index}"]`);
  const node = buildMessage(message, index);
  if (existing) existing.replaceWith(node);
  else container.appendChild(node);
  const nearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 160;
  if (nearBottom) container.scrollTop = container.scrollHeight;
}

/* ---------------- Chat streaming ---------------- */

async function sendMessage(text) {
  if (state.streaming) return;
  if (!state.activeSkillId) { toast("请先选择技能"); return; }
  if (!state.sessionId) await newChat();
  if (!state.sessionId) return;

  state.messages.push({ role: "user", content: text });
  const assistant = { role: "assistant", content: "", thinking: "" };
  state.messages.push(assistant);
  renderMessages();
  setStreaming(true);

  const history = state.messages
    .slice(0, -2)
    .filter((m) => !m.error && m.content)
    .map((m) => ({ role: m.role, content: m.content }));

  try {
    const response = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        session_id: state.sessionId,
        skill_id: state.activeSkillId,
        context: { history },
      }),
    });
    if (!response.ok) {
      let detail = `请求失败 (${response.status})`;
      try {
        const body = await response.json();
        detail = typeof body.detail === "string" ? body.detail : body.detail?.message || detail;
      } catch { /* ignore */ }
      throw new Error(detail);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop();
      for (const part of parts) {
        const line = part.split("\n").find((l) => l.startsWith("data: "));
        if (!line) continue;
        handleEvent(JSON.parse(line.slice(6)), assistant);
      }
    }
    if (!assistant.content && !assistant.error) {
      assistant.error = true;
      assistant.content = "未收到回复,请重试。";
    }
  } catch (error) {
    assistant.error = true;
    assistant.content = error.message || "网络错误,请重试。";
    if (error.message?.includes("尚未配置")) openSettings();
  } finally {
    setStreaming(false);
    updateStreamingMessage(assistant);
    loadSessions().then(() => {
      const current = state.sessions.find((s) => s.id === state.sessionId);
      if (current) $("chat-title").textContent = current.title;
    });
  }
}

function handleEvent(event, assistant) {
  if (event.type === "thinking") {
    assistant.thinking = (assistant.thinking ? assistant.thinking + "\n" : "") + event.content;
  } else if (event.type === "text") {
    assistant.content = event.content;
  } else if (event.type === "done") {
    assistant.content = event.content;
    if (event.metadata?.final_prompt) assistant.finalPrompt = event.metadata.final_prompt;
  } else if (event.type === "error") {
    assistant.error = true;
    assistant.content = event.content || "生成失败,请重试。";
  }
  updateStreamingMessage(assistant);
}

function setStreaming(active) {
  state.streaming = active;
  $("send").disabled = active;
  $("input").disabled = active;
  if (!active) $("input").focus();
}

/* ---------------- Settings ---------------- */

async function refreshLlmStatus() {
  try {
    const settings = await api("/api/settings/llm");
    state.llmConfigured = settings.configured;
    $("llm-dot").className = "dot " + (settings.configured ? "ok" : "warn");
    $("llm-status-text").textContent = settings.configured ? `模型:${settings.model}` : "模型未配置";
    $("unconfigured-banner").classList.toggle("hidden", settings.configured);
    return settings;
  } catch {
    return null;
  }
}

async function openSettings() {
  const settings = await refreshLlmStatus();
  if (settings) {
    $("set-api-url").value = settings.api_url || "";
    $("set-model").value = settings.model || "";
    $("set-api-key").value = "";
    $("key-hint").textContent = settings.api_key_configured ? "(已配置,留空保持不变)" : "(如服务需要)";
  }
  $("settings-error").classList.add("hidden");
  $("settings-modal").classList.remove("hidden");
}

function closeSettings() { $("settings-modal").classList.add("hidden"); }

async function saveSettings() {
  const button = $("save-settings");
  const errorBox = $("settings-error");
  errorBox.classList.add("hidden");
  button.disabled = true;
  try {
    const payload = {
      api_url: $("set-api-url").value.trim(),
      model: $("set-model").value.trim(),
    };
    const key = $("set-api-key").value.trim();
    if (key) payload.api_key = key;
    await api("/api/settings/llm", { method: "PUT", body: JSON.stringify(payload) });
    await refreshLlmStatus();
    closeSettings();
    toast("模型设置已保存");
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.classList.remove("hidden");
  } finally {
    button.disabled = false;
  }
}

async function fetchModels() {
  const button = $("fetch-models");
  const errorBox = $("settings-error");
  errorBox.classList.add("hidden");
  button.disabled = true;
  button.textContent = "获取中…";
  try {
    const payload = { api_url: $("set-api-url").value.trim() };
    const key = $("set-api-key").value.trim();
    if (key) payload.api_key = key;
    const data = await api("/api/settings/llm/models", { method: "POST", body: JSON.stringify(payload) });
    const datalist = $("model-options");
    datalist.innerHTML = "";
    for (const model of data.models || []) {
      const option = document.createElement("option");
      option.value = model;
      datalist.appendChild(option);
    }
    toast(`发现 ${data.models?.length || 0} 个模型,点击模型输入框选择`);
    $("set-model").focus();
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.classList.remove("hidden");
  } finally {
    button.disabled = false;
    button.textContent = "获取列表";
  }
}

/* ---------------- Composer ---------------- */

function autosize() {
  const input = $("input");
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 180) + "px";
}

function bindEvents() {
  $("composer").addEventListener("submit", (event) => {
    event.preventDefault();
    const text = $("input").value.trim();
    if (!text || state.streaming) return;
    $("input").value = "";
    autosize();
    sendMessage(text);
  });
  $("input").addEventListener("input", autosize);
  $("input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      $("composer").requestSubmit();
    }
  });
  $("new-chat").addEventListener("click", newChat);
  $("open-settings").addEventListener("click", openSettings);
  $("banner-settings").addEventListener("click", openSettings);
  $("close-settings").addEventListener("click", closeSettings);
  $("save-settings").addEventListener("click", saveSettings);
  $("fetch-models").addEventListener("click", fetchModels);
  $("settings-modal").addEventListener("click", (event) => {
    if (event.target === $("settings-modal")) closeSettings();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeSettings();
  });
}

/* ---------------- Init ---------------- */

async function init() {
  bindEvents();
  await Promise.all([loadSkills(), loadSessions(), refreshLlmStatus()]);
  renderMessages();
  if (!state.llmConfigured) openSettings();
}

init().catch((error) => {
  console.error(error);
  toast("初始化失败:" + error.message);
});