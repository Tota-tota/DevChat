import { appendText } from "./markdown.js";

"use strict";

const $ = (id) => document.getElementById(id);
const labels = {
  fast: "Быстрая", smart: "Сильная", complex_code: "Сложный код", python: "Кодинг · Python",
  csharp: "Кодинг · C#", daily: "Повседневка", explain: "Объясни", photo: "Фото",
};
let state = { projects: [], chats: [], providers: [] };
let projectId;
let chatId;
let lastChats = {};
let loadedChatId;
let loadedMessages = [];
let busy = false;
let photo = null;
const fromWiFi = location.protocol === "https:";
$("settings").hidden = fromWiFi;

async function api(path, data) {
  const options = data === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  };
  const response = await fetch("/api/" + path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function notice(message = "") { $("notice").textContent = message; }

const mobileLayout = window.matchMedia("(max-width: 650px)");
function showProjects(open) {
  if (open) {
    const height = document.querySelector("header").offsetHeight;
    $("project-sidebar").style.setProperty("--header-height", height + "px");
  }
  $("project-sidebar").classList.toggle("is-open", open);
  $("toggle-projects").setAttribute("aria-expanded", String(open));
}
$("toggle-projects").addEventListener("click", () => {
  showProjects($("toggle-projects").getAttribute("aria-expanded") !== "true");
});
$("projects").addEventListener("click", event => {
  if (event.target.closest(".chat, .new-chat")) showProjects(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && $("toggle-projects").getAttribute("aria-expanded") === "true") {
    showProjects(false);
    $("toggle-projects").focus();
  }
});
function resizeMobileChat() {
  if (mobileLayout.matches && window.visualViewport) {
    document.documentElement.style.setProperty("--chat-height", `${Math.floor(window.visualViewport.height)}px`);
  } else {
    document.documentElement.style.removeProperty("--chat-height");
    showProjects(false);
  }
}
mobileLayout.addEventListener("change", resizeMobileChat);
window.visualViewport?.addEventListener("resize", resizeMobileChat);
resizeMobileChat();

function button(text, style, action, selected = false) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = style;
  element.textContent = text;
  if (selected) element.setAttribute("aria-current", "true");
  element.addEventListener("click", () => {
    if (busy) return;
    Promise.resolve().then(action).catch((error) => notice(error.message));
  });
  return element;
}

$("new-chat").addEventListener("click", () => {
  if (busy) return;
  showProjects(false);
  $("new-chat").disabled = true;
  newChat().catch(error => notice(error.message)).finally(() => {
    $("new-chat").disabled = false;
  });
});
$("conversation").addEventListener("click", () => showProjects(false));

const paths = {
  memory: "M12 3 2 8l10 5 10-5-10-5ZM2 12l10 5 10-5M2 16l10 5 10-5",
  privacy: "M12 2 4 5v6q0 7 8 11 8-4 8-11V5L12 2Zm-4 9 3 3 5-5",
  limits: "M3 18a10 10 0 1 1 18 0M12 15l5-6M5 18h14",
  settings: "M3 7h4m4 0h10M3 17h10m4 0h4M7 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0m6 10a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  photo: "M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2ZM3 17l5-5 4 4 4-5 5 6M9 8a1 1 0 1 0 0 .1",
  send: "M12 20V4m-7 7 7-7 7 7",
  folder: "M3 6q0-2 2-2h5l3 3h6q2 0 2 2v9q0 2-2 2H5q-2 0-2-2Z",
  code: "m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16",
  translate: "M2 5h12M8 2v3m3 0q0 8-9 12M5 9q2 4 6 6m1 6 5-13 5 13m-8-4h6",
  explain: "M9 21h6M9 17c0-4-4-4-4-9a7 7 0 0 1 14 0c0 5-4 5-4 9Z",
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("icon");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", paths[name]);
  svg.append(path);
  return svg;
}
for (const [id, name] of [["open-memory", "memory"], ["settings", "settings"],
  ["choose-photo", "photo"], ["send", "send"]]) $(id).prepend(icon(name));
document.querySelector(".privacy > summary").prepend(icon("privacy"));
document.querySelectorAll(".limits summary").forEach(item => item.prepend(icon("limits")));

function drawSidebar() {
  drawGroqLimits();
  drawGeminiLimits();
  const navigation = $("projects");
  navigation.replaceChildren();
  for (const project of state.projects) {
    navigation.append(projectNavigationRow(project));
    if (project.id === projectId) navigation.append(chatNavigationList(project.id));
  }
  const project = state.projects.find((item) => item.id === projectId);
  $("project-search").disabled = !project;
  drawProjectActions(project);
  drawProjectPermissions(project);
}

function projectNavigationRow(project) {
  const projectRow = document.createElement("div");
  projectRow.className = "project-row";
  const openProject = button(project.title, "project", async () => {
    projectId = project.id;
    chatId = preferredChat(projectId);
    await select();
  }, project.id === projectId);
  openProject.title = project.title;
  openProject.prepend(icon("folder"));
  const removeProject = button("×", "delete-project", () => deleteProject(project));
  removeProject.setAttribute("aria-label", `Удалить проект «${project.title}»`);
  removeProject.title = "Удалить проект";
  projectRow.append(openProject, removeProject);
  return projectRow;
}

function chatNavigationList(id) {
  const list = document.createElement("div");
  list.className = "chat-list";

  for (const chat of state.chats.filter((item) => item.project_id === id)) {
    const row = document.createElement("div");
    row.className = "chat-row";
    const open = button(chat.title, "chat", async () => {
      chatId = chat.id;
      await select();
    }, chat.id === chatId);
    const remove = button("×", "delete-chat", async () => {
      if (!window.confirm(`Удалить чат «${chat.title}» и все его сообщения? Отменить удаление нельзя.`)) return;
      await api("chats/" + chat.id + "/delete", {});
      state = await api("state");
      if (chatId === chat.id) {
        chatId = preferredChat(projectId);
        showProjects(false);
        await select();
      } else {
        drawSidebar();
      }
    });
    remove.setAttribute("aria-label", `Удалить чат «${chat.title}»`);
    remove.title = "Удалить чат";
    open.title = chat.title;
    row.append(open, remove);
    list.append(row);
  }
  return list;
}

function drawProjectActions(project) {
  const hadNoProject = $("prompt").disabled;
  $("prompt").disabled = !project;
  if (!project || hadNoProject) {
    for (const id of ["send", "new-chat", "open-memory", "choose-photo", "export-chat"]) {
      $(id).disabled = !project;
    }
  }
  $("project-name").textContent = project?.title || "DevChat";
  $("project-status").textContent = !project ? "" : project.cloud
    ? "Онлайн · только для разрешённых данных" : "Демо · без отправки в интернет";
  $("cloud").textContent = project?.cloud ? "Выключить онлайн" : "Включить онлайн";
  $("project-status").classList.toggle("online", Boolean(project?.cloud));
  $("cloud").disabled = !project || fromWiFi;
  if (fromWiFi) $("cloud").title = "Режим проекта меняется на Windows-ПК";
}

function drawProjectPermissions(project) {
  $("allow-gemini").checked = Boolean(project?.gemini_reserve);
  $("allow-gemini").disabled = !project || fromWiFi;
  $("gemini-permission-note").textContent = project?.gemini_reserve
    ? "При лимите Groq Google получит текущий запрос и контекст, если он разрешён ниже."
    : "Выключено для этого проекта. Текст и история чата не отправляются в Gemini.";
  if (fromWiFi) $("gemini-permission-note").textContent += " Настройка меняется на Windows-ПК.";
  for (const [id, key] of [["share-history", "share_history"], ["auto-search", "auto_search"], ["share-memory", "share_memory"]]) {
    $(id).checked = Boolean(project?.[key]);
    $(id).disabled = !project || fromWiFi;
  }
}

function mostRecentChat(chats) {
  return chats.reduce((latest, chat) =>
    (chat.last_message_id || 0) > (latest?.last_message_id || 0) ? chat : latest, undefined) || chats[0];
}

function preferredChat(id, savedId = lastChats[id]) {
  const chats = state.chats.filter(chat => chat.project_id === id);
  return chats.find(chat => chat.id === savedId)?.id ?? mostRecentChat(chats)?.id;
}

async function deleteProject(project) {
  if (!window.confirm(`Удалить проект «${project.title}», все его чаты и заметки? Отменить удаление нельзя.`)) return;
  await api("projects/" + project.id + "/delete", {});
  state = await api("state");
  delete lastChats[project.id];
  for (const id of drafts.keys()) {
    if (id.startsWith(project.id + "/")) drafts.delete(id);
  }
  if (projectId === project.id) {
    draftId = undefined;
    $("prompt").value = "";
    clearPhoto();
    projectId = mostRecentChat(state.chats)?.project_id ?? state.projects[0]?.id;
    chatId = preferredChat(projectId);
    await select();
  } else {
    rememberSelection();
    drawSidebar();
  }
  notice("Проект удалён.");
}

function drawGroqLimits() {
  const panel = $("groq-limits");
  panel.replaceChildren();
  const formatTime = seconds => new Date(seconds * 1000).toLocaleString("ru-RU", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
  const now = Date.now() / 1000;
  for (const limit of state.groq_limits ?? []) {
    const item = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = limit.model.split("/").at(-1);
    const info = document.createElement("p");
    const expired = limit.reset_at != null && limit.reset_at <= now;
    const lines = [];
    if (expired) lines.push("Ожидаем новое значение после запроса");
    else if (limit.remaining != null) lines.push(`Осталось сегодня: ${limit.remaining}`);
    else lines.push("Остаток: нет данных");
    if (limit.reset_at != null) lines.push(`Сброс: ${formatTime(limit.reset_at)}`);
    if (limit.retry_at > now) lines.push(`Повторить после: ${formatTime(limit.retry_at)}`);
    if (limit.updated_at != null) lines.push(`Получено: ${formatTime(limit.updated_at)}`);
    info.textContent = lines.join("\n");
    item.append(title, info);
    panel.append(item);
  }
}

$("groq-limits").closest("details").addEventListener("toggle", drawGroqLimits);

function drawGeminiLimits() {
  const panel = $("gemini-limits");
  panel.replaceChildren();
  const usage = state.gemini_usage;
  if (!usage) return;
  const status = document.createElement("p");
  const reset = new Date(usage.reset_at * 1000).toLocaleString("ru-RU", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
  status.textContent = [
    state.gemini_models?.[state.gemini_model]?.[0] ?? "Gemini",
    `Суточная квота проекта: ${usage.limit}`,
    `Отправлено через DevChat: ${usage.used}`,
    `Остаток по DevChat: ≈ ${usage.remaining}`,
    `Следующий сброс: ${reset}`,
    "Запросы из других приложений в оценку не входят.",
  ].join("\n");
  panel.append(status);
  const studio = document.createElement("a");
  studio.href = "https://aistudio.google.com/rate-limit";
  studio.target = "_blank";
  studio.rel = "noopener noreferrer";
  studio.textContent = "Квоты в Google AI Studio";
  panel.append(studio);
}

$("gemini-limits").closest("details").addEventListener("toggle", async event => {
  if (!event.currentTarget.open) return;
  try {
    const current = await api("state");
    state.gemini_usage = current.gemini_usage;
    state.gemini_model = current.gemini_model;
    drawGeminiLimits();
  } catch (error) {
    notice(error.message);
  }
});

let searchMatches = [];
let searchIndex = 0;

function showMatch(index) {
  searchMatches[searchIndex]?.classList.remove("search-current");
  searchIndex = index;
  const match = searchMatches[index];
  match?.classList.add("search-current");
  match?.scrollIntoView({ block: "nearest" });
  $("chat-search-status").textContent = match ? `${index + 1} / ${searchMatches.length}`
    : $("chat-query").value.trim() ? "Нет совпадений" : "";
  $("chat-prev").disabled = $("chat-next").disabled = searchMatches.length < 2;
}

function findMessages() {
  searchMatches[searchIndex]?.classList.remove("search-current");
  const term = $("chat-query").value.trim().toLowerCase();
  searchMatches = term ? [...$("thread").querySelectorAll(".message")].filter(
    article => article.querySelector(".message-body").textContent.toLowerCase().includes(term)
  ) : [];
  showMatch(0);
}

function toggleSearch(open) {
  $("chat-search").hidden = !open;
  $("find-chat").setAttribute("aria-expanded", String(open));
  if (!open) $("chat-query").value = "";
  findMessages();
  if (open) $("chat-query").focus();
}

$("find-chat").addEventListener("click", () => toggleSearch($("chat-search").hidden));
$("chat-query").addEventListener("input", findMessages);
$("chat-search-close").addEventListener("click", () => {
  toggleSearch(false);
  $("find-chat").focus();
});
$("chat-next").addEventListener("click", () => showMatch((searchIndex + 1) % searchMatches.length));
$("chat-prev").addEventListener("click", () => showMatch((searchIndex + searchMatches.length - 1) % searchMatches.length));
$("chat-search").addEventListener("keydown", event => {
  if (event.key === "Escape") {
    event.preventDefault();
    $("chat-search-close").click();
  } else if (event.key === "Enter" && event.target === $("chat-query")) {
    event.preventDefault();
    $(event.shiftKey ? "chat-prev" : "chat-next").click();
  }
});

function drawMessages(messages) {
  const thread = $("thread");
  thread.replaceChildren();
  if (messages.length) {
    for (const message of messages) thread.append(messageArticle(message));
  } else {
    thread.append(welcomeMessage());
    if (!projectId) return;
  }
  $("conversation").scrollTop = messages.length ? $("conversation").scrollHeight : 0;
  if (!$("chat-search").hidden) findMessages();
}

function welcomeMessage() {
  const welcome = document.createElement("div");
  welcome.className = "welcome";
  const heading = document.createElement("h2");
  heading.textContent = projectId ? "С чем помочь?" : "Нет проектов";
  const description = document.createElement("p");
  if (!projectId) {
    description.textContent = "Создай проект, чтобы начать переписку.";
    welcome.append(heading, description, button("Создать проект", "primary", () => $("new-project").click()));
    return welcome;
  }
  const online = state.projects.find(item => item.id === projectId)?.cloud;
  description.textContent = online
    ? "Выбери пример или напиши свой вопрос."
    : "Сейчас открыт демо-чат. Для ответов моделей включи онлайн в этом проекте.";
  const suggestions = document.createElement("div");
  suggestions.className = "suggestions";
  const prompts = [
    ["code", "Разобрать код", "Разбери ошибку Django: приложение не видит новую миграцию."],
    ["translate", "Перевести текст", "Переведи на казахский: Начать урок"],
    ["explain", online ? "Объяснить тему" : "Проверить резерв",
      online ? "Объясни на простом примере, как работает API." : "Проверить переключение"],
  ];
  for (const [symbol, label, prompt] of prompts) {
    const suggestion = button(label, "", () => {
      $("prompt").value = prompt;
      $("prompt").focus();
    });
    suggestion.prepend(icon(symbol));
    suggestions.append(suggestion);
  }
  welcome.append($("landscape").content.cloneNode(true), heading, description, suggestions);
  return welcome;
}

function messageArticle(message) {
  const article = document.createElement("article");
  article.className = "message " + message.role;
  if (message.id != null) article.id = `message-${message.id}`;
  const meta = document.createElement("div");
  meta.className = "meta";
  meta.textContent = message.role === "user" ? "Ты" : [
    labels[message.mode], message.model, message.fallback ? "Резерв" : "",
  ].filter(Boolean).join(" · ");
  article.append(meta);
  const body = document.createElement("div");
  body.className = "message-body";
  appendText(body, message.content, message.role === "assistant");
  article.append(body);
  if (message.sources?.length) article.append(messageSources(message.sources));
  const actions = messageActions(message);
  if (actions.childElementCount) article.append(actions);
  return article;
}

function messageSources(entries) {
  const sources = document.createElement("details");
  sources.className = "message-sources";
  sources.open = true;
  const summary = document.createElement("summary");
  summary.textContent = "Источники веб-поиска";
  const list = document.createElement("ol");
  for (const source of entries) {
    let url;
    try { url = new URL(source.url); } catch { continue; }
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) continue;
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = source.title;
    item.append(link);
    list.append(item);
  }
  sources.append(summary, list);
  return sources;
}

function messageActions(message) {
  const actions = document.createElement("div");
  actions.className = "message-actions";
  if (message.role === "assistant") {
    const copy = button("Копировать ответ", "", async () => {
      try {
        await navigator.clipboard.writeText(message.content);
        notice("Ответ скопирован.");
      } catch {
        notice("Не удалось скопировать ответ. Выдели и скопируй текст вручную.");
      }
    });
    actions.append(copy);
  } else if (message.role === "user") {
    actions.append(button("В поле ввода", "", () => {
      const input = $("prompt");
      const text = message.content.replace(/\n\n\[Фото приложено\]$/, "");
      const previous = input.value.trimEnd();
      if (text && previous !== text) {
        input.value = [previous, text].filter(Boolean).join("\n\n").slice(0, input.maxLength);
      }
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    }));
  }
  return actions;
}

let projectSearchVersion = 0;
$("project-search").addEventListener("click", () => {
  if (!projectId || busy) return;
  projectSearchVersion++;
  $("project-search-form").reset();
  $("project-search-results").replaceChildren();
  $("project-search-status").textContent = "";
  $("project-search-dialog").showModal();
});

$("project-search-form").addEventListener("submit", async event => {
  event.preventDefault();
  const project = projectId;
  const version = ++projectSearchVersion;
  const query = $("project-query").value.trim();
  if (!query) return;
  const list = $("project-search-results");
  const status = $("project-search-status");
  list.replaceChildren();
  status.textContent = "Ищу…";
  try {
    const { results, truncated } = await api(`projects/${project}/search`, { query });
    if (version !== projectSearchVersion || project !== projectId || !$("project-search-dialog").open) return;
    for (const result of results) {
      const item = document.createElement("li");
      const open = button("", "", async () => {
        $("project-search-dialog").close();
        showProjects(false);
        toggleSearch(false);
        chatId = result.chat_id;
        await select();
        if (projectId !== project || chatId !== result.chat_id) return;
        const message = $(`message-${result.id}`);
        if (!message) {
          notice("Сообщение больше недоступно.");
          return;
        }
        message.classList.add("search-current");
        message.tabIndex = -1;
        message.focus({ preventScroll: true });
        message.scrollIntoView({ block: "center" });
      });
      const title = document.createElement("strong");
      title.textContent = result.title + (result.role === "user" ? " · Ты" : " · DevChat");
      const snippet = document.createElement("span");
      snippet.textContent = result.snippet;
      open.append(title, snippet);
      item.append(open);
      list.append(item);
    }
    status.textContent = truncated ? "Показано 50 последних совпадений. Уточни запрос."
      : results.length ? `Совпадений: ${results.length}` : "Нет совпадений";
  } catch (error) {
    if (version === projectSearchVersion && $("project-search-dialog").open) status.textContent = error.message;
  }
});

const drafts = new Map();
let draftId;
function rememberSelection() {
  if (chatId) lastChats[projectId] = chatId;
  else if (projectId) delete lastChats[projectId];
  try {
    localStorage.setItem("devchat-selection", JSON.stringify({ projectId, chatId, byProject: lastChats }));
  } catch {
    console.warn("DevChat could not save the selected chat in browser storage.");
  }
}

async function select(keepDraft = false) {
  const nextId = projectId + "/" + (chatId ?? "new");
  if (draftId !== nextId) {
    toggleSearch(false);
    if (keepDraft) {
      drafts.delete(draftId);
    } else {
      if (draftId && $("prompt").value) drafts.set(draftId, $("prompt").value);
      $("prompt").value = drafts.get(nextId) || "";
      drafts.delete(nextId);
      clearPhoto();
    }
    draftId = nextId;
  }
  const currentProject = projectId;
  const currentChat = chatId;
  loadedChatId = undefined;
  loadedMessages = [];
  rememberSelection();
  notice();
  drawSidebar();
  const result = currentChat ? await api("chats/" + currentChat) : { messages: [] };
  if (projectId === currentProject && chatId === currentChat) {
    loadedChatId = currentChat;
    loadedMessages = result.messages;
    drawMessages(result.messages);
  }
}

async function newChat(keepDraft = false) {
  const target = projectId;
  const result = await api("chats", { project: target });
  state = await api("state");
  if (target === projectId) {
    chatId = result.id;
    await select(keepDraft);
    $("prompt").focus();
  }
  return result.id;
}

$("new-project").addEventListener("click", () => {
  if (busy) return;
  $("project-form").reset();
  $("project-dialog").showModal();
});
$("project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = event.submitter;
  submit.disabled = true;
  try {
    const result = await api("projects", { title: $("project-title").value });
    state = await api("state");
    projectId = result.id;
    chatId = undefined;
    $("project-dialog").close();
    showProjects(false);
    await select();
  } catch (error) {
    $("project-dialog").close();
    notice(error.message);
  } finally {
    submit.disabled = false;
  }
});
document.querySelectorAll("[data-close]").forEach((item) => {
  item.addEventListener("click", () => item.closest("dialog").close());
});

let memoryView;

function editMemory(view, note) {
  view.editId = note?.id;
  $("memory-note").value = note?.note || "";
  $("save-memory").textContent = note ? "Сохранить правку" : "Добавить заметку";
  $("cancel-memory-edit").hidden = !note;
  if (note) $("memory-note").focus();
}

function drawMemory(view, notes) {
  const list = $("memory-list");
  list.replaceChildren();
  if (!notes.length) {
    const empty = document.createElement("li");
    empty.textContent = "Заметок пока нет.";
    list.append(empty);
  }
  for (const note of notes) {
    const entry = document.createElement("li");
    const text = document.createElement("p");
    text.textContent = note.note;
    const actions = document.createElement("div");
    actions.className = "dialog-actions";
    actions.append(button("Исправить", "", () => editMemory(view, note)));
    actions.append(button("Удалить", "", () => {
      if (window.confirm("Удалить эту заметку из памяти проекта?")) {
        return updateMemory(view, "delete", { id: note.id });
      }
    }));
    entry.append(text, actions);
    list.append(entry);
  }
}

async function updateMemory(view, action, data) {
  if (view.saving || !view.ready) return;
  view.saving = true;
  $("save-memory").disabled = true;
  try {
    const result = await api(`projects/${view.project}/memory/${action}`, data);
    if (memoryView === view && $("memory-dialog").open) {
      if (action !== "delete" || view.editId === data.id) editMemory(view);
      drawMemory(view, result.notes);
      $("memory-status").textContent = action === "delete" ? "Заметка удалена." : "Заметка сохранена.";
    }
  } catch (error) {
    if (memoryView === view && $("memory-dialog").open) $("memory-status").textContent = error.message;
  } finally {
    view.saving = false;
    if (memoryView === view) $("save-memory").disabled = false;
  }
}

$("open-memory").addEventListener("click", async () => {
  const project = state.projects.find(item => item.id === projectId);
  if (!project) return;
  const view = { project: project.id, ready: false, saving: false };
  memoryView = view;
  $("memory-scope").textContent = `${project.title} · Передача модели ${project.share_memory ? "разрешена" : "выключена"}`;
  $("memory-list").replaceChildren();
  $("memory-status").textContent = "Загружаю заметки…";
  editMemory(view);
  $("save-memory").disabled = true;
  $("memory-dialog").showModal();
  try {
    const result = await api(`projects/${view.project}/memory`);
    if (memoryView !== view || !$("memory-dialog").open) return;
    view.ready = true;
    drawMemory(view, result.notes);
    $("save-memory").disabled = false;
    $("memory-status").textContent = "";
  } catch (error) {
    if (memoryView === view && $("memory-dialog").open) $("memory-status").textContent = error.message;
  }
});
$("memory-form").addEventListener("submit", event => {
  event.preventDefault();
  const view = memoryView;
  if (!view) return;
  const text = $("memory-note").value.trim();
  if (!text) return;
  updateMemory(view, view.editId ? "edit" : "add", { id: view.editId, note: text });
});
$("cancel-memory-edit").addEventListener("click", () => {
  if (memoryView && !memoryView.saving) editMemory(memoryView);
});

$("settings").addEventListener("click", () => {
  $("key-form").reset();
  for (const provider of ["gemini", "openrouter"]) {
    const menu = $(provider + "-model");
    menu.replaceChildren();
    for (const [id, label] of Object.entries(state[provider + "_models"] ?? {})) {
      const option = document.createElement("option");
      option.value = id;
      option.textContent = provider === "gemini" ? `${label[0]} · ${label[1]} запросов/день` : label;
      menu.append(option);
    }
    menu.value = state[provider + "_model"];
  }
  $("key-status").textContent = state.providers.length ? "Ключи добавлены: " + state.providers.join(", ") : "Ключи пока не добавлены.";
  $("key-dialog").showModal();
});

for (const provider of ["gemini", "openrouter"]) {
  $(provider + "-model").addEventListener("change", async event => {
    const menu = event.target;
    menu.disabled = true;
    try {
      state = await api(provider + "/model", { model: menu.value });
      drawGeminiLimits();
      $("key-status").textContent = "Бесплатная модель для резерва сохранена.";
    } catch (error) {
      $("key-status").textContent = error.message;
    } finally {
      menu.value = state[provider + "_model"];
      menu.disabled = false;
    }
  });
}

async function saveKeys(values) {
  try {
    state = await api("keys", values);
    $("key-form").reset();
    $("openrouter-model").value = state.openrouter_model;
    $("gemini-model").value = state.gemini_model;
    $("key-status").textContent = state.providers.length ? "Ключи добавлены: " + state.providers.join(", ") + ". Проверь их сообщением в онлайн-чате." : "Ключи удалены.";
  } catch (error) {
    $("key-status").textContent = error.message;
  }
}

$("key-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const values = {};
  for (const provider of ["groq", "openrouter", "gemini"]) {
    const key = $(provider).value.trim();
    if (key) values[provider] = key;
  }
  if (!Object.keys(values).length) {
    $("key-status").textContent = "Вставь ключ хотя бы одного сервиса.";
    return;
  }
  saveKeys(values);
});
$("clear-keys").addEventListener("click", () => {
  if (window.confirm("Удалить все сохранённые ключи моделей с этого ПК?")) {
    saveKeys({ groq: "", openrouter: "", gemini: "" });
  }
});

for (const [id, setting] of [["allow-gemini", "gemini-reserve"], ["share-history", "share-history"], ["auto-search", "auto-search"], ["share-memory", "share-memory"]]) {
$(id).addEventListener("change", async event => {
  const checkbox = event.target;
  const activeProject = projectId;
  const enabled = checkbox.checked;
  checkbox.disabled = true;
  try {
    await api("projects/" + activeProject + "/" + setting, { enabled });
    state = await api("state");
  } catch (error) {
    notice(error.message);
  } finally {
    drawSidebar();
  }
});
}

function exportFilename(response) {
  const disposition = response.headers.get("Content-Disposition") || "";
  const encodedName = disposition.match(/(?:^|;\s*)filename\*=UTF-8''([^;]+)/i)?.[1];
  if (!encodedName) return "devchat-chat.md";
  try {
    return decodeURIComponent(encodedName);
  } catch {
    return "devchat-chat.md";
  }
}

$("export-chat").addEventListener("click", async () => {
  if (busy) return;
  if (!chatId || loadedChatId !== chatId || !loadedMessages.length) {
    notice("В этом чате пока нет сообщений для экспорта.");
    return;
  }
  const targetChat = chatId;
  $("export-chat").disabled = true;
  try {
    const response = await fetch("/api/chats/" + targetChat + "/export");
    if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      throw new Error(result.error || "Не удалось экспортировать чат.");
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = exportFilename(response);
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    notice("Чат экспортирован в Markdown.");
  } catch (error) {
    notice(error.message);
  } finally {
    $("export-chat").disabled = false;
  }
});

$("cloud").addEventListener("click", async () => {
  if (busy) return;
  const project = state.projects.find((item) => item.id === projectId);
  if (!project) return;
  if (!project.cloud && !state.providers.length) {
    $("settings").click();
    return;
  }
  if (!project.cloud && !window.confirm("Новые сообщения проекта будут отправляться подключённым сервисам. Для продолжения по прошлой переписке включи передачу истории в «Приватности». Включить онлайн-ответы?")) return;
  try {
    await api("projects/" + project.id + "/cloud", { cloud: !project.cloud });
    state = await api("state");
    await select();
  } catch (error) {
    notice(error.message);
  }
});

function clearPhoto() {
  photo = null;
  $("photo-file").value = "";
  $("photo-preview").removeAttribute("src");
  $("photo-preview").hidden = true;
  $("remove-photo").hidden = true;
}

$("choose-photo").addEventListener("click", () => {
  if (!busy) $("photo-file").click();
});
$("remove-photo").addEventListener("click", () => {
  if (!busy) clearPhoto();
});
$("photo-file").addEventListener("change", async event => {
  const file = event.target.files[0];
  if (!file || busy) return;
  clearPhoto();
  if (file.size > 25 * 1024 * 1024) {
    notice("Фото слишком большое. Выбери файл до 25 МБ.");
    return;
  }
  const targetDraft = draftId;
  const url = URL.createObjectURL(file);
  $("choose-photo").disabled = true;
  $("send").disabled = true;
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    if (draftId !== targetDraft) return;
    const scale = Math.min(1, 1800 / Math.max(image.naturalWidth, image.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const data = canvas.toDataURL("image/jpeg", 0.85);
    if (data.length > 2_800_000) throw new Error("Фото слишком большое после сжатия.");
    photo = data;
    $("photo-preview").src = data;
    $("photo-preview").hidden = false;
    $("remove-photo").hidden = false;
    notice("Фото приложено. При отправке его получит модель Groq.");
  } catch {
    notice("Не удалось подготовить фото. Попробуй JPEG, PNG или скриншот.");
  } finally {
    URL.revokeObjectURL(url);
    $("choose-photo").disabled = false;
    $("send").disabled = false;
  }
});

$("composer").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("prompt");
  const image = photo;
  const text = input.value.trim() || (image ? "Что на фото? Прочитай видимый текст." : "");
  if (busy || !projectId || $("send").disabled) return;
  if (!text) {
    input.focus();
    notice("Напиши сообщение или прикрепи фото.");
    return;
  }
  busy = true;
  $("send").disabled = true;
  input.readOnly = true;
  let pending;
  try {
    const id = chatId || await newChat(true);
    const history = await api("chats/" + id);
    drawMessages([...history.messages, { role: "user", content: text }]);
    pending = true;
    notice("Готовлю ответ…");
    const data = { text, mode: $("mode").value };
    if (image) data.image = image;
    const result = await api("chats/" + id + "/messages", data);
    input.value = "";
    clearPhoto();
    loadedChatId = id;
    loadedMessages = result.messages;
    drawMessages(result.messages);
    notice(result.notice);
  } catch (error) {
    if (pending && chatId) {
      try {
        const result = await api("chats/" + chatId);
        loadedChatId = chatId;
        loadedMessages = result.messages;
        drawMessages(result.messages);
        if (result.messages.at(-1)?.content === text && result.messages.at(-1)?.role === "user") input.value = "";
      } catch {
        console.warn("DevChat could not reload the chat after a send error. The draft was kept.");
      }
    }
    notice(error.message);
  } finally {
    try {
      state = await api("state");
      drawSidebar();
    } catch {
      console.warn("DevChat could not refresh project state after sending.");
    }
    busy = false;
    $("send").disabled = false;
    input.readOnly = false;
    input.focus();
  }
});
$("prompt").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("composer").requestSubmit();
  }
});

async function start() {
  state = await api("state");
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem("devchat-selection") || "{}") || {}; }
  catch { saved = {}; }
  if (saved.byProject && typeof saved.byProject === "object" && !Array.isArray(saved.byProject)) {
    lastChats = saved.byProject;
  }
  const savedProject = state.projects.find(project => project.id === saved.projectId);
  projectId = savedProject?.id ?? mostRecentChat(state.chats)?.project_id ?? state.projects[0]?.id;
  chatId = preferredChat(projectId, savedProject ? saved.chatId ?? lastChats[projectId] : undefined);
  await select();
}
start().catch((error) => notice(error.message));
