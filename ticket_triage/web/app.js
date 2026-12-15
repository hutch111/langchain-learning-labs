"use strict";
const $ = id => document.getElementById(id);
const ticket = $("ticket"), form = $("triage-form"), runButton = $("run"), exportButton = $("export");
const modelList = $("model-list"), grid = $("result-grid"), comparison = $("comparison");
const SAMPLES = {
  billing: "I was charged twice for my monthly subscription. Both charges appear on my statement, and I need help correcting the duplicate charge.",
  access: "I am locked out of my account after resetting my password. I can't sign in and need access to finish my work today.",
  technical: "The service outage is affecting all users in our team. Nobody can submit or retrieve records.",
  security: "Several employees reported a phishing email that asked them to enter their company passwords. One employee says they clicked the link."
};
const LOGOS = {baseline:"B", openai:"O", anthropic:"A"};
let models = [], selected = new Set(["baseline"]), busy = false, lastRun = null;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function logo(mid) { return el("span", "model-logo " + mid, LOGOS[mid] || "?"); }
function titleCase(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
function fmtTime(ms) { return ms === null || ms === undefined ? "—" : ms < 1000 ? ms + " ms" : (ms/1000).toFixed(2) + " s"; }
function errorMessage(message) {
  $("form-error").textContent = message || "";
  $("form-error").hidden = !message;
}
function updateControls() {
  $("char-count").textContent = ticket.value.length.toLocaleString() + " / 8,000";
  const live = models.filter(m => m.live && selected.has(m.id));
  $("call-note").classList.toggle("live", live.length > 0);
  $("call-note").textContent = live.length
    ? "Live mode sends this ticket to " + live.map(m => m.provider).join(" and ") + ". API charges may apply."
    : "Offline baseline runs locally. No API calls.";
  $("run-label").textContent = busy ? "Running…" : selected.size > 1 ? "Compare " + selected.size + " models" : "Run triage";
  runButton.disabled = busy || !ticket.value.trim() || !selected.size || !models.length;
  exportButton.disabled = busy || !lastRun;
  $("reset").disabled = busy;
  $("select-live").disabled = busy || models.filter(m => m.live && m.ready).length !== 2;
  ticket.disabled = busy;
  document.querySelectorAll("#samples button").forEach(b => b.disabled = busy);
  modelList.querySelectorAll("input").forEach(input => {
    const model = models.find(m => m.id === input.value);
    input.disabled = busy || !model.ready;
    input.checked = selected.has(model.id);
    input.closest("label").classList.toggle("selected", input.checked);
  });
}
function renderModels() {
  modelList.replaceChildren();
  for (const m of models) {
    const label = el("label", "model-option");
    if (!m.ready) label.classList.add("unavailable");
    const input = el("input");
    input.type = "checkbox"; input.value = m.id; input.checked = selected.has(m.id);
    input.addEventListener("change", () => {
      if (input.checked) selected.add(m.id); else selected.delete(m.id);
      updateControls();
    });
    const name = el("span", "option-name");
    name.append(el("strong", "", m.label), el("small", "", m.provider));
    const status = el("span", "model-state" + (m.live && m.ready ? "" : " offline"),
      m.live ? m.ready ? "Key set" : "No key" : "No API");
    label.append(input, logo(m.id), name, status);
    modelList.append(label);
  }
  updateControls();
}
function resetResults() {
  lastRun = null;
  $("empty-state").hidden = false;
  $("busy-state").hidden = true;
  comparison.hidden = true;
  comparison.replaceChildren();
  $("review-note").hidden = true;
  grid.replaceChildren();
  $("run-meta").textContent = "Model outputs appear here after a run.";
}
function metric(label, value, modifier) {
  const node = el("div", "metric");
  node.append(el("span", "", label), el("strong", modifier || "", value));
  return node;
}
function resultLabel(label, value, modifier) {
  const container = el("div");
  container.append(el("span", "result-label", label), el("span", "pill " + (modifier || ""), value));
  return container;
}
function renderResult(row) {
  const card = el("article", "result-card");
  const top = el("div","card-top");
  const title = el("div","card-title");
  title.append(el("strong","",row.label),el("small","",row.provider));
  top.append(logo(row.id), title, el("span","timing",fmtTime(row.elapsed_ms)));
  const content = el("div","card-main");
  if (row.status === "ok") {
    const data = row.result, labels = el("div","labels-row");
    labels.append(resultLabel("Category",data.category),resultLabel("Priority",data.priority,data.priority));
    const action = el("div","action");
    action.append(el("span","result-label","Suggested action"),el("p","",data.suggested_action));
    content.append(labels,el("span","result-label","Summary"),el("p","",data.summary),action);
    const foot = el("div","card-bottom");
    foot.append(el("span","valid","✓ Schema valid · Review required"));
    const details = el("details");
    details.append(el("summary","","View structured JSON"),el("pre","",JSON.stringify(data,null,2)));
    foot.append(details);
    card.append(top,content,foot);
  } else {
    content.append(el("span","result-label","Request failed"),el("p","error-text",row.error));
    card.append(top,content);
  }
  return card;
}
function renderResults(data) {
  const successful = data.results.filter(r => r.status === "ok");
  const live = successful.filter(r => r.live);
  const allOk = successful.length === data.results.length;
  const agrees = (key) => successful.length >= 2 && successful.every(r => r.result[key] === successful[0].result[key]);
  const compareLabel = successful.length < 2 ? "—" : agrees("category") && agrees("priority") ? "Match" : "Different";
  comparison.replaceChildren(
    metric("Valid outputs", successful.length + "/" + data.results.length, allOk ? "good" : "mixed"),
    metric("Category & priority",compareLabel, compareLabel === "Match" ? "good" : compareLabel === "Different" ? "mixed" : ""),
    metric("Total run time",fmtTime(data.elapsed_ms))
  );
  comparison.hidden = false;
  grid.classList.toggle("single", data.results.length === 1);
  grid.replaceChildren(...data.results.map(renderResult));
  $("review-note").hidden = !successful.length;
  $("run-meta").textContent = "Last run · " + data.results.length + (data.results.length === 1 ? " model" : " models") + " · " + (live.length ? "Live API results" : "Local baseline / no successful live results");
  $("empty-state").hidden = true;
  $("busy-state").hidden = true;
}
ticket.addEventListener("input",updateControls);
$("samples").addEventListener("click",event => {
  const choice = event.target.closest("button[data-sample]");
  if (!choice || busy) return;
  ticket.value = SAMPLES[choice.dataset.sample];
  errorMessage("");
  updateControls();
  ticket.focus();
});
$("select-live").addEventListener("click",() => {
  selected = new Set(models.filter(m => m.live && m.ready).map(m => m.id));
  updateControls();
});
$("reset").addEventListener("click",() => {
  ticket.value = "";
  selected = new Set(["baseline"]);
  errorMessage("");
  resetResults();
  updateControls();
  ticket.focus();
});
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (busy || !ticket.value.trim() || !selected.size) return;
  errorMessage("");
  busy = true;
  resetResults();
  $("empty-state").hidden = true;
  $("busy-state").hidden = false;
  $("run-meta").textContent = "Comparison in progress…";
  updateControls();
  try {
    const response = await fetch("/api/triage", {
      method:"POST",
      headers:{"Content-Type":"application/json","X-Triage-Request":"1"},
      body:JSON.stringify({ticket:ticket.value,models:models.filter(m => selected.has(m.id)).map(m => m.id)})
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Server request failed.");
    lastRun = data;
    renderResults(lastRun);
  } catch (error) {
    resetResults();
    errorMessage(error.message || "Cannot reach the local server.");
  } finally {
    busy = false;
    updateControls();
  }
});
exportButton.addEventListener("click",() => {
  if (!lastRun) return;
  const blob = new Blob([JSON.stringify(lastRun,null,2)+"\n"],{type:"application/json"});
  const url = URL.createObjectURL(blob), link = el("a");
  link.href = url;
  link.download = "triage-results-" + lastRun.timestamp.replace(/[:.]/g,"-") + ".json";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url),1000);
});
async function init() {
  updateControls();
  try {
    const response = await fetch("/api/config");
    if (!response.ok) throw new Error("Dashboard configuration request failed.");
    const data = await response.json();
    models = data.models;
    const count = models.filter(m=>m.live && m.ready).length;
    $("connection-status").textContent = count + " of 2 live API keys configured";
    renderModels();
  } catch (error) {
    $("connection-status").textContent = "Configuration unavailable";
    modelList.textContent = "Unable to load models. Refresh after restarting the server.";
    errorMessage(error.message);
  }
}
init();
