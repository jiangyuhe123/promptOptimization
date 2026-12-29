/* Prompt Studio i18n: zh-CN / en */
"use strict";

const I18N = {
  "zh-CN": {
    docTitle: "Prompt Studio · 提示词优化助手",
    brandSub: "提示词优化助手",
    skillsLabel: "提示词技能",
    newChat: "＋ 新的对话",
    recentLabel: "最近对话",
    sessionEmpty: "暂无对话",
    deleteSession: "删除对话",
    skillTooltip: "技能:{name}",
    noSkillSelected: "未选择技能",
    settingsBtn: "模型设置",
    autocompleteLabel: "自动完成",
    autocompleteTooltip: "默认开启:不再提问,根据你的输入自动补全合理默认值并直接输出可复制的最终提示词;关闭后进入多轮问答引导。",
    autocompleteOn: "自动完成已开启:不再提问,直接输出最终提示词",
    autocompleteOff: "自动完成已关闭:恢复问答引导",
    llmStatusModel: "模型:{model}",
    llmNotConfigured: "模型未配置",
    newChatTitle: "新的对话",
    welcomeTitle: "把想法变成优质提示词",
    welcomeDesc: "直接描述你想要的内容,助手会按技能规范引导你补全细节,最终生成可一键复制的提示词。",
    examples: [
      "一只猫在窗台上晒太阳",
      "雨夜街角的时装人像,电影感",
      "一张咖啡店新品海报,顶部要写“秋日限定”",
    ],
    inputPlaceholder: "描述你想要的画面或内容,例如:一只猫在窗台上晒太阳…",
    send: "发送",
    composerHint: "Enter 发送 · Shift+Enter 换行",
    bannerPrefix: "尚未配置模型,请先在 ",
    bannerSettings: "设置",
    bannerSuffix: " 中填写 API 信息。",
    settingsTitle: "模型设置",
    settingsSub: "兼容 OpenAI 接口协议的服务均可使用。",
    close: "关闭",
    apiKeyLabel: "API Key",
    keyHintConfigured: "(已配置,留空保持不变)",
    keyHintOptional: "(如服务需要)",
    keyPlaceholder: "留空则保持不变",
    modelLabel: "模型",
    modelPlaceholder: "模型名称",
    fetchModels: "获取列表",
    fetchingModels: "获取中…",
    modelsFound: "发现 {count} 个模型,点击模型输入框选择",
    save: "保存",
    settingsSaved: "模型设置已保存",
    languageLabel: "界面语言",
    finalPromptTitle: "✦ 最终提示词",
    copy: "复制",
    copied: "已复制 ✓",
    requestFailed: "请求失败 ({status})",
    loadTranscriptFailed: "加载对话记录失败",
    selectSkillFirst: "请先选择技能",
    noReply: "未收到回复,请重试。",
    networkError: "网络错误,请重试。",
    generateFailed: "生成失败,请重试。",
    initFailed: "初始化失败:",
  },
  en: {
    docTitle: "Prompt Studio · Prompt Optimization Assistant",
    brandSub: "Prompt Optimization Assistant",
    skillsLabel: "Prompt Skills",
    newChat: "＋ New chat",
    recentLabel: "Recent chats",
    sessionEmpty: "No conversations yet",
    deleteSession: "Delete conversation",
    skillTooltip: "Skill: {name}",
    noSkillSelected: "No skill selected",
    settingsBtn: "Model settings",
    autocompleteLabel: "Auto-complete",
    autocompleteTooltip: "On by default: no questions are asked — your input is completed with sensible defaults and the final copyable prompt is produced in one turn. Turn off for guided multi-turn Q&A.",
    autocompleteOn: "Auto-complete on: no questions, final prompt in one turn",
    autocompleteOff: "Auto-complete off: guided Q&A restored",
    llmStatusModel: "Model: {model}",
    llmNotConfigured: "Model not configured",
    newChatTitle: "New chat",
    welcomeTitle: "Turn ideas into great prompts",
    welcomeDesc: "Describe what you want. The assistant follows the skill's spec to fill in the details and produces a copy-ready prompt.",
    examples: [
      "A cat sunbathing on a windowsill",
      "Fashion portrait on a rainy night street corner, cinematic",
      "A coffee shop poster with “Autumn Special” at the top",
    ],
    inputPlaceholder: "Describe the scene or content you want, e.g. a cat sunbathing on a windowsill…",
    send: "Send",
    composerHint: "Enter to send · Shift+Enter for a new line",
    bannerPrefix: "No model configured yet. Open ",
    bannerSettings: "Settings",
    bannerSuffix: " and fill in the API details.",
    settingsTitle: "Model settings",
    settingsSub: "Any OpenAI-compatible endpoint works.",
    close: "Close",
    apiKeyLabel: "API Key",
    keyHintConfigured: "(configured; leave blank to keep)",
    keyHintOptional: "(if required by the service)",
    keyPlaceholder: "Leave blank to keep unchanged",
    modelLabel: "Model",
    modelPlaceholder: "Model name",
    fetchModels: "Fetch list",
    fetchingModels: "Fetching…",
    modelsFound: "Found {count} models. Click the model field to pick one.",
    save: "Save",
    settingsSaved: "Model settings saved",
    languageLabel: "Language",
    finalPromptTitle: "✦ Final prompt",
    copy: "Copy",
    copied: "Copied ✓",
    requestFailed: "Request failed ({status})",
    loadTranscriptFailed: "Failed to load conversation",
    selectSkillFirst: "Select a skill first",
    noReply: "No reply received. Please retry.",
    networkError: "Network error. Please retry.",
    generateFailed: "Generation failed. Please retry.",
    initFailed: "Initialization failed: ",
  },
};

function detectLanguage() {
  const saved = localStorage.getItem("ps.lang");
  if (saved && I18N[saved]) return saved;
  return (navigator.language || "zh-CN").toLowerCase().startsWith("zh") ? "zh-CN" : "en";
}

let currentLanguage = detectLanguage();

function t(key, vars) {
  let text = I18N[currentLanguage][key] ?? I18N["zh-CN"][key] ?? key;
  if (vars) {
    for (const [name, value] of Object.entries(vars)) {
      text = text.replaceAll(`{${name}}`, String(value));
    }
  }
  return text;
}

function setLanguage(lang) {
  if (!I18N[lang]) return;
  currentLanguage = lang;
  localStorage.setItem("ps.lang", lang);
  document.documentElement.lang = lang;
  applyStaticTranslations();
  if (typeof onLanguageChanged === "function") onLanguageChanged();
}

function applyStaticTranslations() {
  document.title = t("docTitle");
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    el.placeholder = t(el.dataset.i18nPlaceholder);
  });
  document.querySelectorAll("[data-i18n-title]").forEach((el) => {
    el.title = t(el.dataset.i18nTitle);
  });
}