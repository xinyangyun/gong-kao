const $ = (selector) => document.querySelector(selector);
const state = {path: "", selectedPath: "", dirty: false};
const fence = String.fromCharCode(96).repeat(3);

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: {"Content-Type": "application/json"},
    ...options
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "请求失败");
  return data;
}

function escapeHtml(value) {
  return value.replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;"
  })[character]);
}

function renderInline(value) {
  let result = escapeHtml(value);
  result = result.replace(/\*\*([^*]+)\*\*/g, (match, text) => "<strong>" + text + "</strong>");
  result = result.replace(/\*([^*]+)\*/g, (match, text) => "<em>" + text + "</em>");
  return result;
}

function renderMarkdown(markdown) {
  const lines = markdown.replace(/\r\n?/g, "\n").split("\n");
  const output = [];
  let listType = "";
  let codeLines = null;
  const closeList = () => {
    if (listType) output.push("</" + listType + ">");
    listType = "";
  };
  lines.forEach((line) => {
    if (line.trim().startsWith(fence)) {
      closeList();
      if (codeLines !== null) {
        output.push("<pre><code>" + escapeHtml(codeLines.join("\n")) + "</code></pre>");
        codeLines = null;
      } else {
        codeLines = [];
      }
      return;
    }
    if (codeLines !== null) {
      codeLines.push(line);
      return;
    }
    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    const unordered = line.match(/^\s*[-*+]\s+(.+)$/);
    const ordered = line.match(/^\s*\d+\.\s+(.+)$/);
    if (heading) {
      closeList();
      const level = heading[1].length;
      output.push("<h" + level + ">" + renderInline(heading[2]) + "</h" + level + ">");
    } else if (unordered || ordered) {
      const nextType = unordered ? "ul" : "ol";
      if (listType !== nextType) {
        closeList();
        listType = nextType;
        output.push("<" + listType + ">");
      }
      output.push("<li>" + renderInline((unordered || ordered)[1]) + "</li>");
    } else if (/^\s*>\s?/.test(line)) {
      closeList();
      output.push("<blockquote>" + renderInline(line.replace(/^\s*>\s?/, "")) + "</blockquote>");
    } else if (/^\s*([-*_]\s*){3,}$/.test(line)) {
      closeList();
      output.push("<hr>");
    } else if (line.trim()) {
      closeList();
      output.push("<p>" + renderInline(line) + "</p>");
    } else {
      closeList();
    }
  });
  closeList();
  if (codeLines !== null) output.push("<pre><code>" + escapeHtml(codeLines.join("\n")) + "</code></pre>");
  $("#markdownPreview").innerHTML = output.join("\n") || '<p class="preview-empty">预览会显示在这里</p>';
}

function setDirty(dirty) {
  state.dirty = dirty;
  $("#saveButton").disabled = !state.selectedPath || !dirty;
  $("#saveStatus").textContent = dirty ? "有未保存的修改" : "";
}

function setFolder(path) {
  state.path = path;
  $("#currentFolder").textContent = path ? "/ " + path : "/ 根目录";
}

function buildTree(entries, container, depth = 0) {
  entries.forEach((entry) => {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "tree-row";
    row.style.paddingLeft = (8 + depth * 14) + "px";
    row.title = entry.path;
    row.setAttribute("aria-current", entry.path === state.selectedPath ? "page" : "false");
    if (entry.path === state.selectedPath) row.classList.add("active");
    const marker = document.createElement("span");
    marker.className = "tree-marker";
    marker.textContent = entry.type === "folder" ? "▸" : "·";
    const label = document.createElement("span");
    label.textContent = entry.name;
    row.append(marker, label);
    container.appendChild(row);
    if (entry.type === "folder") {
      const children = document.createElement("div");
      children.className = "tree-children";
      children.hidden = true;
      buildTree(entry.children, children, depth + 1);
      row.addEventListener("click", () => {
        children.hidden = !children.hidden;
        marker.textContent = children.hidden ? "▸" : "▾";
        setFolder(entry.path);
      });
      container.appendChild(children);
    } else {
      row.addEventListener("click", () => openDocument(entry.path));
    }
  });
}

async function loadTree() {
  const entries = await api("/api/materials/tree");
  const tree = $("#materialsTree");
  tree.replaceChildren();
  if (!entries.length) {
    const empty = document.createElement("div");
    empty.className = "tree-empty";
    empty.textContent = "资料目录为空";
    tree.appendChild(empty);
  } else {
    buildTree(entries, tree);
  }
}

async function openDocument(path) {
  if (state.dirty && !window.confirm("当前文件有未保存的修改，确定切换吗？")) return;
  try {
    const document = await api("/api/materials/document?path=" + encodeURIComponent(path));
    state.selectedPath = document.path;
    setFolder(document.path.includes("/") ? document.path.slice(0, document.path.lastIndexOf("/")) : "");
    $("#documentName").textContent = document.path;
    $("#markdownEditor").disabled = false;
    $("#markdownEditor").value = document.content;
    renderMarkdown(document.content);
    setDirty(false);
    await loadTree();
  } catch (error) {
    window.alert(error.message);
  }
}

$("#markdownEditor").addEventListener("input", (event) => {
  renderMarkdown(event.currentTarget.value);
  setDirty(true);
});

$("#saveButton").addEventListener("click", async () => {
  if (!state.selectedPath) return;
  const button = $("#saveButton");
  button.disabled = true;
  try {
    await api("/api/materials/document", {
      method: "PUT",
      body: JSON.stringify({path: state.selectedPath, content: $("#markdownEditor").value})
    });
    setDirty(false);
    $("#saveStatus").textContent = "已保存";
  } catch (error) {
    $("#saveStatus").textContent = error.message;
    $("#saveButton").disabled = false;
  }
});

$("#newFolderButton").addEventListener("click", async () => {
  const name = window.prompt("文件夹名称");
  if (!name || !name.trim()) return;
  try {
    await api("/api/materials/folders", {
      method: "POST",
      body: JSON.stringify({path: state.path, name})
    });
    await loadTree();
  } catch (error) {
    window.alert(error.message);
  }
});

$("#newFileButton").addEventListener("click", async () => {
  const name = window.prompt("Markdown 文件名称");
  if (!name || !name.trim()) return;
  try {
    const result = await api("/api/materials/files", {
      method: "POST",
      body: JSON.stringify({path: state.path, name})
    });
    await loadTree();
    await openDocument(result.path);
  } catch (error) {
    window.alert(error.message);
  }
});

renderMarkdown("");
loadTree().catch((error) => {
  $("#materialsTree").textContent = error.message;
});
