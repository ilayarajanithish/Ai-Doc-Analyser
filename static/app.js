const state = {
  selectedDocId: null,
  currentDoc: null,
  documents: [],
  health: null,
  providerSynced: false,
};

const VALID_SENTIMENTS = new Set(["positive", "negative", "neutral", "mixed"]);

const el = (id) => document.getElementById(id);

function normalizeSentiment(value) {
  const s = String(value || "neutral").trim().toLowerCase();
  return VALID_SENTIMENTS.has(s) ? s : "neutral";
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let idx = 0;
  let val = Number(bytes);
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

function formatDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

function showFeedback(message, isError = false, targetId = "uploadFeedback") {
  const box = el(targetId);
  if (!box) return;
  box.textContent = message;
  box.classList.remove("hidden", "error", "success");
  box.classList.add(isError ? "error" : "success");
}

function clearFeedback(targetId = "uploadFeedback") {
  const box = el(targetId);
  if (box) box.classList.add("hidden");
}

function showDetailFeedback(message, isError = false) {
  showFeedback(message, isError, "detailFeedback");
}

function clearDetailFeedback() {
  clearFeedback("detailFeedback");
}

async function apiRequest(url, options = {}) {
  const response = await fetch(url, options);
  const contentType = response.headers.get("content-type") || "";
  const body = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = typeof body === "object" && body?.detail ? body.detail : String(body || response.statusText);
    throw new Error(detail);
  }
  return body;
}

async function loadHealth() {
  try {
    const health = await apiRequest("/api/health");
    state.health = health;
    const badge = el("mysqlStatusBadge");
    const statusText = el("mysqlStatusText");
    const alertBanner = el("dbAlert");

    badge.classList.remove("connected", "disconnected", "status-checking");
    if (health.mysql?.connected && health.mysql?.schema_ready !== false) {
      badge.classList.add("connected");
      statusText.textContent = `MySQL Connected (${health.mysql.database})`;
      alertBanner.classList.add("hidden");
    } else if (health.mysql?.connected) {
      badge.classList.add("disconnected");
      statusText.textContent = "MySQL Schema Missing";
      el("dbAlertMessage").textContent =
        health.mysql?.error || "MySQL connected, but schema tables are missing. Click Retry Init.";
      alertBanner.classList.remove("hidden");
    } else {
      badge.classList.add("disconnected");
      statusText.textContent = "MySQL Disconnected";
      el("dbAlertMessage").textContent =
        health.mysql?.error || health.db_init_error || "Check MySQL Server and .env credentials.";
      alertBanner.classList.remove("hidden");
    }

    if (!state.providerSynced && health.ai?.configured_mode) {
      const select = el("providerSelect");
      if ([...select.options].some((opt) => opt.value === health.ai.configured_mode)) {
        select.value = health.ai.configured_mode;
      }
      state.providerSynced = true;
    }

    el("modalDbName").textContent = health.mysql?.database || "ai_doc_analyser";
  } catch (err) {
    el("mysqlStatusBadge").classList.add("disconnected");
    el("mysqlStatusText").textContent = "Server Unavailable";
  }
}

async function loadStats() {
  try {
    const stats = await apiRequest("/api/stats");
    el("statDocs").textContent = Number(stats.total_documents || 0).toLocaleString();
    el("statWords").textContent = Number(stats.total_words || 0).toLocaleString();
    el("statAnalyses").textContent = Number(stats.total_analyses || 0).toLocaleString();
    el("statQa").textContent = Number(stats.total_qa || 0).toLocaleString();
  } catch {
    // Keep zeros when MySQL is disconnected
  }
}

async function loadDocuments() {
  const q = el("searchInput").value.trim();
  const fileType = el("typeFilterSelect").value;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (fileType && fileType !== "all") params.set("file_type", fileType);

  const listEl = el("documentList");
  try {
    const data = await apiRequest(`/api/documents?${params.toString()}`);
    state.documents = data.items || [];
    renderDocumentList();
  } catch (err) {
    listEl.innerHTML = `<div class="empty-state">${escapeHtml(err.message)}</div>`;
  }
}

function renderDocumentList() {
  const listEl = el("documentList");
  if (!state.documents.length) {
    listEl.innerHTML = `<div class="empty-state">No matching documents found in MySQL.</div>`;
    return;
  }

  listEl.innerHTML = state.documents
    .map((doc) => {
      const activeClass = doc.id === state.selectedDocId ? "active" : "";
      const sentiment = normalizeSentiment(doc.latest_sentiment);
      return `
        <button class="doc-item ${activeClass}" data-doc-id="${doc.id}" type="button">
          <div class="doc-item-top">
            <span class="doc-item-title">${escapeHtml(doc.title)}</span>
            <span class="badge badge-${escapeHtml(sentiment)}">${escapeHtml(doc.file_type)}</span>
          </div>
          <div class="doc-item-meta">
            <span>${Number(doc.word_count || 0).toLocaleString()} words</span>
            <span>${escapeHtml(doc.latest_provider || "offline")}</span>
            <span>${Number(doc.qa_count || 0)} Q&amp;A</span>
          </div>
        </button>
      `;
    })
    .join("");

  listEl.querySelectorAll(".doc-item").forEach((btn) => {
    btn.addEventListener("click", () => selectDocument(Number(btn.dataset.docId)));
  });
}

async function selectDocument(docId) {
  state.selectedDocId = docId;
  clearDetailFeedback();
  renderDocumentList();
  try {
    const detail = await apiRequest(`/api/documents/${docId}`);
    if (state.selectedDocId !== docId) return;
    state.currentDoc = detail;
    renderDocumentDetail(detail);
  } catch (err) {
    if (state.selectedDocId === docId) {
      showDetailFeedback(err.message, true);
    }
  }
}

function renderDocumentDetail(doc) {
  el("emptyDetailState").classList.add("hidden");
  el("documentDetailView").classList.remove("hidden");

  const analysis = doc.latest_analysis || {};
  const sentiment = normalizeSentiment(analysis.sentiment);

  el("detailTitle").textContent = doc.title;
  const sentBadge = el("detailSentiment");
  sentBadge.textContent = sentiment;
  sentBadge.className = `badge badge-${sentiment}`;

  el("detailMeta").innerHTML = [
    `${doc.filename}`,
    `${doc.file_type.toUpperCase()} • ${formatBytes(doc.file_size_bytes)}`,
    `${doc.page_count} page(s) • ${Number(doc.word_count).toLocaleString()} words`,
    `~${analysis.reading_time_minutes || 0} min read`,
    `SHA-256: ${doc.content_hash.slice(0, 10)}…`,
    `Saved: ${formatDate(doc.created_at)}`,
  ]
    .map((label) => `<span class="meta-chip">${escapeHtml(label)}</span>`)
    .join("");

  el("analysisModelBadge").textContent = `${analysis.provider || "offline"} • ${analysis.model_name || "extractive"}`;
  el("analysisTimestamp").textContent = analysis.created_at ? `Analyzed ${formatDate(analysis.created_at)}` : "";
  el("summaryText").textContent = analysis.summary || "No summary available.";

  const insights = analysis.key_insights || [];
  el("insightsList").innerHTML = insights.length
    ? insights.map((item) => `<li>${escapeHtml(item)}</li>`).join("")
    : `<li>No key insights extracted.</li>`;

  const topics = analysis.topics || [];
  el("topicsContainer").innerHTML = topics.length
    ? topics.map((t) => `<span class="topic-tag">#${escapeHtml(t)}</span>`).join("")
    : `<span class="muted-text">No topics detected.</span>`;

  const entities = analysis.entities || {};
  const entityEntries = Object.entries(entities).filter(([, vals]) => Array.isArray(vals) && vals.length > 0);
  el("entitiesContainer").innerHTML = entityEntries.length
    ? entityEntries
        .map(
          ([group, vals]) => `
            <div class="entity-group">
              <strong>${escapeHtml(group.replaceAll("_", " "))}:</strong>
              <span>${vals.map((v) => escapeHtml(v)).join(", ")}</span>
            </div>
          `
        )
        .join("")
    : `<span class="muted-text">No named entities, dates, or links detected.</span>`;

  renderQaThread(doc.qa_history || []);

  el("textStatsLabel").textContent = `${Number(doc.word_count).toLocaleString()} words • ${doc.extracted_text.length.toLocaleString()} characters`;
  el("extractedTextPreview").textContent = doc.extracted_text || "";
}

function renderQaThread(items) {
  const container = el("qaHistoryList");
  if (!items.length) {
    container.innerHTML = `<div class="empty-state">Ask any question about this document. Questions and answers are saved to MySQL.</div>`;
    return;
  }

  container.innerHTML = items
    .map((item) => {
      const citationsHtml =
        item.citations && item.citations.length
          ? `<div class="qa-citations"><strong>Cited Excerpts:</strong>${item.citations
              .map((c) => `<blockquote>${escapeHtml(c)}</blockquote>`)
              .join("")}</div>`
          : "";
      return `
        <div class="qa-card">
          <div class="qa-question">Q: ${escapeHtml(item.question)}</div>
          <div class="qa-answer">${escapeHtml(item.answer)}</div>
          <div class="muted-text">
            ${escapeHtml(item.provider)} (${escapeHtml(item.model_name)}) • Confidence: ${Math.round(
        Number(item.confidence || 0) * 100
      )}%
          </div>
          ${citationsHtml}
        </div>
      `;
    })
    .join("");

  container.scrollTop = container.scrollHeight;
}

async function handleFileUpload(event) {
  event.preventDefault();
  clearFeedback();
  const file = el("fileInput").files[0];
  if (!file) {
    showFeedback("Please choose a file first.", true);
    return;
  }

  const btn = el("analyzeFileBtn");
  btn.disabled = true;
  btn.textContent = "Analyzing...";

  try {
    const formData = new FormData();
    formData.append("file", file);
    const customTitle = el("customTitleInput").value.trim();
    if (customTitle) formData.append("title", customTitle);
    formData.append("provider", el("providerSelect").value);

    const detail = await apiRequest("/api/documents/upload", {
      method: "POST",
      body: formData,
    });
    el("fileUploadForm").reset();
    el("selectedFileName").textContent = "Drop a document here or click to browse";
    clearDetailFeedback();
    state.selectedDocId = detail.id;
    state.currentDoc = detail;
    showFeedback(`Saved "${detail.title}" to MySQL!`);
    await Promise.all([loadStats(), loadDocuments()]);
    renderDocumentDetail(detail);
  } catch (err) {
    showFeedback(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Upload & Analyze";
  }
}

async function handleTextUpload(event) {
  event.preventDefault();
  clearFeedback();
  const title = el("pasteTitleInput").value.trim();
  const text = el("pasteTextInput").value.trim();
  if (!title || !text) {
    showFeedback("Please provide both a title and text content.", true);
    return;
  }

  const btn = el("analyzeTextBtn");
  btn.disabled = true;
  btn.textContent = "Analyzing...";

  try {
    const detail = await apiRequest("/api/documents/text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title,
        text,
        provider: el("providerSelect").value,
      }),
    });
    el("textUploadForm").reset();
    clearDetailFeedback();
    state.selectedDocId = detail.id;
    state.currentDoc = detail;
    showFeedback(`Saved "${detail.title}" to MySQL!`);
    await Promise.all([loadStats(), loadDocuments()]);
    renderDocumentDetail(detail);
  } catch (err) {
    showFeedback(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Analyze Text & Save to MySQL";
  }
}

async function handleAskQuestion(event) {
  event.preventDefault();
  if (!state.selectedDocId) return;
  clearDetailFeedback();
  const question = el("qaInput").value.trim();
  if (!question) return;

  const btn = el("askQaBtn");
  btn.disabled = true;
  btn.textContent = "Thinking...";

  try {
    await apiRequest(`/api/documents/${state.selectedDocId}/qa`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question,
        provider: el("providerSelect").value,
      }),
    });
    el("qaInput").value = "";
    await Promise.all([selectDocument(state.selectedDocId), loadStats(), loadDocuments()]);
  } catch (err) {
    showDetailFeedback(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Ask AI";
  }
}

async function handleReanalyze() {
  if (!state.selectedDocId) return;
  clearDetailFeedback();
  const btn = el("reanalyzeBtn");
  btn.disabled = true;
  btn.textContent = "Re-analyzing...";

  try {
    const detail = await apiRequest(`/api/documents/${state.selectedDocId}/reanalyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: el("providerSelect").value }),
    });
    state.currentDoc = detail;
    renderDocumentDetail(detail);
    showDetailFeedback("Document re-analyzed and saved.");
    await Promise.all([loadStats(), loadDocuments()]);
  } catch (err) {
    showDetailFeedback(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Re-analyze";
  }
}

async function handleDeleteDocument() {
  if (!state.selectedDocId || !state.currentDoc) return;
  const deletedTitle = state.currentDoc.title;
  if (!window.confirm(`Delete "${deletedTitle}" from MySQL?`)) return;

  clearDetailFeedback();
  try {
    await apiRequest(`/api/documents/${state.selectedDocId}`, { method: "DELETE" });
    state.selectedDocId = null;
    state.currentDoc = null;
    el("documentDetailView").classList.add("hidden");
    el("emptyDetailState").classList.remove("hidden");
    showFeedback(`Deleted "${deletedTitle}" from MySQL.`);
    await Promise.all([loadStats(), loadDocuments()]);
  } catch (err) {
    showDetailFeedback(err.message, true);
  }
}

function wireEvents() {
  document.querySelectorAll("[data-upload-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-upload-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const mode = btn.dataset.uploadTab;
      el("fileUploadForm").classList.toggle("hidden", mode !== "file");
      el("textUploadForm").classList.toggle("hidden", mode !== "text");
    });
  });

  document.querySelectorAll("[data-detail-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-detail-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const tab = btn.dataset.detailTab;
      el("tabSummary").classList.toggle("hidden", tab !== "summary");
      el("tabQa").classList.toggle("hidden", tab !== "qa");
      el("tabText").classList.toggle("hidden", tab !== "text");
    });
  });

  const fileInput = el("fileInput");
  const dropZone = el("dropZone");
  fileInput.addEventListener("change", () => {
    const file = fileInput.files[0];
    el("selectedFileName").textContent = file
      ? `${file.name} (${formatBytes(file.size)})`
      : "Drop a document here or click to browse";
  });

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files?.length) {
      fileInput.files = e.dataTransfer.files;
      const file = fileInput.files[0];
      el("selectedFileName").textContent = `${file.name} (${formatBytes(file.size)})`;
    }
  });

  el("fileUploadForm").addEventListener("submit", handleFileUpload);
  el("textUploadForm").addEventListener("submit", handleTextUpload);
  el("qaForm").addEventListener("submit", handleAskQuestion);
  el("reanalyzeBtn").addEventListener("click", handleReanalyze);
  el("deleteDocBtn").addEventListener("click", handleDeleteDocument);
  el("refreshListBtn").addEventListener("click", () => {
    loadStats();
    loadDocuments();
  });

  let searchTimer = null;
  el("searchInput").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadDocuments, 220);
  });
  el("typeFilterSelect").addEventListener("change", loadDocuments);

  el("copyTextBtn").addEventListener("click", async () => {
    if (!state.currentDoc) return;
    try {
      await navigator.clipboard.writeText(state.currentDoc.extracted_text);
      el("copyTextBtn").textContent = "Copied!";
      setTimeout(() => {
        el("copyTextBtn").textContent = "Copy Text";
      }, 1400);
    } catch {
      showDetailFeedback("Clipboard access denied by browser.", true);
    }
  });

  const openModal = () => el("workbenchModal").classList.remove("hidden");
  const closeModal = () => el("workbenchModal").classList.add("hidden");
  el("openWorkbenchBtn").addEventListener("click", openModal);
  el("mysqlStatusBadge").addEventListener("click", openModal);
  el("alertWorkbenchBtn").addEventListener("click", openModal);
  el("closeWorkbenchBtn").addEventListener("click", closeModal);
  el("workbenchModal").addEventListener("click", (e) => {
    if (e.target === el("workbenchModal")) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !el("workbenchModal").classList.contains("hidden")) {
      closeModal();
    }
  });

  el("copySqlBtn").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(el("workbenchSqlSnippet").textContent);
      el("copySqlBtn").textContent = "Copied!";
      setTimeout(() => {
        el("copySqlBtn").textContent = "Copy SQL Queries";
      }, 1400);
    } catch {
      showFeedback("Clipboard access denied by browser.", true);
    }
  });

  el("retryDbInitBtn").addEventListener("click", async () => {
    try {
      await apiRequest("/api/db/init", { method: "POST" });
      await Promise.all([loadHealth(), loadStats(), loadDocuments()]);
    } catch (err) {
      el("dbAlertMessage").textContent = err.message;
    }
  });
}

async function boot() {
  wireEvents();
  await loadHealth();
  await Promise.all([loadStats(), loadDocuments()]);
}

boot();
