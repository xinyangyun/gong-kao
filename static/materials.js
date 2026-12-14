const $ = (selector) => document.querySelector(selector);
const state = {path: "", selectedPath: "", dirty: false, mode: "preview", expandedPaths: new Set(), draggedPath: ""};
const recentMaterialsKey = "recentMaterials";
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
    const ordered = line.match(/^\s*(\d+)\.\s+(.+)$/);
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
      const itemText = unordered ? unordered[1] : ordered[2];
      const itemValue = ordered ? ' value="' + ordered[1] + '"' : "";
      output.push("<li" + itemValue + ">" + renderInline(itemText) + "</li>");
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
  $("#editSaveButton").disabled = !state.selectedPath;
  $("#saveStatus").textContent = dirty ? "有未保存的修改" : "";
}

function setMode(mode) {
  state.mode = mode;
  const area = $(".document-area");
  area.classList.toggle("editing", mode === "edit");
  area.classList.toggle("previewing", mode === "preview");
  $("#editSaveButton").textContent = mode === "edit" ? "保存" : "编辑";
  $("#markdownEditor").disabled = mode !== "edit";
}

function renderRecentMaterials() {
  const list = $("#materialsRecentList");
  let recent = [];
  try {
    const stored = JSON.parse(localStorage.getItem(recentMaterialsKey) || "[]");
    if (Array.isArray(stored)) recent = stored.filter((item) => item && typeof item.path === "string" && item.path).slice(0, 3);
  } catch {}
  list.replaceChildren();
  recent.forEach((item) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "materials-recent-link";
    button.textContent = item.path;
    button.title = item.path;
    button.addEventListener("click", () => openDocument(item.path));
    list.appendChild(button);
  });
  $("#materialsRecentEmpty").hidden = recent.length > 0;
}

function setFolder(path) {
  state.path = path;
  $("#currentFolder").textContent = path ? "/ " + path : "/ 根目录";
}

function buildTree(entries, container, depth = 0) {
  entries.forEach((entry) => {
    const item = document.createElement("div");
    item.className = "tree-item";
    const row = document.createElement("button");
    row.type = "button";
    row.className = "tree-row";
    row.draggable = entry.type === "file";
    row.style.paddingLeft = (8 + depth * 14) + "px";
    row.title = entry.path;
    row.setAttribute("aria-current", entry.path === state.selectedPath ? "page" : "false");
    if (entry.path === state.selectedPath) row.classList.add("active");
    const marker = document.createElement("span");
    marker.className = "tree-marker";
    const isExpanded = entry.type === "folder" && state.expandedPaths.has(entry.path);
    marker.textContent = entry.type === "folder" ? (isExpanded ? "▾" : "▸") : "·";
    const label = document.createElement("span");
    label.className = "tree-label";
    label.textContent = entry.name;
    row.append(marker, label);
    if (entry.type === "file") {
      row.addEventListener("dragstart", (event) => {
        state.draggedPath = entry.path;
        event.dataTransfer.setData("text/plain", entry.path);
        event.dataTransfer.effectAllowed = "move";
        row.classList.add("dragging");
      });
      row.addEventListener("dragend", () => {
        state.draggedPath = "";
        row.classList.remove("dragging", "drag-over-before", "drag-over-after");
        document.querySelectorAll(".tree-row.drag-over-before, .tree-row.drag-over-after").forEach((element) => {
          element.classList.remove("drag-over-before", "drag-over-after");
        });
      });
      row.addEventListener("dragover", (event) => {
        const sourcePath = state.draggedPath;
        const sourceParent = sourcePath.includes("/") ? sourcePath.slice(0, sourcePath.lastIndexOf("/")) : "";
        const targetParent = entry.path.includes("/") ? entry.path.slice(0, entry.path.lastIndexOf("/")) : "";
        if (!sourcePath || sourceParent !== targetParent || sourcePath === entry.path) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        const placement = event.clientY < row.getBoundingClientRect().top + row.offsetHeight / 2 ? "before" : "after";
        row.classList.toggle("drag-over-before", placement === "before");
        row.classList.toggle("drag-over-after", placement === "after");
      });
      row.addEventListener("dragleave", () => row.classList.remove("drag-over-before", "drag-over-after"));
      row.addEventListener("drop", (event) => {
        const sourcePath = state.draggedPath || event.dataTransfer.getData("text/plain");
        if (!sourcePath || sourcePath === entry.path) return;
        event.preventDefault();
        const placement = row.classList.contains("drag-over-after") ? "after" : "before";
        state.draggedPath = "";
        row.classList.remove("drag-over-before", "drag-over-after");
        reorderFile(sourcePath, entry.path, placement);
      });
    }
    const actions = document.createElement("div");
    actions.className = "tree-actions";
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "tree-delete";
    remove.textContent = "删除";
    remove.title = "删除" + (entry.type === "folder" ? "文件夹" : "文件") + "：" + entry.name;
    remove.setAttribute("aria-label", remove.title);
    remove.addEventListener("click", (event) => {
      event.stopPropagation();
      deleteEntry(entry);
    });
    actions.appendChild(remove);
    item.append(row, actions);
    container.appendChild(item);
    if (entry.type === "folder") {
      const children = document.createElement("div");
      children.className = "tree-children";
      children.hidden = !isExpanded;
      buildTree(entry.children, children, depth + 1);
      row.addEventListener("click", () => {
        children.hidden = !children.hidden;
        marker.textContent = children.hidden ? "▸" : "▾";
        if (children.hidden) state.expandedPaths.delete(entry.path);
        else state.expandedPaths.add(entry.path);
        setFolder(entry.path);
      });
      item.appendChild(children);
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
    $(".document-area").classList.add("has-document");
    try {
      const stored = JSON.parse(localStorage.getItem(recentMaterialsKey) || "[]");
      const recent = Array.isArray(stored) ? stored.filter((item) => item && item.path !== document.path) : [];
      recent.unshift({path: document.path});
      localStorage.setItem(recentMaterialsKey, JSON.stringify(recent.slice(0, 3)));
    } catch {}
    renderRecentMaterials();
    const parts = document.path.split("/");
    parts.pop();
    let parentPath = "";
    parts.forEach((part) => {
      parentPath = parentPath ? parentPath + "/" + part : part;
      state.expandedPaths.add(parentPath);
    });
    setFolder(parts.join("/"));
    $("#documentName").textContent = document.path;
    $("#markdownEditor").value = document.content;
    renderMarkdown(document.content);
    setDirty(false);
    setMode("preview");
    await loadTree();
  } catch (error) {
    window.alert(error.message);
  }
}

async function reorderFile(path, targetPath, placement) {
  try {
    await api("/api/materials/reorder", {
      method: "POST",
      body: JSON.stringify({path, target_path: targetPath, placement})
    });
    await loadTree();
  } catch (error) {
    window.alert(error.message);
  }
}

async function deleteEntry(entry) {
  const kind = entry.type === "folder" ? "文件夹" : "文件";
  const consequence = entry.type === "folder" ? "，其中包含的所有资料也会一并删除" : "";
  if (!window.confirm(`确定删除${kind}“${entry.name}”${consequence}吗？此操作无法撤销。`)) return;
  const removesSelection = state.selectedPath === entry.path || (entry.type === "folder" && state.selectedPath.startsWith(entry.path + "/"));
  if (state.dirty && removesSelection && !window.confirm("当前文档有未保存的修改，删除后这些修改也会丢失。继续删除吗？")) return;
  try {
    await api("/api/materials/entry", {
      method: "DELETE",
      body: JSON.stringify({path: entry.path})
    });
    try {
      const stored = JSON.parse(localStorage.getItem(recentMaterialsKey) || "[]");
      const recent = Array.isArray(stored) ? stored.filter((item) => {
        if (!item || typeof item.path !== "string") return false;
        return item.path !== entry.path && !(entry.type === "folder" && item.path.startsWith(entry.path + "/"));
      }) : [];
      localStorage.setItem(recentMaterialsKey, JSON.stringify(recent));
    } catch {}
    if (removesSelection) {
      state.selectedPath = "";
      $(".document-area").classList.remove("has-document");
      $("#documentName").textContent = "未选择资料";
      $("#markdownEditor").value = "";
      renderMarkdown("");
      setDirty(false);
      setMode("preview");
    }
    renderRecentMaterials();
    if (state.path === entry.path || (entry.type === "folder" && state.path.startsWith(entry.path + "/"))) {
      setFolder(entry.path.includes("/") ? entry.path.slice(0, entry.path.lastIndexOf("/")) : "");
    }
    await loadTree();
  } catch (error) {
    window.alert(error.message);
  }
}

$("#markdownEditor").addEventListener("input", (event) => {
  renderMarkdown(event.currentTarget.value);
  setDirty(true);
});

$("#editSaveButton").addEventListener("click", async () => {
  if (!state.selectedPath) return;
  if (state.mode === "preview") {
    setMode("edit");
    $("#markdownEditor").focus();
    return;
  }
  const button = $("#editSaveButton");
  button.disabled = true;
  try {
    const content = $("#markdownEditor").value;
    await api("/api/materials/document", {
      method: "PUT",
      body: JSON.stringify({path: state.selectedPath, content})
    });
    renderMarkdown(content);
    setDirty(false);
    $("#saveStatus").textContent = "已保存";
    setMode("preview");
  } catch (error) {
    $("#saveStatus").textContent = error.message;
    button.disabled = false;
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
setMode("preview");
renderRecentMaterials();
loadTree().then(() => {
  const path = new URLSearchParams(window.location.search).get("open");
  if (path) return openDocument(path);
}).catch((error) => {
  $("#materialsTree").textContent = error.message;
});
