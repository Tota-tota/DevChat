function appendInline(parent, text) {
  const tokens = /`([^`]+)`|\*\*([^*]+)\*\*|\*([^*]+)\*/g;
  let offset = 0;
  for (const match of text.matchAll(tokens)) {
    parent.append(text.slice(offset, match.index));
    const element = document.createElement(match[1] ? "code" : match[2] ? "strong" : "em");
    element.textContent = match[1] ?? match[2] ?? match[3];
    parent.append(element);
    offset = match.index + match[0].length;
  }
  parent.append(text.slice(offset));
}

function tableCells(line) {
  return line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "")
    .split(/(?<!\\)\|/).map(cell => cell.trim().replace(/\\\|/g, "|"));
}

function appendMarkdown(container, block) {
  const lines = block.split(/\r?\n/);
  const separator = /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/;
  const listItem = /^\s*(?:(\d+)[.)]|[-+*])\s+(.+)$/;
  let paragraph = [];
  function flush() {
    if (!paragraph.length) return;
    const element = document.createElement("p");
    element.className = "text";
    appendInline(element, paragraph.join("\n"));
    container.append(element);
    paragraph = [];
  }
  for (let i = 0; i < lines.length;) {
    const line = lines[i];
    const header = tableCells(line);
    const next = lines[i + 1];
    if (line.includes("|") && separator.test(next ?? "") && header.length === tableCells(next).length) {
      flush();
      i = appendMarkdownTable(container, lines, i, header);
    } else if (listItem.test(line)) {
      flush();
      i = appendMarkdownList(container, lines, i, listItem);
    } else {
      if (line.trim()) paragraph.push(line);
      else flush();
      i++;
    }
  }
  flush();
}

function appendMarkdownTable(container, lines, i, header) {
  const wrapper = document.createElement("div");
  wrapper.className = "table-scroll";
  const table = document.createElement("table");
  const heading = document.createElement("thead");
  const body = document.createElement("tbody");
  function addRow(group, cells, tag) {
    const row = document.createElement("tr");
    for (let column = 0; column < header.length; column++) {
      const cell = document.createElement(tag);
      if (tag === "th") cell.scope = "col";
      appendInline(cell, cells[column] ?? "");
      row.append(cell);
    }
    group.append(row);
  }
  addRow(heading, header, "th");
  i += 2;
  while (/^\s*\|/.test(lines[i] ?? "")) {
    const cells = tableCells(lines[i]);
    if (cells.length !== header.length) break;
    addRow(body, cells, "td");
    i++;
  }
  table.append(heading, body);
  wrapper.append(table);
  container.append(wrapper);
  return i;
}

function appendMarkdownList(container, lines, i, listItem) {
  const line = lines[i];
  const ordered = Boolean(line.match(listItem)[1]);
  const list = document.createElement(ordered ? "ol" : "ul");
  if (ordered) list.start = Number(line.match(listItem)[1]);
  let item;
  while ((item = (lines[i] ?? "").match(listItem)) && Boolean(item[1]) === ordered) {
    const entry = document.createElement("li");
    appendInline(entry, item[2]);
    list.append(entry);
    i++;
  }
  container.append(list);
  return i;
}

export function appendText(container, content, markdown) {
  if (!markdown) {
    const text = document.createElement("p");
    text.className = "text";
    text.textContent = content;
    container.append(text);
    return;
  }
  const fence = String.fromCharCode(96).repeat(3);
  const blocks = content.split(fence);
  blocks.forEach((block, index) => {
    if (index % 2 && index < blocks.length - 1) {
      const pre = document.createElement("pre");
      const code = document.createElement("code");
      code.textContent = block.replace(/^[\w.+#-]*\r?\n/, "").trimEnd();
      pre.append(code);
      container.append(pre);
    } else if (block) {
      appendMarkdown(container, block);
    }
  });
}
