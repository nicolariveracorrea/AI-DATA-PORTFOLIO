"use strict";

const KEY_STORAGE = "vector_api_key";
const healthEl = document.getElementById("health");
const healthText = document.getElementById("health-text");
const form = document.getElementById("query-form");
const questionEl = document.getElementById("question");
const topKEl = document.getElementById("top-k");
const apiKeyEl = document.getElementById("api-key");
const submitEl = document.getElementById("submit");
const resultEl = document.getElementById("result");
const answerEl = document.getElementById("answer");
const citationsEl = document.getElementById("citations");
const errorEl = document.getElementById("error");
const emptyEl = document.getElementById("empty");
const modeEl = document.getElementById("result-mode");
const latencyEl = document.getElementById("latency");
const documentsEl = document.getElementById("documents");

const savedKey = sessionStorage.getItem(KEY_STORAGE);
if (savedKey) {
  apiKeyEl.value = savedKey;
}

apiKeyEl.addEventListener("change", () => {
  const value = apiKeyEl.value.trim();
  if (value) {
    sessionStorage.setItem(KEY_STORAGE, value);
  } else {
    sessionStorage.removeItem(KEY_STORAGE);
  }
  loadDocuments();
});

function headers(extra = {}) {
  const result = { ...extra };
  const key = apiKeyEl.value.trim();
  if (key) {
    result["X-API-Key"] = key;
  }
  return result;
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: headers(options.headers || {}),
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const detail = payload && payload.detail ? String(payload.detail) : `Error HTTP ${response.status}`;
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function showError(message) {
  errorEl.textContent = message;
  errorEl.classList.remove("hidden");
}

function clearError() {
  errorEl.textContent = "";
  errorEl.classList.add("hidden");
}

function addTextElement(parent, tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  parent.appendChild(element);
  return element;
}

function renderCitations(citations) {
  citationsEl.replaceChildren();
  citations.forEach((citation, index) => {
    const card = document.createElement("div");
    card.className = "citation";
    const head = document.createElement("div");
    head.className = "citation-head";
    addTextElement(head, "span", "", `[${index + 1}] ${citation.document}`);
    addTextElement(head, "span", "score", `${Math.round(citation.score * 100)}% sim.`);
    card.appendChild(head);
    addTextElement(
      card,
      "div",
      "citation-meta",
      `${citation.section || "General"} · chunk ${citation.chunk_index} · ${citation.source_path}`
    );
    addTextElement(card, "p", "", citation.excerpt);
    citationsEl.appendChild(card);
  });
}

function renderResult(payload) {
  const grounded = Boolean(payload.grounded);
  modeEl.textContent = grounded ? "respuesta con fuentes" : "sin evidencia suficiente";
  modeEl.classList.toggle("refusal", !grounded);
  latencyEl.textContent = `${Math.round(payload.latency_ms)} ms · ${payload.top_k} fragmentos · ${payload.answer_backend}`;
  answerEl.textContent = payload.answer;
  renderCitations(Array.isArray(payload.citations) ? payload.citations : []);
  resultEl.classList.remove("hidden");
  emptyEl.classList.add("hidden");
}

async function submitQuery(event) {
  event.preventDefault();
  clearError();
  const question = questionEl.value.trim();
  if (question.length < 3) {
    showError("Escribe una pregunta de al menos 3 caracteres.");
    return;
  }
  submitEl.disabled = true;
  submitEl.textContent = "Consultando…";
  try {
    const payload = await request("/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, top_k: Number(topKEl.value) }),
    });
    renderResult(payload);
  } catch (error) {
    if (error.status === 401) {
      showError("La API requiere una clave. Configura X-API-Key para consultar.");
    } else if (error.status === 429) {
      showError("Has superado el límite de consultas. Espera un minuto.");
    } else {
      showError(error.message || "No se pudo completar la consulta.");
    }
  } finally {
    submitEl.disabled = false;
    submitEl.textContent = "Consultar";
  }
}

function renderDocuments(payload) {
  documentsEl.replaceChildren();
  if (!payload || !payload.documents || payload.documents.length === 0) {
    addTextElement(documentsEl, "li", "muted", "No hay documentos indexados.");
    return;
  }
  payload.documents.forEach((document) => {
    const item = document.createElement("li");
    addTextElement(item, "div", "doc-title", document.title);
    addTextElement(
      item,
      "div",
      "doc-meta",
      `${document.chunk_count} chunks · ${document.source_path}`
    );
    documentsEl.appendChild(item);
  });
}

async function loadDocuments() {
  try {
    const payload = await request("/documents");
    renderDocuments(payload);
  } catch (error) {
    documentsEl.replaceChildren();
    if (error.status === 401) {
      addTextElement(documentsEl, "li", "muted", "Introduce la API key para ver documentos.");
    } else {
      addTextElement(documentsEl, "li", "muted", "No se pudieron cargar los documentos.");
    }
  }
}

async function checkHealth() {
  try {
    const payload = await request("/health");
    healthEl.classList.remove("ok", "degraded");
    healthEl.classList.add(payload.status === "ok" ? "ok" : "degraded");
    healthText.textContent =
      payload.status === "ok"
        ? `Operativo · ${payload.documents} docs · ${payload.chunks} chunks`
        : "Servicio degradado · base de datos no disponible";
  } catch {
    healthEl.classList.remove("ok");
    healthEl.classList.add("degraded");
    healthText.textContent = "Servicio no disponible";
  }
}

form.addEventListener("submit", submitQuery);
document.querySelectorAll("[data-question]").forEach((button) => {
  button.addEventListener("click", () => {
    questionEl.value = button.dataset.question || "";
    questionEl.focus();
  });
});

checkHealth();
loadDocuments();
setInterval(checkHealth, 30000);
