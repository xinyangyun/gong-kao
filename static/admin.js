const $ = (selector) => document.querySelector(selector);

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "请求失败");
  return data;
}

function formatDate(value) {
  return new Date(value).toLocaleString("zh-CN", {hour12: false});
}

async function loadExams() {
  const exams = await api("/api/exams");
  $("#examCount").textContent = `${exams.length} 场考试`;
  const rows = $("#examRows");
  rows.replaceChildren();
  if (!exams.length) {
    rows.innerHTML = '<tr><td class="empty" colspan="6">暂无考试</td></tr>';
    return;
  }
  exams.forEach((exam) => {
    const row = document.createElement("tr");
    [exam.name, `${exam.question_count} 道`, `${exam.explanation_count} 道`].forEach((text) => {
      const cell = document.createElement("td");
      cell.textContent = text;
      row.appendChild(cell);
    });
    const id = document.createElement("td");
    id.className = "id-cell";
    id.textContent = exam.id;
    row.appendChild(id);
    const date = document.createElement("td");
    date.textContent = formatDate(exam.created_at);
    row.appendChild(date);
    const actions = document.createElement("td");
    actions.className = "actions-cell";
    const enter = document.createElement("a");
    enter.className = "action-link";
    enter.href = `/?exam_id=${encodeURIComponent(exam.id)}`;
    enter.textContent = "进入考试";
    actions.appendChild(enter);
    const remove = document.createElement("button");
    remove.className = "delete-button";
    remove.type = "button";
    remove.textContent = "删除";
    remove.disabled = exam.id === "default";
    remove.title = remove.disabled ? "默认考试不能删除" : "删除考试及其题目、解析和答题记录";
    remove.addEventListener("click", async () => {
      if (!window.confirm(`确定删除「${exam.name}」吗？该考试的题目、答案解析、答题记录和计时数据都会被删除，此操作无法撤销。`)) return;
      remove.disabled = true;
      try {
        await api(`/api/exams/${encodeURIComponent(exam.id)}`, {method: "DELETE"});
        await loadExams();
      } catch (error) {
        window.alert(error.message);
        remove.disabled = false;
      }
    });
    actions.appendChild(remove);
    row.appendChild(actions);
    rows.appendChild(row);
  });
}

document.querySelectorAll('input[type="file"]').forEach((input) => {
  input.addEventListener("change", () => {
    const label = input.closest(".file-field").querySelector(".file-name");
    label.textContent = input.files.length ? input.files[0].name : "选择 PDF 文件";
  });
});

$("#uploadForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = $("#uploadButton");
  const status = $("#uploadStatus");
  button.disabled = true;
  button.textContent = "正在解析…";
  status.classList.remove("error");
  status.textContent = "正在提取题目和答案解析";
  try {
    const result = await api("/api/exams", {method: "POST", body: new FormData(form)});
    status.textContent = `已保存「${result.name}」，${result.question_count} 道题，${result.explanation_count} 道解析`;
    form.reset();
    document.querySelectorAll(".file-name").forEach((node) => { node.textContent = "选择 PDF 文件"; });
    await loadExams();
  } catch (error) {
    status.classList.add("error");
    status.textContent = error.message;
  } finally {
    button.disabled = false;
    button.textContent = "解析并保存";
  }
});

loadExams().catch((error) => {
  $("#examRows").innerHTML = `<tr><td class="empty" colspan="6">${error.message}</td></tr>`;
});
