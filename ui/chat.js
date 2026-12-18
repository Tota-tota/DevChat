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

function drawSidebar() {
  drawGroqLimits();
  drawGeminiLimits();
  const navigation = $("projects");
  navigation.replaceChildren();
  for (const project of state.projects) {
    navigation.append(button(project.title, "project", async () => {
      projectId = project.id;
      chatId = state.chats.find((chat) => chat.project_id === projectId)?.id;
      await select();
    }, project.id === projectId));
    if (project.id !== projectId) continue;
    const list = document.createElement("div");
    list.className = "chat-list";
    list.append(button("+ Новый чат", "chat new-chat", newChat));
    for (const chat of state.chats.filter((item) => item.project_id === projectId)) {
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
          chatId = state.chats.find(item => item.project_id === projectId)?.id;
          showProjects(false);
          await select();
        } else {
          drawSidebar();
        }
      });
      remove.setAttribute("aria-label", `Удалить чат «${chat.title}»`);
      remove.title = "Удалить чат";
      row.append(open, remove);
      list.append(row);
    }
    navigation.append(list);
  }
  const project = state.projects.find((item) => item.id === projectId);
  $("project-name").textContent = project?.title || "DevChat";
  $("project-status").textContent = project?.cloud ? "Онлайн · только для разрешённых данных" : "Демо · без отправки в интернет";
  $("cloud").textContent = project?.cloud ? "Выключить онлайн" : "Включить онлайн";
  $("cloud").disabled = fromWiFi;
  if (fromWiFi) $("cloud").title = "Режим проекта меняется на Windows-ПК";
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

function drawMessages(messages) {
  const thread = $("thread");
  thread.replaceChildren();
  if (!messages.length) {
    const welcome = document.createElement("div");
    welcome.className = "welcome";
    const heading = document.createElement("h2");
    heading.textContent = "С чем помочь?";
    const description = document.createElement("p");
    description.textContent = "Напиши задачу своими словами. В режиме «Авто» модель выбирается сама.";
    const suggestions = document.createElement("div");
    suggestions.className = "suggestions";
    const prompts = [
      ["Перевести текст", "Переведи на казахский: Начать урок"],
      ["Разобрать ошибку", "Разбери ошибку Django: приложение не видит новую миграцию."],
    ];
    if (!state.projects.find((item) => item.id === projectId)?.cloud) {
      prompts.push(["Попробовать резерв", "Проверить переключение"]);
    }
    for (const [label, prompt] of prompts) {
      suggestions.append(button(label, "", () => {
        $("prompt").value = prompt;
        $("prompt").focus();
      }));
    }
    welcome.append(heading, description, suggestions);
    thread.append(welcome);
  }
  for (const message of messages) {
    const article = document.createElement("article");
    article.className = "message " + message.role;
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = message.role === "user" ? "Ты" : [
      labels[message.mode], message.model, message.fallback ? "Резерв" : "",
    ].filter(Boolean).join(" · ");
    article.append(meta);
    appendText(article, message.content, message.role === "assistant");
    if (message.sources?.length) {
      const sources = document.createElement("details");
      sources.className = "message-sources";
      sources.open = true;
      const summary = document.createElement("summary");
      summary.textContent = "Источники веб-поиска";
      const list = document.createElement("ol");
      for (const source of message.sources) {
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
      article.append(sources);
    }
    thread.append(article);
  }
  $("conversation").scrollTop = $("conversation").scrollHeight;
}

async function select() {
  const currentProject = projectId;
  const currentChat = chatId;
  localStorage.setItem("devchat-selection", JSON.stringify({ projectId, chatId }));
  notice();
  drawSidebar();
  const result = currentChat ? await api("chats/" + currentChat) : { messages: [] };
  if (projectId === currentProject && chatId === currentChat) drawMessages(result.messages);
}

async function newChat() {
  const target = projectId;
  const result = await api("chats", { project: target });
  state = await api("state");
  if (target === projectId) {
    chatId = result.id;
    await select();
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
  saveKeys(values);
});
$("clear-keys").addEventListener("click", () => saveKeys({ groq: "", openrouter: "", gemini: "" }));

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

$("cloud").addEventListener("click", async () => {
  if (busy) return;
  const project = state.projects.find((item) => item.id === projectId);
  if (!project) return;
  if (!project.cloud && !state.providers.length) {
    $("settings").click();
    return;
  }
  if (!project.cloud && !window.confirm("Сообщения и история новых чатов этого проекта будут отправляться подключённым сервисам. Используй только данные, которыми можно делиться. Включить онлайн-ответы?")) return;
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
  const url = URL.createObjectURL(file);
  $("choose-photo").disabled = true;
  $("send").disabled = true;
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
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
  if (!text || busy || !projectId || $("send").disabled) return;
  busy = true;
  $("send").disabled = true;
  input.readOnly = true;
  let pending;
  try {
    const id = chatId || await newChat();
    const history = await api("chats/" + id);
    drawMessages([...history.messages, { role: "user", content: text }]);
    pending = true;
    notice("Готовлю ответ…");
    const data = { text, mode: $("mode").value };
    if (image) data.image = image;
    const result = await api("chats/" + id + "/messages", data);
    input.value = "";
    clearPhoto();
    drawMessages(result.messages);
    notice(result.notice);
  } catch (error) {
    if (pending && chatId) {
      try {
        const result = await api("chats/" + chatId);
        drawMessages(result.messages);
        if (result.messages.at(-1)?.content === text && result.messages.at(-1)?.role === "user") input.value = "";
      } catch {
        // Keep the draft if the application cannot confirm the saved message.
      }
    }
    notice(error.message);
  } finally {
    try {
      state = await api("state");
      drawSidebar();
    } catch {
      // Preserve the visible conversation if a refresh fails.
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
  catch { /* Start with the first project if browser storage is unavailable. */ }
  projectId = state.projects.find((project) => project.id === saved.projectId)?.id || state.projects[0]?.id;
  const chats = state.chats.filter((chat) => chat.project_id === projectId);
  chatId = chats.find((chat) => chat.id === saved.chatId)?.id || chats[0]?.id;
  await select();
}
start().catch((error) => notice(error.message));
