const examId = new URLSearchParams(window.location.search).get("exam_id") || "default";
const currentQuestionKey = "currentQuestion:" + examId;
const recentMaterialsKey = "recentMaterials";
const state = {
  examId, questions: [], current: Number(localStorage.getItem(currentQuestionKey) || 1), examName: "",
  answers: {}, flags: new Set(), remaining: 7200, grading: null, timerId: null,
  explanations: {}, explanationVisible: false,
  navigatorCollapsed: localStorage.getItem("navigatorCollapsed") === "true"
};
const $ = (selector) => document.querySelector(selector);
const desktopNavigator = window.matchMedia("(min-width: 761px)");

function renderRecentMaterials() {
  const section = $("#recentMaterialsSection");
  const list = $("#recentMaterialsList");
  let items = [];
  try {
    const stored = JSON.parse(localStorage.getItem(recentMaterialsKey) || "[]");
    if (Array.isArray(stored)) items = stored.filter((item) => item && typeof item.path === "string" && item.path);
  } catch {}
  list.replaceChildren();
  items.slice(0, 3).forEach((item) => {
    const link = document.createElement("a");
    link.className = "recent-material-link";
    link.href = "/materials?open=" + encodeURIComponent(item.path);
    link.textContent = item.path;
    link.title = item.path;
    list.appendChild(link);
  });
  section.hidden = items.length === 0;
}

async function api(path, options = {}) {
  const url = new URL(path, window.location.origin);
  url.searchParams.set("exam_id", state.examId);
  const response = await fetch(url, {headers: {"Content-Type": "application/json"}, ...options});
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || "请求失败");
  }
  return response.json();
}

function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.add("show");
  clearTimeout(toast.hideTimer);
  toast.hideTimer = setTimeout(() => element.classList.remove("show"), 1800);
}

function formatTime(seconds) {
  const h = String(Math.floor(seconds / 3600)).padStart(2, "0");
  const m = String(Math.floor((seconds % 3600) / 60)).padStart(2, "0");
  const s = String(seconds % 60).padStart(2, "0");
  return `${h}:${m}:${s}`;
}

function startTimer() {
  clearInterval(state.timerId);
  state.timerId = setInterval(async () => {
    if (state.remaining > 0) state.remaining -= 1;
    renderTimer();
    if (state.remaining % 10 === 0) {
      await api("/api/timer", {method: "PUT", body: JSON.stringify({remaining_seconds: state.remaining})}).catch(() => {});
    }
  }, 1000);
}

function renderTimer() {
  const timer = $("#timer");
  timer.textContent = formatTime(state.remaining);
  timer.classList.toggle("urgent", state.remaining <= 600);
}

function renderNavigatorVisibility() {
  const navigator = $("#navigator");
  const collapsed = desktopNavigator.matches && state.navigatorCollapsed;
  const expanded = desktopNavigator.matches ? !collapsed : navigator.classList.contains("open");
  $("#workspace").classList.toggle("navigator-collapsed", collapsed);
  navigator.setAttribute("aria-hidden", String(!expanded));
  $("#menuButton").setAttribute("aria-expanded", String(expanded));
  $("#menuButton").setAttribute("aria-label", expanded ? "收起答题卡" : "展开答题卡");
  if (desktopNavigator.matches) navigator.classList.remove("open");
}

function toggleNavigator() {
  if (desktopNavigator.matches) {
    state.navigatorCollapsed = !state.navigatorCollapsed;
    localStorage.setItem("navigatorCollapsed", String(state.navigatorCollapsed));
  } else {
    $("#navigator").classList.add("open");
  }
  renderNavigatorVisibility();
}

function closeMobileNavigator() {
  $("#navigator").classList.remove("open");
  renderNavigatorVisibility();
}

function buildNavigator() {
  const sections = new Map();
  state.questions.forEach((question) => {
    if (!sections.has(question.section)) sections.set(question.section, []);
    sections.get(question.section).push(question);
  });
  const root = $("#questionGrid");
  root.innerHTML = "";
  sections.forEach((questions, section) => {
    const block = document.createElement("section");
    block.className = "section-block";
    block.innerHTML = `<div class="section-title">${section}</div><div class="number-grid"></div>`;
    const grid = block.querySelector(".number-grid");
    questions.forEach((question) => {
      const button = document.createElement("button");
      button.className = "number-button";
      button.textContent = question.number;
      button.dataset.number = question.number;
      button.addEventListener("click", () => showQuestion(question.number));
      grid.appendChild(button);
    });
    root.appendChild(block);
  });
  renderNavigatorState();
}

function renderNavigatorState() {
  document.querySelectorAll(".number-button").forEach((button) => {
    const number = Number(button.dataset.number);
    button.classList.toggle("current", number === state.current);
    button.classList.toggle("answered", Boolean(state.answers[number]));
    button.classList.toggle("flagged", state.flags.has(number));
    button.classList.remove("correct", "wrong");
    if (state.grading && state.grading[number]) button.classList.add(state.grading[number].is_correct ? "correct" : "wrong");
  });
  $("#answeredCount").textContent = Object.values(state.answers).filter(Boolean).length;
}

function showQuestion(number) {
  state.current = Math.max(1, Math.min(state.questions.length, number));
  localStorage.setItem(currentQuestionKey, state.current);
  const question = state.questions[state.current - 1];
  $("#sectionName").textContent = question.section;
  $("#questionNumber").textContent = `第 ${question.number} 题`;
  $("#questionStem").textContent = question.stem || "请选择你认为正确的答案。";
  hideExplanation();
  $("#previousButton").disabled = state.current === 1;
  $("#nextButton").textContent = state.current === state.questions.length ? "交卷" : "下一题";
  renderOptions(question);
  const flagged = state.flags.has(state.current);
  $("#flagButton").classList.toggle("active", flagged);
  $("#flagButton").setAttribute("aria-pressed", String(flagged));
  renderNavigatorState();
  closeMobileNavigator();
  $(".question-panel").scrollTop = 0;
}

function renderOptions(question) {
  const root = $("#options");
  root.innerHTML = "";
  const options = question.options.length === 4 ? question.options : "ABCD".split("").map((key) => ({key, text: `选项 ${key}（图形题暂不支持）`}));
  options.forEach((option) => {
    const button = document.createElement("button");
    button.className = "option-button";
    button.classList.toggle("selected", state.answers[question.number] === option.key);
    button.innerHTML = `<span class="option-key">${option.key}</span><span>${escapeHtml(option.text)}</span>`;
    button.addEventListener("click", () => choose(option.key));
    root.appendChild(button);
  });
}

async function choose(choice) {
  state.answers[state.current] = choice;
  state.grading = null;
  renderOptions(state.questions[state.current - 1]);
  renderNavigatorState();
  $("#saveState").textContent = "正在保存…";
  try {
    await api(`/api/answers/${state.current}`, {method: "PUT", body: JSON.stringify({choice})});
    $("#saveState").textContent = "进度已保存";
    if (state.explanationVisible) renderExplanation(state.explanations[state.current]);
  } catch (error) {
    $("#saveState").textContent = "保存失败";
    toast(error.message);
  }
}

async function toggleFlag() {
  const flagged = !state.flags.has(state.current);
  if (flagged) state.flags.add(state.current); else state.flags.delete(state.current);
  await api(`/api/flags/${state.current}`, {method: "PUT", body: JSON.stringify({flagged})});
  showQuestion(state.current);
}

function hideExplanation() {
  state.explanationVisible = false;
  $("#explanationButton").textContent = "查看答案解析";
  $("#explanationButton").setAttribute("aria-expanded", "false");
  $("#explanationPanel").setAttribute("aria-hidden", "true");
  $("#workspace").classList.remove("explanation-open");
  $("#explanationPanel").classList.remove("open");
  $("#explanationQuestion").textContent = `第 ${state.current} 题`;
  $("#explanationBody").innerHTML = `
    <div class="explanation-empty">
      <strong>作答后再核对</strong>
      <p>点击“查看答案解析”，显示当前题的正确答案和详细说明。</p>
    </div>`;
}

function renderExplanation(item) {
  const body = $("#explanationBody");
  body.innerHTML = "";
  const summary = document.createElement("div");
  summary.className = "answer-summary";
  const answer = document.createElement("strong");
  answer.textContent = `正确答案：${item.answer}`;
  const given = document.createElement("span");
  given.textContent = state.answers[state.current] ? `你的答案：${state.answers[state.current]}` : "你还没有作答";
  summary.append(answer, given);
  const copy = document.createElement("p");
  copy.className = "explanation-copy";
  copy.textContent = item.explanation;
  body.append(summary, copy);
}

async function toggleExplanation() {
  if (state.explanationVisible) return hideExplanation();
  try {
    $("#explanationButton").textContent = "正在加载…";
    if (!state.explanations[state.current]) {
      state.explanations[state.current] = await api(`/api/explanations/${state.current}`);
    }
    state.explanationVisible = true;
    $("#explanationButton").textContent = "收起答案解析";
    $("#explanationButton").setAttribute("aria-expanded", "true");
    $("#explanationPanel").setAttribute("aria-hidden", "false");
    $("#workspace").classList.add("explanation-open");
    $("#explanationPanel").classList.add("open");
    renderExplanation(state.explanations[state.current]);
  } catch (error) {
    $("#explanationButton").textContent = "查看答案解析";
    toast(error.message);
  }
}

async function grade() {
  try {
    const result = await api("/api/grade");
    state.grading = result.details;
    renderNavigatorState();
    $("#scoreValue").textContent = `${result.correct}/${result.total}`;
    $("#scoreSummary").textContent = `已作答 ${result.answered} 道，绿色为正确，红色为错误或未答。`;
    $("#resultDialog").showModal();
  } catch (error) {
    toast(error.message);
  }
}

async function resetExam() {
  if (!window.confirm("确定清空全部作答记录并重新计时吗？")) return;
  await api("/api/reset", {method: "POST"});
  state.answers = {};
  state.flags = new Set();
  state.remaining = 7200;
  state.grading = null;
  showQuestion(1);
  renderTimer();
  toast("已重新开始");
}

function escapeHtml(value) {
  const node = document.createElement("div");
  node.textContent = value;
  return node.innerHTML;
}

async function init() {
  try {
    const [questions, progress, exams] = await Promise.all([api("/api/questions"), api("/api/progress"), api("/api/exams")]);
    const exam = exams.find((item) => item.id === state.examId);
    if (!exam) throw new Error("考试不存在或已删除");
    state.questions = questions;
    state.examName = exam.name;
    $("#examSubtitle").textContent = exam.name + " · " + questions.length + " 题";
    $("#totalQuestions").textContent = questions.length;
    document.title = exam.name + " - 行测练习";
    state.answers = progress.answers || {};
    state.flags = new Set(progress.flags || []);
    state.remaining = progress.session && progress.session.remaining_seconds != null ? progress.session.remaining_seconds : 7200;
    renderRecentMaterials();
    buildNavigator();
    showQuestion(state.current);
    renderTimer();
    startTimer();
  } catch (error) {
    toast(error.message);
  }
}

$("#previousButton").addEventListener("click", () => showQuestion(state.current - 1));
$("#nextButton").addEventListener("click", () => state.current === state.questions.length ? grade() : showQuestion(state.current + 1));
$("#flagButton").addEventListener("click", toggleFlag);
$("#explanationButton").addEventListener("click", toggleExplanation);
$("#closeExplanationButton").addEventListener("click", hideExplanation);
$("#gradeButton").addEventListener("click", grade);
$("#resetButton").addEventListener("click", resetExam);
$("#menuButton").addEventListener("click", toggleNavigator);
$("#closeMenuButton").addEventListener("click", closeMobileNavigator);
desktopNavigator.addEventListener("change", renderNavigatorVisibility);
document.addEventListener("keydown", (event) => {
  if (["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  if ("abcdABCD".includes(event.key)) choose(event.key.toUpperCase());
  if (event.key === "ArrowLeft") showQuestion(state.current - 1);
  if (event.key === "ArrowRight") showQuestion(state.current + 1);
});
window.addEventListener("beforeunload", () => navigator.sendBeacon("/api/timer", new Blob([JSON.stringify({remaining_seconds: state.remaining})], {type: "application/json"})));
renderNavigatorVisibility();
init();
