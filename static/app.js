const state = {
  questions: [], current: Number(localStorage.getItem("currentQuestion") || 1),
  answers: {}, flags: new Set(), remaining: 7200, grading: null, timerId: null,
  sourcePage: null
};
const $ = (selector) => document.querySelector(selector);

async function api(path, options = {}) {
  const response = await fetch(path, {headers: {"Content-Type": "application/json"}, ...options});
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
    if (state.grading?.[number]) button.classList.add(state.grading[number].is_correct ? "correct" : "wrong");
  });
  $("#answeredCount").textContent = Object.values(state.answers).filter(Boolean).length;
}

function showQuestion(number) {
  state.current = Math.max(1, Math.min(120, number));
  localStorage.setItem("currentQuestion", state.current);
  const question = state.questions[state.current - 1];
  $("#sectionName").textContent = question.section;
  $("#questionNumber").textContent = `第 ${question.number} 题`;
  $("#questionStem").textContent = question.stem || "请结合右侧原卷页面作答。";
  $("#pageLabel").textContent = `第 ${question.page} 页`;
  if (state.sourcePage !== question.page) {
    $("#sourceFrame").src = `/paper.pdf#page=${question.page}&view=FitH`;
    state.sourcePage = question.page;
  }
  $("#previousButton").disabled = state.current === 1;
  $("#nextButton").textContent = state.current === 120 ? "交卷" : "下一题";
  renderOptions(question);
  const flagged = state.flags.has(state.current);
  $("#flagButton").classList.toggle("active", flagged);
  $("#flagButton").setAttribute("aria-pressed", String(flagged));
  renderNavigatorState();
  $("#navigator").classList.remove("open");
  $(".question-panel").scrollTop = 0;
}

function renderOptions(question) {
  const root = $("#options");
  root.innerHTML = "";
  const options = question.options.length === 4 ? question.options : "ABCD".split("").map((key) => ({key, text: `选项 ${key}（请查看原卷）`}));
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

function parseAnswerKey(value) {
  const numbered = [...value.toUpperCase().matchAll(/(\d{1,3})\s*[:：.、-]?\s*([A-D])/g)];
  if (numbered.length) return Object.fromEntries(numbered.map((match) => [Number(match[1]), match[2]]));
  const letters = value.toUpperCase().replace(/[^A-D]/g, "");
  return Object.fromEntries([...letters].map((letter, index) => [index + 1, letter]));
}

async function importKey(event) {
  event.preventDefault();
  const answers = parseAnswerKey($("#keyInput").value);
  const count = Object.keys(answers).length;
  if (!count) return toast("没有识别到答案");
  await api("/api/answer-key", {method: "POST", body: JSON.stringify({answers})});
  $("#keyDialog").close();
  toast(`已导入 ${count} 道标准答案`);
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
    if (error.message.includes("标准答案")) $("#keyDialog").showModal();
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
    const [questions, progress] = await Promise.all([api("/api/questions"), api("/api/progress")]);
    state.questions = questions;
    state.answers = progress.answers || {};
    state.flags = new Set(progress.flags || []);
    state.remaining = progress.session?.remaining_seconds ?? 7200;
    buildNavigator();
    showQuestion(state.current);
    renderTimer();
    startTimer();
  } catch (error) {
    toast(error.message);
  }
}

$("#previousButton").addEventListener("click", () => showQuestion(state.current - 1));
$("#nextButton").addEventListener("click", () => state.current === 120 ? grade() : showQuestion(state.current + 1));
$("#flagButton").addEventListener("click", toggleFlag);
$("#keyButton").addEventListener("click", () => $("#keyDialog").showModal());
$("#gradeButton").addEventListener("click", grade);
$("#importKeyButton").addEventListener("click", importKey);
$("#resetButton").addEventListener("click", resetExam);
$("#menuButton").addEventListener("click", () => $("#navigator").classList.add("open"));
$("#closeMenuButton").addEventListener("click", () => $("#navigator").classList.remove("open"));
document.addEventListener("keydown", (event) => {
  if (["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  if ("abcdABCD".includes(event.key)) choose(event.key.toUpperCase());
  if (event.key === "ArrowLeft") showQuestion(state.current - 1);
  if (event.key === "ArrowRight") showQuestion(state.current + 1);
});
window.addEventListener("beforeunload", () => navigator.sendBeacon("/api/timer", new Blob([JSON.stringify({remaining_seconds: state.remaining})], {type: "application/json"})));
init();
