/* SolidWriting Web shell controller.
 *
 * Talks to the self-hosted Pyodide Web Worker, renders positioned layout JSON
 * through the Canvas2D renderer, and drives the desktop-style title bar,
 * ribbon, Backstage, dialogs, Canvas editing UX, zoom, find/replace, local
 * autosave recovery and honest export capability reporting.
 */
(function () {
  "use strict";

  const Templates = window.SolidWritingTemplates;
  const Settings = window.SolidWritingSettings;
  const Core = window.SolidWritingCore;
  const Renderer = window.SolidWritingRenderer;

  const DRAFTS_KEY = "solidwriting-web-drafts-v1";
  const RECENT_FILES_KEY = "solidwriting-web-recent-files-v1";
  const HANDLE_DB_NAME = "solidwriting-web-file-handles";
  const MAX_DRAFTS = 5;
  const MAX_RECENT_FILES = 8;
  const MAX_SNAPSHOT_BYTES = 2500000;
  const GLIDE_ACTIONS = new Set([
    "move_caret",
    "set_caret_pointer",
    "set_selection",
    "find",
    "find_next",
    "find_previous",
    "select_all",
  ]);
  const SYMBOL_CATALOG = [
    { category: "Math", name: "Plus-minus sign", cp: 0x00b1 },
    { category: "Math", name: "Multiplication sign", cp: 0x00d7 },
    { category: "Math", name: "Division sign", cp: 0x00f7 },
    { category: "Math", name: "Not equal", cp: 0x2260 },
    { category: "Math", name: "Almost equal", cp: 0x2248 },
    { category: "Math", name: "Less than or equal", cp: 0x2264 },
    { category: "Math", name: "Greater than or equal", cp: 0x2265 },
    { category: "Math", name: "Infinity", cp: 0x221e },
    { category: "Math", name: "Summation", cp: 0x2211 },
    { category: "Math", name: "Product", cp: 0x220f },
    { category: "Math", name: "Integral", cp: 0x222b },
    { category: "Math", name: "Partial derivative", cp: 0x2202 },
    { category: "Math", name: "Square root", cp: 0x221a },
    { category: "Math", name: "Element of", cp: 0x2208 },
    { category: "Math", name: "Empty set", cp: 0x2205 },
    { category: "Math", name: "Union", cp: 0x222a },
    { category: "Math", name: "Intersection", cp: 0x2229 },
    { category: "Math", name: "Plus", cp: 0x002b },
    { category: "Greek", name: "Alpha", cp: 0x03b1 },
    { category: "Greek", name: "Beta", cp: 0x03b2 },
    { category: "Greek", name: "Gamma", cp: 0x03b3 },
    { category: "Greek", name: "Delta", cp: 0x03b4 },
    { category: "Greek", name: "Pi", cp: 0x03c0 },
    { category: "Greek", name: "Sigma", cp: 0x03c3 },
    { category: "Greek", name: "Omega", cp: 0x03c9 },
    { category: "Greek", name: "Capital Delta", cp: 0x0394 },
    { category: "Greek", name: "Capital Sigma", cp: 0x03a3 },
    { category: "Greek", name: "Capital Omega", cp: 0x03a9 },
    { category: "Greek", name: "Theta", cp: 0x03b8 },
    { category: "Greek", name: "Lambda", cp: 0x03bb },
    { category: "Greek", name: "Mu", cp: 0x03bc },
    { category: "Arrows", name: "Left arrow", cp: 0x2190 },
    { category: "Arrows", name: "Up arrow", cp: 0x2191 },
    { category: "Arrows", name: "Right arrow", cp: 0x2192 },
    { category: "Arrows", name: "Down arrow", cp: 0x2193 },
    { category: "Arrows", name: "Left-right arrow", cp: 0x2194 },
    { category: "Arrows", name: "Rightwards double arrow", cp: 0x21d2 },
    { category: "Arrows", name: "Left right double arrow", cp: 0x21d4 },
    { category: "Arrows", name: "Heavy right arrow", cp: 0x27a1 },
    { category: "Arrows", name: "Bullet", cp: 0x2022 },
    { category: "Currency", name: "Euro sign", cp: 0x20ac },
    { category: "Currency", name: "Pound sign", cp: 0x00a3 },
    { category: "Currency", name: "Yen sign", cp: 0x00a5 },
    { category: "Currency", name: "Cent sign", cp: 0x00a2 },
    { category: "Currency", name: "Dollar sign", cp: 0x0024 },
    { category: "Currency", name: "Section sign", cp: 0x00a7 },
    { category: "Currency", name: "Paragraph sign", cp: 0x00b6 },
    { category: "Currency", name: "Copyright sign", cp: 0x00a9 },
    { category: "Currency", name: "Registered sign", cp: 0x00ae },
    { category: "Currency", name: "Degree sign", cp: 0x00b0 },
  ];
  const MIME_BY_FMT = {
    docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    odt: "application/vnd.oasis.opendocument.text",
    rtf: "application/rtf",
    md: "text/markdown",
    html: "text/html",
    pdf: "application/pdf",
    docm: "application/vnd.ms-word.document.macroEnabled.12",
    txt: "text/plain",
  };

  function $(id) {
    return document.getElementById(id);
  }

  function qs(selector, root) {
    return (root || document).querySelector(selector);
  }

  function qsa(selector, root) {
    return Array.from((root || document).querySelectorAll(selector));
  }

  function makeEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function prefersReducedMotion() {
    try {
      return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    } catch (_err) {
      return false;
    }
  }

  function getStorage() {
    try {
      return window.localStorage;
    } catch (_err) {
      return null;
    }
  }

  function storageAvailable() {
    const store = getStorage();
    if (!store) return false;
    try {
      const probe = "__sw_probe__";
      store.setItem(probe, "1");
      store.removeItem(probe);
      return true;
    } catch (_err) {
      return false;
    }
  }

  function formatTime(ms) {
    try {
      return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch (_err) {
      return "";
    }
  }

  function formatDateTime(ms) {
    try {
      return new Date(ms).toLocaleString([], {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch (_err) {
      return "";
    }
  }

  function sanitizeFileNamePart(text) {
    return (
      String(text || "document")
        .replace(/[\\/:*?"<>|]+/g, "-")
        .replace(/\s+/g, " ")
        .trim()
        .slice(0, 80) || "document"
    );
  }

  function stripExtension(name) {
    const base = String(name || "").replace(/^.*[\\/]/, "");
    const idx = base.lastIndexOf(".");
    return idx > 0 ? base.slice(0, idx) : base;
  }

  function extensionOf(name) {
    const match = /\\.([A-Za-z0-9]+)$/.exec(String(name || ""));
    return match ? match[1].toLowerCase() : "";
  }

  function bytesFromBase64(b64) {
    const binary = atob(b64);
    const out = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) out[i] = binary.charCodeAt(i);
    return out;
  }

  function base64FromBytes(bytes) {
    const view = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < view.length; i += chunk) {
      binary += String.fromCharCode.apply(null, view.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  function normalizeBytes(value) {
    if (value instanceof Uint8Array) return value;
    if (value instanceof ArrayBuffer) return new Uint8Array(value);
    if (ArrayBuffer.isView(value)) return new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
    if (Array.isArray(value)) return Uint8Array.from(value);
    return new Uint8Array(0);
  }

  // ------------------------------------------------------------------
  // DOM references
  // ------------------------------------------------------------------

  const appEl = $("app");
  const editorInput = $("editorInput");
  const pagesViewport = $("pages");
  const pagesStage = $("pagesStage");
  const pagesHost = $("pagesHost");
  const pagesEmpty = $("pagesEmpty");
  const overlayLayer = $("overlayLayer");
  const statusBar = $("statusBar");
  const statusEl = $("status");
  const pageInfoEl = $("pageInfo");
  const wordCountEl = $("wordCountLabel");
  const charCountEl = $("charCountLabel");
  const zoomSlider = $("zoomSlider");
  const zoomLabel = $("zoomLabel");
  const docTitleInput = $("docTitle");
  const saveStateEl = $("saveState");
  const capabilityInfo = $("capabilityInfo");
  const ctxMenu = $("ctxMenu");
  const startModal = $("startModal");
  const settingsModal = $("settingsModal");
  const aboutModal = $("aboutModal");
  const commandModal = $("commandModal");
  const wordCountModal = $("wordCountModal");
  const findBar = $("findBar");
  const findInput = $("findInput");
  const replaceInput = $("replaceInput");
  const findCase = $("findCase");
  const findWhole = $("findWhole");
  const findRegex = $("findRegex");
  const findCountEl = $("findCount");
  const fileInput = $("fileInput");
  const imageInput = $("imageInput");
  const tablePicker = $("tablePicker");
  const tableGrid = $("tableGrid");
  const tablePickerStatus = $("tablePickerStatus");
  const insertTableBtn = $("insertTableBtn");
  const insertShapeBtn = $("insertShapeBtn");
  const shapePicker = $("shapePicker");
  const shapeGrid = $("shapeGrid");
  const equationModal = $("equationModal");
  const equationMode = $("equationMode");
  const equationInput = $("equationInput");
  const equationError = $("equationError");
  const insertEquationBtn = $("insertEquationBtn");
  const symbolModal = $("symbolModal");
  const symbolCategory = $("symbolCategory");
  const symbolGrid = $("symbolGrid");
  const linkModal = $("linkModal");
  const linkUrlInput = $("linkUrlInput");
  const linkError = $("linkError");
  const applyLinkBtn = $("applyLinkBtn");
  const removeLinkBtn = $("removeLinkBtn");
  const settingsSearch = $("settingsSearch");
  const settingsNoMatches = $("settingsNoMatches");
  const settingAutosaveDelay = $("settingAutosaveDelay");
  const paragraphSpacingSelect = $("paragraphSpacingSelect");

  // ------------------------------------------------------------------
  // Persisted settings & state
  // ------------------------------------------------------------------

  let settings = Settings.loadSettings(getStorage(), prefersReducedMotion(), Settings.STORAGE_KEY);

  const state = {
    workerReady: false,
    workerError: "",
    layoutRaw: null,
    layout: Core.normalizeLayout(null),
    capabilities: {},
    pyodideInfo: "",
    pdfCapability: { available: false, reason: "Initializing Pyodide runtime..." },
    catalog: Templates.normalizeCatalog(null),
    currentZoom: 100,
    renderedZoom: 100,
    currentPage: 1,
    currentTab: "home",
    focusMode: false,
    findOpen: false,
    replaceMode: false,
    findQuery: "",
    findCount: 0,
    findIndex: 0,
    clipboardText: "",
    documentTitle: "Untitled",
    filename: "",
    titleEdited: false,
    lastSentTitle: "",
    dirty: false,
    cleanLabel: "Starting runtime…",
    editVersion: 0,
    autoSavedVersion: 0,
    autoSaving: false,
    lastAutosaveAt: 0,
    autosaveTimer: 0,
    draftId: "",
    glideOnNextPaint: false,
    revealCaretOnNextPaint: false,
    paintSeq: 0,
    requestCounter: 0,
    lastAppliedRequestId: 0,
    lastLayoutAction: "",
    lastCaretChangeAt: 0,
    pendingOperation: null,
    paletteSelected: 0,
    lastWarningKey: "",
    highlightOn: false,
    canUndo: undefined,
    canRedo: undefined,
  };

  let pdfCapability = state.pdfCapability;

  // ------------------------------------------------------------------
  // Worker client
  // ------------------------------------------------------------------

  const worker = new Worker("worker.js", { type: "module" });
  const exportQueue = [];
  let activeExport = null;
  const docQueue = [];
  let activeDocOp = null;
  let lastAppliedRequestId = 0;

  function nextRequestId() {
    state.requestCounter += 1;
    return state.requestCounter;
  }

  function isDocBusy() {
    return Boolean(activeDocOp) || docQueue.length > 0;
  }

  function pumpDocQueue() {
    if (activeDocOp || !state.workerReady || docQueue.length === 0) return;
    const task = docQueue.shift();
    task.id = nextRequestId();
    activeDocOp = task;
    const payload = Object.assign({ type: task.type, id: task.id, requestId: task.id }, task.payload || {});
    if (task.type === "edit") {
      payload.action = task.action;
      payload.value = task.value;
    }
    worker.postMessage(payload);
  }

  function onDocQueueIdle() {
    if (isDocBusy()) return;
    pumpExportQueue();
    if (settings.autosave && state.dirty && state.autoSavedVersion !== state.editVersion && !state.autoSaving) {
      scheduleAutosave();
    }
  }

  function queueDocumentOperation(type, payload, options) {
    const task = { kind: type, type, payload: payload || {}, options: options || {} };
    docQueue.push(task);
    pumpDocQueue();
    return task;
  }

  function sendEdit(action, value, options) {
    const opts = options || {};
    const task = {
      kind: "edit",
      type: "edit",
      action: String(action),
      value: value === undefined ? null : value,
      options: opts,
    };
    if (!Core.mergePendingEdit(docQueue, task)) docQueue.push(task);
    if (opts.dirty) markDirty(true);
    pumpDocQueue();
    return true;
  }

  worker.onmessage = (event) => {
    const msg = event.data;
    if (!msg || typeof msg !== "object") return;
    if (msg.type === "ready") {
      state.workerReady = true;
      state.workerError = "";
      appEl.dataset.runtime = "ready";
      state.cleanLabel = "Ready";
      if (msg.capabilities && typeof msg.capabilities === "object") {
        state.capabilities = Object.assign({}, state.capabilities, msg.capabilities);
        if (msg.capabilities.pdf) setPdfCapability(msg.capabilities.pdf);
        if (msg.capabilities.pyodide_version) state.pyodideInfo = String(msg.capabilities.pyodide_version);
        if (
          Array.isArray(msg.capabilities.templates) ||
          (msg.capabilities.templates && typeof msg.capabilities.templates === "object")
        ) {
          updateCatalog(msg.capabilities.templates);
        }
      }
      if (!state.pyodideInfo) state.pyodideInfo = "Pyodide 314.0.8 / CPython 3.14.2 (self-hosted)";
      if (msg.pyodide_version) state.pyodideInfo = String(msg.pyodide_version);
      if (msg.templates || msg.catalog) updateCatalog(msg.templates || msg.catalog);
      setStatus("Ready. Documents stay in this browser.");
      if (msg.layout) handleLayout(msg.layout, { fromReady: true, action: "ready" });
      updateSaveState();
      pumpDocQueue();
      pumpExportQueue();
      if (settings.autosave && state.dirty && !isDocBusy()) scheduleAutosave();
      updateDiagnostics();
      return;
    }
    if (msg.type === "layout") {
      if (activeDocOp && msg.requestId != null) {
        if (msg.requestId !== activeDocOp.id) return;
        if (Core.isStaleLayoutResponse(msg, activeDocOp.id, lastAppliedRequestId)) return;
        lastAppliedRequestId = Math.max(lastAppliedRequestId, msg.requestId);
        state.lastAppliedRequestId = lastAppliedRequestId;
      } else if (activeDocOp && msg.requestId == null) {
        // tolerate a legacy reply only while an operation is active
      } else if (!activeDocOp) {
        return;
      }
      const finished = activeDocOp;
      if (finished) activeDocOp = null;
      if (msg.capabilities && typeof msg.capabilities === "object") {
        state.capabilities = Object.assign({}, state.capabilities, msg.capabilities);
        if (msg.capabilities.pdf) setPdfCapability(msg.capabilities.pdf);
      }
      if (msg.templates || msg.catalog) updateCatalog(msg.templates || msg.catalog);
      if (msg.filename && finished && finished.type === "open" && !state.filename) {
        state.filename = String(msg.filename);
      }
      if (msg.clipboard && typeof msg.clipboard === "object") {
        if (typeof msg.clipboard.text === "string" && msg.clipboard.text) state.clipboardText = msg.clipboard.text;
      } else if (typeof msg.clipboard === "string" && msg.clipboard) {
        state.clipboardText = msg.clipboard;
      }
      const action = msg.action || (finished && finished.action) || (finished && finished.type) || "";
      if (msg.layout) {
        state.lastLayoutAction = action;
        handleLayout(msg.layout, { fromReady: false, action, requestId: msg.requestId });
      }
      if (finished && finished.options && typeof finished.options.onSuccess === "function") {
        finished.options.onSuccess(msg);
      }
      pumpDocQueue();
      onDocQueueIdle();
      updateSaveState();
      return;
    }
    if (msg.type === "templates" || msg.type === "catalog" || msg.type === "template-catalog") {
      updateCatalog(msg.templates || msg.catalog || msg.data);
      return;
    }
    if (msg.type === "capabilities") {
      state.capabilities = Object.assign({}, state.capabilities, msg.capabilities || msg);
      if (msg.capabilities && msg.capabilities.pdf) setPdfCapability(msg.capabilities.pdf);
      updateDiagnostics();
      return;
    }
    if (msg.type === "export") {
      if (activeExport && msg.requestId != null && msg.requestId !== activeExport.id) return;
      const pending =
        activeExport && (!activeExport.fmt || activeExport.fmt === msg.fmt)
          ? activeExport
          : { fmt: msg.fmt, intent: "export" };
      activeExport = null;
      const bytes = normalizeBytes(msg.bytes);
      handleExportResponse(pending, bytes).catch((err) => {
        setStatus(`Export failed (.${pending.fmt}): ${err && err.message ? err.message : err}`, "error");
      });
      pumpExportQueue();
      return;
    }
    if (msg.type === "export-error") {
      if (activeExport && msg.requestId != null && msg.requestId !== activeExport.id) return;
      const pending =
        activeExport && (!activeExport.fmt || activeExport.fmt === msg.fmt)
          ? activeExport
          : { fmt: msg.fmt, intent: "export" };
      activeExport = null;
      if (pending.intent === "autosave") {
        state.autoSaving = false;
        updateSaveState();
        setStatus(`Autosave failed: ${msg.message || "export error"}`, "error");
      } else {
        setStatus(`Export failed (.${pending.fmt}): ${msg.message || "export error"}`, "error");
        updateSaveState();
      }
      pumpExportQueue();
      return;
    }
    if (msg.type === "password_required") {
      const finished = activeDocOp;
      if (finished && msg.requestId != null && msg.requestId !== finished.id) return;
      activeDocOp = null;
      const pendingName =
        (finished && finished.payload && finished.payload.name) || msg.name || state.filename || "document";
      const pendingBytes = finished && finished.payload ? finished.payload.bytes : null;
      const promptText = msg.retry
        ? `Incorrect password for ${pendingName}. Enter password:`
        : `${pendingName} is encrypted. Enter password to open:`;
      const entered =
        pendingBytes && typeof window !== "undefined" && typeof window.prompt === "function"
          ? window.prompt(promptText, "")
          : null;
      if (typeof entered === "string") {
        setStatus(`Decrypting ${pendingName}…`);
        queueDocumentOperation("open", { name: pendingName, bytes: pendingBytes, password: entered });
      } else {
        state.pendingOperation = null;
        setStatus(`Opening ${pendingName} cancelled (password required).`, "error");
        pumpDocQueue();
        onDocQueueIdle();
        updateSaveState();
      }
      return;
    }
    if (msg.type === "error") {
      const text = msg.message || "Unknown worker error";
      const requestId = msg.requestId == null ? null : msg.requestId;
      if (activeDocOp && (requestId == null || requestId === activeDocOp.id)) {
        const failed = activeDocOp;
        activeDocOp = null;
        state.pendingOperation = null;
        setStatus(`Error: ${text}`, "error");
        if (failed.options && typeof failed.options.onError === "function") failed.options.onError(text);
        pumpDocQueue();
        onDocQueueIdle();
        updateSaveState();
        updateDiagnostics();
        return;
      }
      if (requestId != null && lastAppliedRequestId > 0 && requestId <= lastAppliedRequestId) return;
      if (activeExport && requestId != null && requestId === activeExport.id) {
        activeExport = null;
        pumpExportQueue();
      }
      state.pendingOperation = null;
      if (!state.workerReady) {
        state.workerError = text;
        appEl.dataset.runtime = "error";
        if (pagesEmpty) {
          pagesEmpty.hidden = false;
          pagesEmpty.replaceChildren();
          pagesEmpty.appendChild(makeEl("strong", "", "SolidWriting Web could not start"));
          pagesEmpty.appendChild(makeEl("span", "", text));
        }
        updateSaveState();
      }
      setStatus(`Error: ${text}`, "error");
      updateDiagnostics();
      return;
    }
    if (msg.type === "status" && msg.message) {
      setStatus(String(msg.message));
    }
  };

  worker.onerror = (event) => {
    const text = (event && event.message) || "Worker failed to load";
    state.workerError = text;
    appEl.dataset.runtime = "error";
    if (!state.workerReady) {
      if (pagesEmpty) {
        pagesEmpty.hidden = false;
        pagesEmpty.replaceChildren();
        pagesEmpty.appendChild(makeEl("strong", "", "SolidWriting Web could not start"));
        pagesEmpty.appendChild(makeEl("span", "", text));
      }
    }
    setStatus(`Worker error: ${text}`, "error");
    updateSaveState();
    updateDiagnostics();
  };

  // ------------------------------------------------------------------
  // Status, save state, PDF capability
  // ------------------------------------------------------------------

  let statusTimer = 0;
  function setStatus(text, tone) {
    if (!statusEl) return;
    statusEl.textContent = String(text || "");
    if (tone === "error" || tone === "success") statusEl.dataset.tone = tone;
    else delete statusEl.dataset.tone;
    if (statusTimer) clearTimeout(statusTimer);
    if (tone !== "error") {
      statusTimer = setTimeout(() => {
        statusTimer = 0;
        if (!state.workerReady) return;
        if (statusEl.textContent === String(text || "")) {
          statusEl.dataset.tone = "";
          statusEl.textContent = "Ready";
        }
      }, 6000);
    }
  }

  function updateSaveState() {
    if (!saveStateEl) return;
    let text = "Saved";
    if (!state.workerReady) {
      text = state.workerError ? "Runtime error" : "Starting runtime…";
    } else if (state.autoSaving) {
      text = "Saving draft…";
    } else if (state.dirty) {
      if (settings.autosave && state.lastAutosaveAt && state.autoSavedVersion === state.editVersion) {
        text = `Draft saved ${formatTime(state.lastAutosaveAt)}`;
      } else {
        text = "Unsaved changes";
      }
    } else {
      text = state.cleanLabel || "Saved";
    }
    saveStateEl.textContent = text;
    if (saveStateEl !== null) saveStateEl.title = text;
  }

  function setPdfCapability(cap) {
    pdfCapability =
      cap && typeof cap === "object"
        ? {
            available: Boolean(cap.available),
            engine: cap.engine || "",
            reason: cap.reason || "",
            rtl_shaping: Boolean(cap.rtl_shaping),
          }
        : { available: false, reason: "PDF runtime status not reported" };
    state.pdfCapability = pdfCapability;
    const reason = pdfCapability.reason || "PDF runtime unavailable";
    for (const btn of qsa('[data-export="pdf"], #exportPdfBtn')) {
      btn.disabled = !pdfCapability.available;
      btn.title = pdfCapability.available ? "Export the document as PDF" : `PDF export unavailable: ${reason}`;
    }
    const cardDesc = $("pdfCardDesc");
    if (cardDesc) {
      cardDesc.textContent = pdfCapability.available
        ? `PDF export available via the bundled ReportLab engine${
            pdfCapability.rtl_shaping ? "" : " (RTL shaping unsupported)"
          }.`
        : `PDF export unavailable: ${reason}`;
    }
    const infoPdf = $("infoPdfStatus");
    if (infoPdf) {
      infoPdf.textContent = pdfCapability.available
        ? `PDF export capability: available (${pdfCapability.engine || "ReportLab"} engine)${
            pdfCapability.rtl_shaping ? "" : "; RTL shaping unsupported"
          }.`
        : `PDF export capability: unavailable — ${reason}`;
    }
    if (capabilityInfo) {
      if (!state.workerReady) {
        capabilityInfo.textContent = "Starting…";
        capabilityInfo.title = "Starting the self-hosted Pyodide WebAssembly runtime";
      } else if (pdfCapability.available) {
        capabilityInfo.textContent = "Pyodide WASM";
        capabilityInfo.title = "Self-hosted Pyodide WebAssembly runtime; PDF export available";
      } else {
        capabilityInfo.textContent = "Pyodide WASM · PDF off";
        capabilityInfo.title = `Self-hosted Pyodide WebAssembly runtime; PDF export unavailable: ${reason}`;
      }
    }
    updateDiagnostics();
  }

  // ------------------------------------------------------------------
  // Local draft store / recent file list / recovery
  // ------------------------------------------------------------------

  function readDrafts() {
    const store = getStorage();
    if (!store) return [];
    try {
      const raw = store.getItem(DRAFTS_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      return parsed
        .filter(
          (item) =>
            item && typeof item === "object" && typeof item.id === "string" && typeof item.updatedAt === "number",
        )
        .sort((a, b) => b.updatedAt - a.updatedAt)
        .slice(0, MAX_DRAFTS);
    } catch (_err) {
      return [];
    }
  }

  function persistDrafts(list) {
    const store = getStorage();
    if (!store) return false;
    try {
      store.setItem(DRAFTS_KEY, JSON.stringify(list.slice(0, MAX_DRAFTS)));
      return true;
    } catch (_err) {
      return false;
    }
  }

  function newDraftId() {
    return `draft-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
  }

  function readRecentFiles() {
    const store = getStorage();
    if (!store) return [];
    try {
      const raw = store.getItem(RECENT_FILES_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      return parsed
        .filter(
          (item) =>
            item &&
            typeof item === "object" &&
            typeof item.id === "string" &&
            typeof item.name === "string" &&
            typeof item.openedAt === "number",
        )
        .sort((a, b) => b.openedAt - a.openedAt)
        .slice(0, MAX_RECENT_FILES);
    } catch (_err) {
      return [];
    }
  }

  function persistRecentFiles(list) {
    const store = getStorage();
    if (!store) return false;
    try {
      store.setItem(RECENT_FILES_KEY, JSON.stringify(list.slice(0, MAX_RECENT_FILES)));
      return true;
    } catch (_err) {
      return false;
    }
  }

  function hasFileSystemAccess() {
    return typeof window.showOpenFilePicker === "function";
  }

  function formatFileSize(bytes) {
    const n = Number(bytes) || 0;
    if (n <= 0) return "";
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
    return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  }

  function openHandleDatabase() {
    return new Promise((resolve, reject) => {
      if (typeof indexedDB === "undefined") {
        reject(new Error("IndexedDB unavailable"));
        return;
      }
      const request = indexedDB.open(HANDLE_DB_NAME, 1);
      request.onupgradeneeded = () => {
        const db = request.result;
        if (!db.objectStoreNames.contains("handles")) db.createObjectStore("handles");
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error || new Error("IndexedDB unavailable"));
    });
  }

  async function storeFileHandle(id, handle) {
    if (!handle || typeof indexedDB === "undefined") return;
    try {
      const db = await openHandleDatabase();
      await new Promise((resolve, reject) => {
        const tx = db.transaction("handles", "readwrite");
        tx.objectStore("handles").put(handle, id);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error || new Error("handle store failed"));
      });
      db.close();
    } catch (_err) {
      /* recent file metadata still works; reopening falls back to the picker */
    }
  }

  async function loadFileHandle(id) {
    if (typeof indexedDB === "undefined") return null;
    try {
      const db = await openHandleDatabase();
      const handle = await new Promise((resolve, reject) => {
        const tx = db.transaction("handles", "readonly");
        const request = tx.objectStore("handles").get(id);
        request.onsuccess = () => resolve(request.result || null);
        request.onerror = () => reject(request.error || new Error("handle read failed"));
      });
      db.close();
      return handle;
    } catch (_err) {
      return null;
    }
  }

  async function deleteFileHandle(id) {
    if (typeof indexedDB === "undefined") return;
    try {
      const db = await openHandleDatabase();
      await new Promise((resolve) => {
        const tx = db.transaction("handles", "readwrite");
        tx.objectStore("handles").delete(id);
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      });
      db.close();
    } catch (_err) {
      /* metadata removal is enough */
    }
  }

  function newRecentFileId() {
    return `file-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
  }

  function rememberRecentFile(file, info) {
    const details = info || {};
    const name = String(file.name || "document");
    const size = Number(file.size) || 0;
    const id = details.recentId || newRecentFileId();
    const entry = {
      id,
      name,
      size,
      openedAt: Date.now(),
      access: details.access || "file-input",
    };
    let list = readRecentFiles().filter(
      (item) => item.id !== id && !(item.name === name && Number(item.size) === size),
    );
    list.unshift(entry);
    list = list.slice(0, MAX_RECENT_FILES);
    persistRecentFiles(list);
    if (details.handle) storeFileHandle(id, details.handle);
    renderRecentFileLists();
    return entry;
  }

  function removeRecentFileEntry(id) {
    const entry = readRecentFiles().find((item) => item.id === id);
    persistRecentFiles(readRecentFiles().filter((item) => item.id !== id));
    deleteFileHandle(id);
    renderRecentFileLists();
    setStatus(
      entry
        ? `Removed “${entry.name}” from recent files. The file on your device was not changed.`
        : "Removed from recent files. The file on your device was not changed.",
    );
  }

  async function reopenRecentFile(id) {
    const entry = readRecentFiles().find((item) => item.id === id);
    if (!entry) {
      setStatus("That recent file entry no longer exists.", "error");
      return;
    }
    if (entry.access === "file-system" && hasFileSystemAccess()) {
      try {
        const handle = await loadFileHandle(entry.id);
        if (handle) {
          let permission = "granted";
          if (typeof handle.queryPermission === "function") {
            permission = await handle.queryPermission({ mode: "read" });
          }
          if (permission === "prompt" && typeof handle.requestPermission === "function") {
            permission = await handle.requestPermission({ mode: "read" });
          }
          if (permission === "granted") {
            const file = await handle.getFile();
            openLocalFile(file, { access: "file-system", handle, recentId: entry.id });
            return;
          }
        }
      } catch (_err) {
        /* permission or handle expired; fall back to the picker */
      }
      setStatus(`Could not reopen “${entry.name}” automatically. Choose it again.`);
    } else if (!hasFileSystemAccess()) {
      setStatus(`This browser can only open files with the picker. Choose “${entry.name}” again.`);
      openPicker();
      return;
    } else {
      setStatus(`Choose “${entry.name}” again to reopen it.`);
    }
    openPicker();
  }

  function storeDraftSnapshot(bytes, meta) {
    const view = normalizeBytes(bytes);
    const info = meta || {};
    if (view.length > MAX_SNAPSHOT_BYTES) {
      setStatus("This document is too large for local autosave storage; use Save to download a copy.", "error");
      return false;
    }
    if (!state.draftId) state.draftId = newDraftId();
    let list = readDrafts().filter((item) => item.id !== state.draftId);
    const stats = state.layout.stats;
    const entry = {
      id: state.draftId,
      title: String(info.title || state.documentTitle || "Untitled"),
      name: String(info.name || state.filename || `${sanitizeFileNamePart(state.documentTitle)}.docx`),
      openName: Core.docxSnapshotName(info.name || state.filename || state.documentTitle),
      updatedAt: Date.now(),
      words: stats.words || 0,
      chars: stats.chars || 0,
      pages: stats.pages || 0,
      size: view.length,
      bytesBase64: base64FromBytes(view),
    };
    list.unshift(entry);
    list = list.slice(0, MAX_DRAFTS);
    let ok = persistDrafts(list);
    while (!ok && list.length > 1) {
      list = list.slice(0, list.length - 1);
      ok = persistDrafts(list);
    }
    if (!ok) {
      setStatus("Local browser storage is full or unavailable; the draft could not be autosaved.", "error");
      return false;
    }
    renderDraftLists();
    return true;
  }

  function removeDraft(id) {
    const draft = readDrafts().find((item) => item.id === id);
    const list = readDrafts().filter((item) => item.id !== id);
    persistDrafts(list);
    if (state.draftId === id) state.draftId = newDraftId();
    renderDraftLists();
    setStatus(
      draft
        ? `Discarded local draft “${draft.title || "Untitled"}”. Your file was not changed.`
        : "Discarded the local draft. Your file was not changed.",
    );
  }

  function restoreDraft(id) {
    const draft = readDrafts().find((item) => item.id === id);
    if (!draft) {
      setStatus("That draft no longer exists.", "error");
      return;
    }
    if (!draft.bytesBase64) {
      setStatus("This draft has no stored document bytes yet. Edit and autosave it first.", "error");
      return;
    }
    let bytes;
    try {
      bytes = bytesFromBase64(draft.bytesBase64);
    } catch (_err) {
      setStatus("The stored draft could not be decoded.", "error");
      return;
    }
    closeAllModals();
    closeBackstage();
    state.draftId = draft.id;
    state.filename = draft.name || "recovered.docx";
    state.documentTitle = draft.title || stripExtension(state.filename) || "Recovered";
    state.titleEdited = false;
    docTitleInput.value = state.documentTitle;
    state.cleanLabel = "Restored draft";
    state.dirty = false;
    state.pendingOperation = { label: `Restored draft “${state.documentTitle}”.` };
    clearFindState({ hide: true, notifyWorker: false });
    cancelZoomAnimation();
    pagesStage.style.transform = "";
    updateSaveState();
    setStatus(`Restoring draft “${state.documentTitle}”…`);
    const openName = draft.openName || Core.docxSnapshotName(draft.name || draft.title);
    queueDocumentOperation("open", { name: openName, bytes });
  }

  function renderDraftItem(draft) {
    const item = makeEl("div", "recent-item");
    const main = makeEl("div", "recent-item-main");
    main.appendChild(makeEl("span", "recent-item-title", draft.title || "Untitled"));
    const metaParts = [];
    metaParts.push(Core.formatCount(draft.words || 0, "word", "words"));
    metaParts.push(Core.formatCount(draft.pages || 0, "page", "pages"));
    metaParts.push(formatDateTime(draft.updatedAt));
    metaParts.push("Stored in this browser");
    if (!draft.bytesBase64) metaParts.push("no bytes stored yet");
    main.appendChild(makeEl("span", "recent-item-meta", metaParts.join(" · ")));
    item.appendChild(main);

    const restoreBtn = makeEl("button", "btn", "Restore draft");
    restoreBtn.type = "button";
    restoreBtn.disabled = !draft.bytesBase64;
    restoreBtn.title = draft.bytesBase64
      ? "Load this stored copy into the editor and replace the open document"
      : "This draft has no stored document bytes yet.";
    restoreBtn.setAttribute("aria-label", `Restore draft ${draft.title || "Untitled"}`);
    restoreBtn.addEventListener("click", () => restoreDraft(draft.id));
    item.appendChild(restoreBtn);

    const discardBtn = makeEl("button", "btn danger", "Discard draft");
    discardBtn.type = "button";
    discardBtn.setAttribute("aria-label", `Discard draft ${draft.title || "Untitled"}`);
    discardBtn.title = "Delete only the stored copy in this browser. Your file is not changed.";
    discardBtn.addEventListener("click", () => removeDraft(draft.id));
    item.appendChild(discardBtn);
    return item;
  }

  function renderRecentFileItem(entry) {
    const item = makeEl("div", "recent-item");
    const main = makeEl("div", "recent-item-main");
    main.appendChild(makeEl("span", "recent-item-title", entry.name || "Untitled"));
    const metaParts = [formatDateTime(entry.openedAt)];
    const sizeLabel = formatFileSize(entry.size);
    if (sizeLabel) metaParts.push(sizeLabel);
    const accessLabels = {
      "file-system": "Opened with File System Access",
      "save-download": "Saved to your device",
      "file-drop": "Opened by dropping the file",
    };
    metaParts.push(accessLabels[entry.access] || "Opened with the browser file picker");
    main.appendChild(makeEl("span", "recent-item-meta", metaParts.join(" · ")));
    item.appendChild(main);

    const reopenBtn = makeEl("button", "btn", entry.access === "file-system" ? "Reopen" : "Choose again");
    reopenBtn.type = "button";
    reopenBtn.title =
      entry.access === "file-system"
        ? "Open this file again from your device"
        : "This browser cannot reopen the file automatically. Pick it again.";
    const reopenLabel = entry.access === "file-system" ? "Reopen" : "Choose again";
    reopenBtn.setAttribute("aria-label", `${reopenLabel} ${entry.name || "file"}`);
    reopenBtn.addEventListener("click", () => reopenRecentFile(entry.id));
    item.appendChild(reopenBtn);

    const removeBtn = makeEl("button", "btn", "Remove from list");
    removeBtn.type = "button";
    removeBtn.title = "Remove from this list only. The file on your device is not deleted.";
    removeBtn.setAttribute("aria-label", `Remove ${entry.name || "file"} from recent files`);
    removeBtn.addEventListener("click", () => removeRecentFileEntry(entry.id));
    item.appendChild(removeBtn);
    return item;
  }

  function fillDraftContainer(container, emptyEl, drafts) {
    if (!container) return;
    container.replaceChildren(...drafts.map(renderDraftItem));
    if (emptyEl) emptyEl.hidden = drafts.length > 0;
  }

  function fillRecentFileContainer(container, emptyEl, files) {
    if (!container) return;
    container.replaceChildren(...files.map(renderRecentFileItem));
    if (emptyEl) emptyEl.hidden = files.length > 0;
  }

  function renderRecentFileLists() {
    const files = readRecentFiles();
    fillRecentFileContainer($("homeRecentFilesList"), $("homeRecentFilesEmpty"), files.slice(0, 4));
    fillRecentFileContainer($("openRecentFilesList"), $("openRecentFilesEmpty"), files);
    const countText = files.length ? `${files.length} file${files.length === 1 ? "" : "s"}` : "";
    const homeCount = $("homeRecentFilesCount");
    if (homeCount) homeCount.textContent = countText;
    const openCount = $("openRecentFilesCount");
    if (openCount) openCount.textContent = countText;
    const browserNote = $("openBrowserNote");
    if (browserNote) {
      browserNote.textContent = hasFileSystemAccess()
        ? "Files open with your browser's file picker. Recent files can reopen when permission allows."
        : "This browser has no File System Access API. Use Open File… and choose the file again.";
    }
  }

  function renderDraftLists() {
    const drafts = readDrafts();
    renderRecentFileLists();
    fillDraftContainer($("homeRecentList"), $("homeRecentEmpty"), drafts.slice(0, 3));
    fillDraftContainer($("openRecentList"), $("openRecentEmpty"), drafts);
    fillDraftContainer($("recoverList"), $("recoverEmpty"), drafts);
    fillDraftContainer($("settingsRecoverList"), $("settingsRecoverEmpty"), drafts);
    const draftCountText = drafts.length ? `${drafts.length} draft${drafts.length === 1 ? "" : "s"}` : "";
    const homeDraftCount = $("homeDraftCount");
    if (homeDraftCount) homeDraftCount.textContent = draftCountText;
    const openDraftCount = $("openDraftCount");
    if (openDraftCount) openDraftCount.textContent = draftCountText;
    const storageOk = storageAvailable();
    const storedBytes = drafts.reduce((total, item) => {
      if (Number.isFinite(Number(item.size))) return total + Number(item.size);
      return total + Math.floor(((item.bytesBase64 || "").length * 3) / 4);
    }, 0);
    const storageText = storageOk
      ? `Local storage is available. ${drafts.length} draft${drafts.length === 1 ? "" : "s"} stored${
          storedBytes ? ` (${formatFileSize(storedBytes)})` : ""
        } in this browser.`
      : "Local storage is unavailable. Settings and drafts will not persist.";
    const recoverStatus = $("recoverStatus");
    if (recoverStatus) {
      recoverStatus.textContent = settings.autosave
        ? `Autosave is on. ${draftCountText || "0 drafts"} stored in this browser's localStorage.`
        : `Autosave is off. ${draftCountText || "0 drafts"} remain in this browser until discarded.`;
    }
    const infoStorage = $("infoStorageStatus");
    if (infoStorage) infoStorage.textContent = storageText;
    const openStorageNote = $("openStorageNote");
    if (openStorageNote) openStorageNote.textContent = storageText;
    const settingsStorage = $("settingsStorageSummary");
    if (settingsStorage) settingsStorage.textContent = storageText;
    updateDiagnostics();
  }

  // ------------------------------------------------------------------
  // Templates / Start Screen content
  // ------------------------------------------------------------------

  function pvLine(cls) {
    return makeEl("span", "pv-line" + (cls ? " " + cls : ""));
  }

  function makeTemplatePreview(kind) {
    const p = makeEl("div", "tpl-preview");
    p.setAttribute("aria-hidden", "true");
    const add = (...nodes) => nodes.forEach((n) => p.appendChild(n));
    const heading = (text) => makeEl("span", "pv-heading", text);
    const lines = (count, cls) => {
      for (let i = 0; i < count; i += 1) {
        add(pvLine(cls || (i === count - 1 ? "short" : i === count - 2 ? "mid" : "")));
      }
    };
    const titleBlock = (text) => {
      const wrap = makeEl("div", "pv-title-block");
      if (text) wrap.appendChild(heading(text));
      wrap.appendChild(pvLine("dark"));
      wrap.appendChild(pvLine("short"));
      add(wrap);
    };
    const bullets = (count) => {
      const wrap = makeEl("div", "pv-bullet-list");
      for (let i = 0; i < count; i += 1) {
        const row = makeEl("div", "pv-bullet-row");
        row.appendChild(makeEl("span", "pv-dot"));
        row.appendChild(pvLine(i % 2 ? "mid" : ""));
        wrap.appendChild(row);
      }
      add(wrap);
    };
    const table = (rows) => {
      const grid = makeEl("div", "pv-table");
      const count = rows || 6;
      for (let i = 0; i < count; i += 1) grid.appendChild(makeEl("span"));
      add(grid);
    };
    switch (kind) {
      case "blank":
        break;
      case "letter":
        add(heading("SENDER"));
        lines(2, "short");
        add(pvLine(""));
        add(pvLine("mid"));
        lines(3);
        add(pvLine("short"));
        break;
      case "report":
        titleBlock("REPORT");
        lines(2);
        add(pvLine("dark"));
        lines(3);
        table(6);
        break;
      case "notes":
        titleBlock("MEETING");
        add(pvLine("short"));
        bullets(4);
        add(pvLine("dark"));
        bullets(2);
        break;
      case "essay":
        const center = makeEl("div", "pv-center");
        center.style.display = "flex";
        center.appendChild(pvLine("dark"));
        center.appendChild(pvLine("mid"));
        p.appendChild(center);
        lines(2);
        add(pvLine("dark"));
        lines(3);
        break;
      case "resume":
        add(heading("NAME"));
        add(pvLine("short"));
        add(pvLine("accent"));
        lines(2);
        add(pvLine("dark"));
        bullets(3);
        add(pvLine("dark"));
        lines(2);
        break;
      case "table":
        titleBlock("INVOICE");
        add(pvLine("short"));
        table(9);
        add(pvLine("mid"));
        break;
      case "list":
        titleBlock("AGENDA");
        bullets(5);
        lines(1);
        break;
      case "steps":
        titleBlock("PROCEDURE");
        lines(1);
        bullets(4);
        lines(2);
        break;
      case "memo":
        add(pvLine("accent"));
        add(pvLine("short"));
        add(pvLine(""));
        lines(3);
        add(pvLine("dark"));
        lines(2);
        break;
      case "columns":
        add(pvLine("dark"));
        add(pvLine("accent"));
        const cols = makeEl("div", "pv-cols");
        for (let c = 0; c < 2; c += 1) {
          const col = makeEl("div");
          for (let i = 0; i < 6; i += 1) col.appendChild(pvLine(i === 5 ? "short" : ""));
          cols.appendChild(col);
        }
        add(cols);
        break;
      case "profile":
        const avatarWrap = makeEl("div", "pv-center");
        avatarWrap.style.display = "flex";
        avatarWrap.appendChild(makeEl("span", "pv-avatar"));
        p.appendChild(avatarWrap);
        add(pvLine("dark"));
        add(pvLine("short"));
        lines(3);
        bullets(2);
        break;
      case "centered":
        const cert = makeEl("div", "pv-cert");
        cert.appendChild(heading("AWARD"));
        cert.appendChild(pvLine("accent"));
        cert.appendChild(pvLine("short"));
        cert.appendChild(pvLine("mid"));
        add(cert);
        break;
      case "recipe":
        titleBlock("RECIPE");
        const two = makeEl("div", "pv-cols");
        for (let c = 0; c < 2; c += 1) {
          const col = makeEl("div");
          for (let i = 0; i < 5; i += 1) col.appendChild(pvLine(i === 4 ? "short" : ""));
          two.appendChild(col);
        }
        add(two);
        lines(2);
        break;
      case "case":
        add(makeEl("div", "pv-band"));
        add(pvLine("dark"));
        lines(4);
        add(pvLine("accent"));
        table(3);
        break;
      default:
        titleBlock("DOCUMENT");
        lines(4);
    }
    return p;
  }

  function renderTemplateCard(tpl) {
    const card = makeEl("button", "template-card");
    card.type = "button";
    card.dataset.template = tpl.id;
    card.title = `Create ${tpl.title}`;
    card.setAttribute("aria-label", `${tpl.title}. ${tpl.description}`);
    card.appendChild(makeTemplatePreview(tpl.preview));
    card.appendChild(makeEl("span", "template-card-title", tpl.title));
    card.appendChild(makeEl("span", "template-card-desc", tpl.description));
    return card;
  }

  function renderHomeTemplates() {
    const search = $("homeTemplateSearch");
    const query = search ? search.value : "";
    const list = Templates.homePreview(state.catalog, query);
    const strip = $("homeTemplateStrip");
    if (strip) strip.replaceChildren(...list.map(renderTemplateCard));
    const empty = $("homeTemplateEmpty");
    if (empty) empty.hidden = list.length > 0;
    const count = $("homeTplCount");
    if (count) count.textContent = `${list.length} of ${state.catalog.length}`;
  }

  function renderNewTemplates() {
    const search = $("newTemplateSearch");
    const query = search ? search.value : "";
    const list = Templates.filterTemplates(state.catalog, query);
    const grid = $("newTemplateGrid");
    if (grid) grid.replaceChildren(...list.map(renderTemplateCard));
    const empty = $("newTemplateEmpty");
    if (empty) empty.hidden = list.length > 0;
    if (grid) grid.hidden = list.length === 0;
    const count = $("newTemplateCount");
    if (count) count.textContent = `${list.length} template${list.length === 1 ? "" : "s"}`;
  }

  function updateCatalog(raw) {
    const next = Templates.normalizeCatalog(raw);
    if (!next || !next.length) return;
    state.catalog = next;
    renderHomeTemplates();
    renderNewTemplates();
  }

  function updateGreeting() {
    const el = $("backstageGreeting");
    if (!el) return;
    const hour = new Date().getHours();
    el.textContent = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  }

  // ------------------------------------------------------------------
  // Settings / theme application
  // ------------------------------------------------------------------

  function syncSettingsControls() {
    const map = {
      settingShowStatusBar: "showStatusBar",
      settingCaretBlink: "caretBlink",
      settingCaretGlide: "caretGlide",
      settingAutosave: "autosave",
      settingAnimations: "animations",
      settingSmoothZoom: "smoothZoom",
    };
    for (const [id, key] of Object.entries(map)) {
      const input = $(id);
      if (input) input.checked = Boolean(settings[key]);
    }
    const backstageAutosave = $("backstageAutosave");
    if (backstageAutosave) backstageAutosave.checked = Boolean(settings.autosave);
    const delaySelect = $("settingAutosaveDelay");
    if (delaySelect) {
      const delayStr = String(settings.autosaveDelay || 1100);
      if (!Array.from(delaySelect.options).some((option) => option.value === delayStr)) {
        setSelectValue(delaySelect, delayStr);
      } else {
        delaySelect.value = delayStr;
      }
    }
    for (const btn of qsa("[data-theme-set]")) {
      btn.setAttribute("aria-pressed", String(btn.dataset.themeSet === settings.theme));
    }
    for (const btn of qsa("[data-density]")) {
      btn.setAttribute("aria-pressed", String(btn.dataset.density === settings.ribbonDensity));
    }
    for (const btn of qsa('[data-command="toggle-statusbar"]')) {
      btn.setAttribute("aria-pressed", String(Boolean(settings.showStatusBar)));
    }
    const motionNote = $("motionNote");
    if (motionNote) {
      motionNote.textContent = settings.animations
        ? "Animation effects are on. Smooth zoom and caret glide follow their own switches."
        : "Animation effects are off. Zoom applies instantly and the caret does not blink or glide.";
    }
    updateDiagnostics();
  }

  function filterSettings() {
    const modal = $("settingsModal");
    if (!modal) return;
    const search = $("settingsSearch");
    const query = search ? search.value.trim().toLowerCase() : "";
    let visiblePanels = 0;
    for (const panel of qsa("[data-settings-panel]", modal)) {
      const tabName = panel.dataset.settingsPanel;
      let panelHasMatch = false;
      for (const section of qsa(".settings-section", panel)) {
        const rows = qsa(".setting-row", section);
        const themes = qsa(".theme-option", section);
        let any = false;
        if (!query) {
          for (const row of rows) row.hidden = false;
          for (const option of themes) option.hidden = false;
          section.hidden = false;
          panelHasMatch = true;
          continue;
        }
        if (rows.length) {
          for (const row of rows) {
            const match = row.textContent.toLowerCase().includes(query);
            row.hidden = !match;
            if (match) any = true;
          }
        } else if (themes.length) {
          for (const option of themes) {
            const match = option.textContent.toLowerCase().includes(query);
            option.hidden = !match;
            if (match) any = true;
          }
        } else {
          any = section.textContent.toLowerCase().includes(query);
        }
        section.hidden = !any;
        if (any) panelHasMatch = true;
      }
      panel.hidden = query ? !panelHasMatch : tabName !== activeSettingsTab;
      if (panelHasMatch) visiblePanels += 1;
    }
    modal.classList.toggle("is-searching", Boolean(query));
    const empty = $("settingsNoMatches");
    if (empty) empty.hidden = !(query && visiblePanels === 0);
  }

  function applyTheme(themeId, options) {
    const next = Settings.normalizeTheme(themeId, settings.theme);
    if (next === settings.theme && !(options && options.force)) {
      syncSettingsControls();
      return;
    }
    settings.theme = next;
    persistSettings();
    applySettings();
  }

  function persistSettings() {
    const ok = Settings.saveSettings(settings, getStorage(), Settings.STORAGE_KEY);
    if (!ok) {
      setStatus("Settings could not be saved to local storage in this browser.", "error");
    }
  }

  function applySettings() {
    const root = document.documentElement;
    root.dataset.theme = settings.theme;
    root.dataset.animations = settings.animations ? "on" : "off";
    root.dataset.ribbonDensity = settings.ribbonDensity;
    if (statusBar) statusBar.hidden = !settings.showStatusBar;
    syncSettingsControls();
    if (!settings.animations || !settings.caretGlide) {
      stopCaretGlide();
    }
    updateCaretBlinkClass();
    if (!settings.animations) {
      settleZoomImmediately();
    }
    if (settings.autosave && state.dirty && state.workerReady) scheduleAutosave();
    if (!settings.autosave && state.autosaveTimer) {
      clearTimeout(state.autosaveTimer);
      state.autosaveTimer = 0;
    }
    renderDraftLists();
    updateDiagnostics();
  }

  // ------------------------------------------------------------------
  // Modal / Backstage focus management
  // ------------------------------------------------------------------

  const modalStack = [];
  let lastBackstageFocus = null;

  function isVisibleElement(el) {
    if (!el) return false;
    if (el.hidden) return false;
    if (el.closest && el.closest("[hidden]")) return false;
    return Boolean(el.getClientRects().length);
  }

  function focusableIn(root) {
    if (!root) return [];
    const selector =
      'button:not([disabled]), a[href], input:not([disabled]):not([type="hidden"]), ' +
      'select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
    return qsa(selector, root).filter((el) => isVisibleElement(el) && !el.closest("[inert]"));
  }

  function focusFirst(root, preferredSelector) {
    if (!root) return;
    let target = preferredSelector ? qs(preferredSelector, root) : null;
    if (!target || !isVisibleElement(target)) {
      const list = focusableIn(root);
      target = list[0] || root;
    }
    try {
      target.focus({ preventScroll: true });
    } catch (_err) {
      /* focus can fail if the element is detached */
    }
  }

  function trapFocus(surface, event) {
    if (!surface || event.key !== "Tab") return;
    const focusables = focusableIn(surface);
    if (!focusables.length) {
      event.preventDefault();
      return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (!surface.contains(active)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
      return;
    }
    if (event.shiftKey && active === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function setBackgroundInert() {
    const backstageOpen = startModal && !startModal.hidden;
    const modalOpen = modalStack.length > 0;
    if (appEl) appEl.inert = backstageOpen || modalOpen;
    if (startModal) startModal.inert = modalOpen;
  }

  function openModal(backdrop, options) {
    if (!backdrop || !backdrop.hidden) {
      if (backdrop) {
        const dialog = qs("[role='dialog']", backdrop) || backdrop;
        focusFirst(dialog, options && options.focusSelector);
      }
      return;
    }
    const prevFocus = document.activeElement;
    backdrop.hidden = false;
    backdrop.style.zIndex = String(100 + modalStack.length * 2);
    modalStack.push({ backdrop, prevFocus });
    setBackgroundInert();
    const dialog = qs("[role='dialog']", backdrop) || backdrop;
    focusFirst(dialog, options && options.focusSelector);
  }

  function closeModal(backdrop) {
    const idx = modalStack.findIndex((entry) => entry.backdrop === backdrop);
    if (idx < 0) {
      if (backdrop) backdrop.hidden = true;
      return;
    }
    const [entry] = modalStack.splice(idx, 1);
    backdrop.hidden = true;
    backdrop.style.zIndex = "";
    setBackgroundInert();
    if (modalStack.length > 0) {
      const top = modalStack[modalStack.length - 1];
      const dialog = qs("[role='dialog']", top.backdrop) || top.backdrop;
      focusFirst(dialog);
      return;
    }
    const prev = entry.prevFocus;
    if (prev && prev.isConnected && prev !== document.body && prev !== editorInput && isVisibleElement(prev)) {
      try {
        prev.focus({ preventScroll: true });
        return;
      } catch (_err) {
        /* ignore */
      }
    }
    if (startModal && !startModal.hidden) {
      const active = qs('.backstage-nav-btn[aria-current="page"]', startModal);
      if (active) {
        active.focus({ preventScroll: true });
        return;
      }
    }
    if (pagesViewport) pagesViewport.focus({ preventScroll: true });
  }

  function closeTopModal() {
    if (!modalStack.length) return;
    closeModal(modalStack[modalStack.length - 1].backdrop);
  }

  function closeAllModals() {
    while (modalStack.length) closeTopModal();
  }

  function openBackstage(page) {
    const targetPage = page || "home";
    if (startModal && !startModal.hidden) {
      switchBackstagePage(targetPage);
      return;
    }
    lastBackstageFocus = document.activeElement;
    renderHomeTemplates();
    renderNewTemplates();
    renderDraftLists();
    updateGreeting();
    closeContextMenu();
    closeTablePicker();
    startModal.hidden = false;
    setBackgroundInert();
    switchBackstagePage(targetPage);
    const currentNav = qs(`.backstage-nav-btn[data-backstage="${targetPage}"]`, startModal);
    if (currentNav && targetPage !== "options") {
      currentNav.focus({ preventScroll: true });
    } else {
      const dialog = qs(".backstage-rail", startModal);
      focusFirst(dialog);
    }
  }

  function closeBackstage() {
    if (!startModal || startModal.hidden) return;
    startModal.hidden = true;
    setBackgroundInert();
    const prev = lastBackstageFocus;
    if (prev && prev.isConnected && prev !== document.body && prev !== editorInput && isVisibleElement(prev)) {
      try {
        prev.focus({ preventScroll: true });
        return;
      } catch (_err) {
        /* ignore */
      }
    }
    if (pagesViewport) pagesViewport.focus({ preventScroll: true });
  }

  function switchBackstagePage(page) {
    if (page === "options") {
      openSettingsModal("general");
      return;
    }
    const valid = qs(`.backstage-page[data-backstage-page="${page}"]`, startModal);
    if (!valid) return;
    for (const pageEl of qsa(".backstage-page", startModal)) {
      pageEl.hidden = pageEl.dataset.backstagePage !== page;
    }
    for (const btn of qsa(".backstage-nav-btn[data-backstage]", startModal)) {
      if (btn.dataset.backstage === "options") continue;
      if (btn.dataset.backstage === page) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    }
    const main = $("backstageMain");
    if (main) main.scrollTop = 0;
    if (page === "recover") renderDraftLists();
    if (page === "export") syncExportUI();
    if (page === "info") updateDiagnostics();
  }

  function openSettingsModal(tab) {
    syncSettingsControls();
    renderDraftLists();
    selectSettingsTab(tab || "general");
    updateDiagnostics();
    if (settingsModal.hidden) {
      openModal(settingsModal, { focusSelector: '#settingsSearch, .dialog-tab[aria-selected="true"]' });
    } else {
      focusFirst(qs("[role='dialog']", settingsModal), '.dialog-tab[aria-selected="true"]');
    }
  }

  function openAboutModal(tab) {
    selectAboutTab(tab || "about");
    updateDiagnostics();
    if (aboutModal.hidden) {
      openModal(aboutModal, { focusSelector: '.dialog-tab[aria-selected="true"]' });
    } else {
      focusFirst(qs("[role='dialog']", aboutModal), '.dialog-tab[aria-selected="true"]');
    }
  }

  let activeSettingsTab = "general";

  function selectSettingsTab(name) {
    activeSettingsTab = name;
    for (const tab of qsa("[data-settings-tab]")) {
      const selected = tab.dataset.settingsTab === name;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
    }
    for (const panel of qsa("[data-settings-panel]")) {
      panel.hidden = panel.dataset.settingsPanel !== name;
    }
    if (settingsSearch) settingsSearch.value = "";
    filterSettings();
    if (name === "recovery") renderDraftLists();
  }

  function selectAboutTab(name) {
    for (const tab of qsa("[data-about-tab]")) {
      const selected = tab.dataset.aboutTab === name;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
    }
    for (const panel of qsa("[data-about-panel]")) {
      panel.hidden = panel.dataset.aboutPanel !== name;
    }
    const title = $("aboutTitle");
    if (title) {
      const labels = {
        about: "About SolidWriting",
        guide: "User Guide",
        shortcuts: "Keyboard Shortcuts",
        licenses: "Licenses and Notices",
        diagnostics: "Diagnostics",
      };
      title.textContent = labels[name] || "About SolidWriting";
    }
    if (name === "diagnostics") updateDiagnostics();
    if (name === "licenses") updateDiagnostics();
  }

  function handleTablistKeydown(event, tabSelector, selectFn) {
    const tabs = qsa(tabSelector).filter(isVisibleElement);
    if (!tabs.length) return;
    const currentIndex = tabs.indexOf(document.activeElement);
    let nextIndex = -1;
    if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % tabs.length;
    else if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") nextIndex = 0;
    else if (event.key === "End") nextIndex = tabs.length - 1;
    if (nextIndex < 0) return;
    event.preventDefault();
    const next = tabs[nextIndex];
    next.focus();
    if (tabSelector === "[data-settings-tab]") selectFn(next.dataset.settingsTab);
    else if (tabSelector === "[data-about-tab]") selectFn(next.dataset.aboutTab);
    else if (tabSelector === "[data-tab]") selectFn(next.dataset.tab);
  }

  // ------------------------------------------------------------------
  // Diagnostics / info
  // ------------------------------------------------------------------

  function describeCapabilities() {
    const caps = state.capabilities || {};
    const parts = [];
    if (caps.pdf) parts.push(`pdf=${caps.pdf.available ? "available" : "unavailable"}`);
    if (Array.isArray(caps.actions)) parts.push(`${caps.actions.length} actions`);
    if (Array.isArray(caps.formats)) parts.push(`formats: ${caps.formats.join("/")}`);
    if (caps.pyodide_version) parts.push(`Pyodide ${caps.pyodide_version}`);
    return parts.length ? parts.join(" · ") : "Loaded; no extra capabilities listed";
  }

  function updateDiagnostics() {
    const set = (id, value) => {
      const node = $(id);
      if (node) node.textContent = value;
    };
    const stats = state.layout ? state.layout.stats : { words: 0, chars: 0, pages: 0 };
    set(
      "diagRuntime",
      state.workerReady
        ? "Ready"
        : state.workerError
          ? `Error — ${state.workerError}`
          : "Starting self-hosted Pyodide runtime…",
    );
    set("diagPyodide", state.pyodideInfo || "Self-hosted Pyodide 314.0.8 / CPython 3.14.2 (waiting for worker)");
    set(
      "diagPdf",
      pdfCapability.available
        ? `Available (${pdfCapability.engine || "ReportLab"}${
            pdfCapability.rtl_shaping ? "" : "; RTL shaping unsupported"
          })`
        : `Unavailable — ${pdfCapability.reason || "unknown reason"}`,
    );
    set("diagCaps", describeCapabilities());
    set(
      "diagDocument",
      `${state.documentTitle || "Untitled"} (${state.filename || "not saved to a file"})${
        state.dirty ? " — modified" : ""
      }`,
    );
    set(
      "diagStats",
      `${Core.formatCount(stats.pages, "page", "pages")}, ` +
        `${Core.formatCount(stats.words, "word", "words")}, ` +
        `${Core.formatCount(stats.chars, "character", "characters")}`,
    );
    set("diagView", `${state.currentZoom}% zoom, ${settings.theme} theme${state.focusMode ? ", focus mode" : ""}`);
    set("diagTheme", settings.theme);
    set(
      "diagAutosave",
      settings.autosave
        ? state.lastAutosaveAt
          ? `On (last draft saved ${formatTime(state.lastAutosaveAt)})`
          : "On"
        : "Off",
    );
    set("diagDrafts", `${readDrafts().length} draft snapshot${readDrafts().length === 1 ? "" : "s"}`);
    set("diagUserAgent", (typeof navigator !== "undefined" && navigator.userAgent) || "Unavailable");

    const infoPdf = $("infoPdfStatus");
    if (infoPdf) {
      infoPdf.textContent = pdfCapability.available
        ? `PDF export capability: available (${pdfCapability.engine || "ReportLab"} engine)${
            pdfCapability.rtl_shaping ? "" : "; RTL shaping unsupported"
          }.`
        : `PDF export capability: unavailable — ${pdfCapability.reason || "PDF runtime not initialized"}.`;
    }
    const wcTitle = $("wcTitle");
    if (wcTitle) wcTitle.textContent = state.documentTitle || "Untitled";
  }

  function updateWordCountModal() {
    const stats = state.layout.stats;
    const set = (id, value) => {
      const node = $(id);
      if (node) node.textContent = value;
    };
    set("wcPages", String(stats.pages || 0));
    set("wcWords", String(stats.words || 0));
    set("wcChars", String(stats.chars || 0));
    set("wcTitle", state.documentTitle || "Untitled");
  }

  // ------------------------------------------------------------------
  // Layout handling, painting, overlays & caret
  // ------------------------------------------------------------------

  let caretEl = null;
  let overlayMarkNodes = [];
  let caretGlideFrame = 0;
  let caretVisual = null;
  let caretTarget = null;

  function pageCanvases() {
    return qsa("canvas.page", pagesHost);
  }

  function overlayGeometryForPage(pageIndex, layoutSnapshot) {
    const canvas = pageCanvases()[pageIndex];
    const layout = layoutSnapshot || state.layout;
    const page = layout.pages[pageIndex];
    if (!canvas || !page) return null;
    const stageRect = pagesStage.getBoundingClientRect();
    const rect = canvas.getBoundingClientRect();
    return {
      left: rect.left - stageRect.left,
      top: rect.top - stageRect.top,
      width: rect.width,
      height: rect.height,
      pageWidth: Math.max(1, Number(page.width) || 612),
      pageHeight: Math.max(1, Number(page.height) || 792),
    };
  }

  function toOverlayRect(rect, layoutSnapshot) {
    if (!rect || typeof rect !== "object") return null;
    const g = overlayGeometryForPage(rect.pageIndex || 0, layoutSnapshot);
    if (!g) return null;
    const sx = g.width / g.pageWidth;
    const sy = g.height / g.pageHeight;
    return {
      pageIndex: rect.pageIndex || 0,
      x: g.left + (Number(rect.x) || 0) * sx,
      y: g.top + (Number(rect.y) || 0) * sy,
      width: Math.max(0, (Number(rect.width) || 0) * sx),
      height: Math.max(0, (Number(rect.height) || 0) * sy),
    };
  }

  function getActiveFindRects(layoutSnapshot) {
    const layout = layoutSnapshot || state.layout;
    const find = layout.find;
    if (!find || find.count <= 0) return [];
    if (find.currentRects && find.currentRects.length) return find.currentRects;
    if (find.currentRect) return [find.currentRect];
    if (find.rects && find.rects.length) {
      const idx = ((state.findIndex % find.rects.length) + find.rects.length) % find.rects.length;
      return find.rects[idx] ? [find.rects[idx]] : [];
    }
    return [];
  }

  function ensureCaretEl() {
    if (!caretEl) {
      caretEl = makeEl("div", "caret");
      caretEl.hidden = true;
      overlayLayer.appendChild(caretEl);
    }
    if (overlayLayer.lastChild !== caretEl) overlayLayer.appendChild(caretEl);
    return caretEl;
  }

  function updateCaretBlinkClass() {
    if (!caretEl) return;
    const blink = Boolean(settings.animations && settings.caretBlink);
    if (blink) {
      if (!caretEl.classList.contains("blink")) caretEl.classList.add("blink");
    } else {
      caretEl.classList.remove("blink");
    }
  }

  function restartCaretBlink() {
    if (!caretEl) return;
    if (!(settings.animations && settings.caretBlink)) {
      caretEl.classList.remove("blink");
      return;
    }
    caretEl.classList.remove("blink");
    void caretEl.offsetWidth;
    caretEl.classList.add("blink");
  }

  function cancelCaretGlide() {
    if (caretGlideFrame) {
      cancelAnimationFrame(caretGlideFrame);
      caretGlideFrame = 0;
    }
  }

  function stopCaretGlide() {
    cancelCaretGlide();
    if (caretTarget) {
      caretVisual = caretTarget;
      applyCaretVisual(caretTarget);
    }
  }

  function applyCaretVisual(visual) {
    if (!caretEl || !visual) return;
    caretEl.style.transform = `translate3d(${visual.x}px, ${visual.y}px, 0)`;
    caretEl.style.height = `${visual.height}px`;
    caretEl.style.width = `${visual.width}px`;
  }

  function rebuildOverlayMarks(layoutSnapshot, options) {
    const layout = layoutSnapshot || state.layout;
    const animate = Boolean(options && options.animate);
    ensureCaretEl();
    for (const node of overlayMarkNodes) node.remove();
    overlayMarkNodes = [];
    const addMark = (rect, extraClass) => {
      const overlayRect = toOverlayRect(rect, layout);
      if (!overlayRect) return;
      const node = makeEl("div", "selection-rect" + (extraClass ? " " + extraClass : ""));
      node.style.left = `${overlayRect.x}px`;
      node.style.top = `${overlayRect.y}px`;
      node.style.width = `${overlayRect.width}px`;
      node.style.height = `${overlayRect.height}px`;
      overlayLayer.insertBefore(node, caretEl);
      overlayMarkNodes.push(node);
    };
    for (const rect of layout.selectionRects || []) addMark(rect, "");
    for (const rect of getActiveFindRects(layout)) addMark(rect, "find-active-rect");
    positionCaret({ animate }, layout);
  }

  function positionCaret(options, layoutSnapshot) {
    if (!caretEl) return;
    const layout = layoutSnapshot || state.layout;
    if (!layout.caret) {
      caretEl.hidden = true;
      cancelCaretGlide();
      caretVisual = null;
      caretTarget = null;
      return;
    }
    const targetRect = toOverlayRect(layout.caret, layout);
    if (!targetRect) {
      caretEl.hidden = true;
      return;
    }
    caretEl.hidden = false;
    const target = {
      pageIndex: layout.caret.pageIndex || 0,
      x: targetRect.x,
      y: targetRect.y,
      height: Math.max(1, targetRect.height),
      width: 2,
      zoom: state.renderedZoom,
    };
    const prev = caretVisual;
    const moved =
      !prev ||
      Math.abs(prev.x - target.x) > 0.4 ||
      Math.abs(prev.y - target.y) > 0.4 ||
      Math.abs(prev.height - target.height) > 0.4 ||
      prev.pageIndex !== target.pageIndex;
    cancelCaretGlide();
    const canAnimate =
      Boolean(options && options.animate) &&
      settings.animations &&
      settings.caretGlide &&
      !prefersReducedMotion() &&
      prev &&
      prev.pageIndex === target.pageIndex &&
      Math.abs(prev.zoom - target.zoom) < 0.01 &&
      moved &&
      Math.abs(prev.y - target.y) < 1600 &&
      Math.abs(prev.x - target.x) < 1600;
    caretTarget = target;
    if (canAnimate) {
      const from = Object.assign({}, prev);
      const to = target;
      const start = performance.now();
      const duration = 110;
      const step = (now) => {
        const elapsed = Math.max(0, now - start);
        const visual = Core.caretGlideVisual(from, to, elapsed, duration);
        caretVisual = visual;
        applyCaretVisual(visual);
        if (!visual.done) {
          caretGlideFrame = requestAnimationFrame(step);
        } else {
          caretGlideFrame = 0;
          caretVisual = to;
          applyCaretVisual(to);
        }
      };
      caretGlideFrame = requestAnimationFrame(step);
    } else {
      caretVisual = target;
      applyCaretVisual(target);
    }
    if (moved) restartCaretBlink();
    else updateCaretBlinkClass();
  }

  function computeScrollRatio() {
    const max = pagesViewport.scrollHeight - pagesViewport.clientHeight;
    return max > 0 ? pagesViewport.scrollTop / max : 0;
  }

  function restoreScrollRatio(ratio) {
    const max = pagesViewport.scrollHeight - pagesViewport.clientHeight;
    if (max > 0) pagesViewport.scrollTop = Math.max(0, Math.min(max, ratio * max));
  }

  function updateStatsUI() {
    const stats = state.layout.stats;
    if (wordCountEl) wordCountEl.textContent = Core.formatCount(stats.words, "word", "words");
    if (charCountEl) charCountEl.textContent = Core.formatCount(stats.chars, "character", "characters");
    updateCurrentPageLabel();
    updateWordCountModal();
  }

  function updateCurrentPageLabel() {
    const count = pageCanvases().length || state.layout.pageCount || 0;
    if (!count) {
      if (pageInfoEl) pageInfoEl.textContent = "Page 1 of 1";
      return;
    }
    if (pageInfoEl) pageInfoEl.textContent = `Page ${Math.min(count, state.currentPage || 1)} of ${count}`;
  }

  function updateCurrentPage() {
    const canvases = pageCanvases();
    if (!canvases.length) {
      state.currentPage = 1;
      updateCurrentPageLabel();
      return;
    }
    const vpRect = pagesViewport.getBoundingClientRect();
    const probeY = vpRect.top + Math.min(Math.max(vpRect.height * 0.28, 40), 200);
    let current = canvases.length;
    for (let i = 0; i < canvases.length; i += 1) {
      const rect = canvases[i].getBoundingClientRect();
      if (rect.bottom > probeY) {
        current = i + 1;
        break;
      }
    }
    state.currentPage = Math.max(1, Math.min(canvases.length, current));
    updateCurrentPageLabel();
  }

  function scrollRectIntoView(rect) {
    if (!rect) return;
    const canvas = pageCanvases()[rect.pageIndex || 0];
    const page = state.layout.pages[rect.pageIndex || 0];
    if (!canvas || !page) return;
    const canvasRect = canvas.getBoundingClientRect();
    const vpRect = pagesViewport.getBoundingClientRect();
    const sx = canvasRect.width / Math.max(1, Number(page.width) || 1);
    const sy = canvasRect.height / Math.max(1, Number(page.height) || 1);
    const targetTop = canvasRect.top + (Number(rect.y) || 0) * sy;
    const targetBottom = targetTop + Math.max(1, (Number(rect.height) || 12) * sy);
    const targetLeft = canvasRect.left + (Number(rect.x) || 0) * sx;
    const targetRight = targetLeft + Math.max(1, (Number(rect.width) || 2) * sx);
    const margin = 28;
    if (targetTop < vpRect.top + margin) {
      pagesViewport.scrollTop -= vpRect.top + margin - targetTop;
    } else if (targetBottom > vpRect.bottom - margin) {
      pagesViewport.scrollTop += targetBottom - (vpRect.bottom - margin);
    }
    if (targetLeft < vpRect.left + margin) {
      pagesViewport.scrollLeft -= vpRect.left + margin - targetLeft;
    } else if (targetRight > vpRect.right - margin) {
      pagesViewport.scrollLeft += targetRight - (vpRect.right - margin);
    }
  }

  let currentScrollRaf = 0;
  pagesViewport.addEventListener(
    "scroll",
    () => {
      if (currentScrollRaf) return;
      currentScrollRaf = requestAnimationFrame(() => {
        currentScrollRaf = 0;
        updateCurrentPage();
      });
    },
    { passive: true },
  );

  function syncToolbarFromSelection() {
    const raw = state.layoutRaw;
    const styleInfo = raw && raw.selection && raw.selection.style;
    if (!styleInfo) return;
    const char = styleInfo.char;
    if (char) {
      const familySelect = $("fontFamilySelect");
      if (familySelect && typeof char.font === "string" && char.font) {
        setSelectValue(familySelect, char.font);
      }
      const sizeSelect = $("fontSizeSelect");
      const sizeValue = char.font_size_px != null ? char.font_size_px : char.size;
      if (sizeSelect && sizeValue != null && Number.isFinite(Number(sizeValue))) {
        setSelectValue(sizeSelect, String(Math.max(1, Math.round(Number(sizeValue)))));
      }
      const colorInput = $("textColorInput");
      if (colorInput && typeof char.color === "string" && /^#[0-9a-fA-F]{6}$/.test(char.color)) {
        colorInput.value = char.color;
      }
      const flags = [
        ["toggle-bold", char.bold],
        ["toggle-italic", char.italic],
        ["toggle-underline", char.underline],
        ["toggle-strike", char.strike],
        ["toggle-subscript", char.vertical_align === "sub"],
        ["toggle-superscript", char.vertical_align === "super"],
      ];
      for (const [cmd, on] of flags) {
        for (const btn of qsa(`[data-command="${cmd}"]`)) btn.setAttribute("aria-pressed", String(Boolean(on)));
      }
      state.highlightOn = Boolean(char.highlight);
      for (const btn of qsa('[data-command="toggle-highlight"]'))
        btn.setAttribute("aria-pressed", String(Boolean(char.highlight)));
      const highlightInput = $("highlightColorInput");
      if (highlightInput && typeof char.highlight === "string" && /^#[0-9a-fA-F]{6}$/.test(char.highlight)) {
        highlightInput.value = char.highlight;
      }
    }
    const para = styleInfo.paragraph;
    if (para) {
      if (para.align) {
        for (const btn of qsa("[data-align]")) {
          btn.setAttribute("aria-pressed", String(btn.dataset.align === para.align));
        }
      }
      if (para.line_height != null && Number.isFinite(Number(para.line_height))) {
        const value = String(Number(para.line_height));
        for (const select of qsa(".line-spacing-select")) setSelectValue(select, value);
      }
      const spacingSelect = $("paragraphSpacingSelect");
      if (spacingSelect && para.space_before_px != null && Number.isFinite(Number(para.space_before_px))) {
        const spacing = Math.round(Number(para.space_before_px));
        const options = Array.from(spacingSelect.options).map((option) => Number(option.value));
        let nearest = options[0] || 0;
        for (const candidate of options) {
          if (Math.abs(candidate - spacing) < Math.abs(nearest - spacing)) nearest = candidate;
        }
        spacingSelect.value = String(nearest);
      }
      const styleKey = normalizeStyleKey(para.style_name || para.style_id || "");
      if (styleKey) {
        for (const btn of qsa("[data-pkind]")) {
          btn.setAttribute("aria-pressed", String(normalizeStyleKey(btn.dataset.pkind) === styleKey));
        }
      }
    }
  }

  function normalizeStyleKey(value) {
    return String(value || "")
      .toLowerCase()
      .replace(/[\s_\-]+/g, "");
  }

  function setSelectValue(select, value) {
    if (!select || value == null) return;
    const str = String(value);
    if (!Array.from(select.options).some((option) => option.value === str)) {
      const option = document.createElement("option");
      option.value = str;
      option.textContent = str;
      select.appendChild(option);
    }
    select.value = str;
  }

  function handleLayout(rawLayout, options) {
    const hadLayout = Boolean(state.layoutRaw);
    const action = options && options.action ? String(options.action) : "";
    const now = performance.now();
    const rapid = hadLayout && now - state.lastCaretChangeAt < 90;
    if (hadLayout) state.lastCaretChangeAt = now;
    state.glideOnNextPaint = hadLayout && GLIDE_ACTIONS.has(action) && !rapid;
    state.revealCaretOnNextPaint = hadLayout && !(options && options.fromReady) && !GLIDE_ACTIONS.has(action);
    state.layoutRaw = rawLayout && typeof rawLayout === "object" ? rawLayout : { pages: [], stats: {}, find: {} };
    state.layout = Core.normalizeLayout(state.layoutRaw);
    state.layout._normalized = true;

    const caps = state.layout.capabilities || {};
    if (caps.pdf) setPdfCapability(caps.pdf);
    if (Array.isArray(caps.templates)) updateCatalog(caps.templates);
    if (caps.actions) state.capabilities = Object.assign({}, state.capabilities, { actions: caps.actions });
    if (caps.formats) state.capabilities = Object.assign({}, state.capabilities, { formats: caps.formats });
    if (caps.openFormats) state.capabilities = Object.assign({}, state.capabilities, { openFormats: caps.openFormats });

    const info = state.layout.document || {};
    if (info.filename && !state.filename) state.filename = info.filename;
    if (info.title && !state.titleEdited && document.activeElement !== docTitleInput) {
      state.documentTitle = info.title;
      docTitleInput.value = info.title;
      state.lastSentTitle = info.title;
    }
    if (typeof info.canUndo === "boolean") state.canUndo = info.canUndo;
    if (typeof info.canRedo === "boolean") state.canRedo = info.canRedo;
    updateUndoRedoButtons();
    if (typeof info.dirty === "boolean" && info.dirty && !state.dirty) {
      state.dirty = true;
      state.editVersion += 1;
    }
    updateSaveState();

    if (Array.isArray(info.warnings) && info.warnings.length) {
      const key = info.warnings.map((item) => `${item.code || ""}:${item.message || ""}`).join("|");
      if (key !== state.lastWarningKey) {
        state.lastWarningKey = key;
        const first = info.warnings[0];
        setStatus(`Document warning: ${first.message || first.code || "imported content was adjusted"}`, "error");
      }
    } else if (state.lastWarningKey) {
      state.lastWarningKey = "";
    }

    const find = state.layout.find;
    if (find.query && find.query !== state.findQuery) {
      state.findQuery = find.query;
      if (findInput && findInput.value !== find.query) findInput.value = find.query;
    } else if (find.query && !state.findQuery) {
      state.findQuery = find.query;
    }
    state.findCount = find.count;
    if (find.current >= 0) state.findIndex = find.current;
    else if (state.findCount <= 0) state.findIndex = 0;
    else state.findIndex = state.findIndex % state.findCount;
    updateFindUI();
    if (state.findQuery && (!state.layoutRaw.find || !state.layoutRaw.find.query)) {
      state.layoutRaw = Object.assign({}, state.layoutRaw, {
        find: Object.assign({}, state.layoutRaw.find || {}, {
          query: state.findQuery,
          matches: state.findCount,
        }),
      });
    }

    if (!state.findQuery) closeFindIfEmptyQuery();

    if (!hadLayout) {
      state.glideOnNextPaint = false;
      const firstPage = state.layout.pages[0];
      const pageWidth = firstPage ? Number(firstPage.width) || 816 : 816;
      const viewportWidth = pagesViewport.clientWidth || window.innerWidth || 0;
      let available = viewportWidth;
      try {
        const css = getComputedStyle(pagesViewport);
        available -= (parseFloat(css.paddingLeft) || 0) + (parseFloat(css.paddingRight) || 0);
      } catch (_err) {
        available -= 24;
      }
      if (viewportWidth > 0 && available > 80 && available < pageWidth + 16) {
        state.currentZoom = Core.clampZoomPct((available / pageWidth) * 100);
        syncZoomUI();
      }
      state.renderedZoom = state.currentZoom;
    }

    if (action === "find" || action === "find_next" || action === "find_previous") {
      state.pendingFindScroll = true;
    }
    syncToolbarFromSelection();
    cancelZoomAnimation();
    pagesStage.style.transform = "";
    zoomVisualPct = state.currentZoom;

    updateStatsUI();
    paint();
    updateDiagnostics();
    if (state.pendingOperation && !(options && options.fromReady)) {
      const op = state.pendingOperation;
      state.pendingOperation = null;
      if (op.label) setStatus(op.label);
      updateSaveState();
    }
  }

  function paint() {
    if (!state.layoutRaw || !state.layoutRaw.pages) return Promise.resolve();
    const seq = ++state.paintSeq;
    const rawSnapshot = state.layoutRaw;
    const layoutSnapshot = state.layout;
    const zoomSnapshot = state.currentZoom;
    const zoom = zoomSnapshot / 100;
    const scrollRatio = computeScrollRatio();
    const shouldGlide = Boolean(state.glideOnNextPaint);
    state.glideOnNextPaint = false;
    state.painting = true;
    return Renderer.renderLayoutToContainer(pagesHost, rawSnapshot, {
      zoom,
      dpr: window.devicePixelRatio || 1,
      overlays: false,
    })
      .then(() => {
        if (seq !== state.paintSeq) return;
        state.painting = false;
        state.renderedZoom = zoomSnapshot;
        zoomVisualPct = zoomSnapshot;
        if (pagesEmpty) pagesEmpty.hidden = true;
        const canvases = pageCanvases();
        canvases.forEach((canvas, index) => {
          canvas.setAttribute("role", "img");
          canvas.setAttribute("aria-label", `Page ${index + 1} of ${canvases.length}`);
        });
        restoreScrollRatio(scrollRatio);
        rebuildOverlayMarks(layoutSnapshot, { animate: shouldGlide });
        updateStatsUI();
        if (state.revealCaretOnNextPaint && layoutSnapshot.caret) {
          scrollRectIntoView(layoutSnapshot.caret);
          state.revealCaretOnNextPaint = false;
        }
        if (state.pendingFindScroll) {
          state.pendingFindScroll = false;
          const active = getActiveFindRects(layoutSnapshot)[0];
          if (active) scrollRectIntoView(active);
        }
        updateDiagnostics();
      })
      .catch((err) => {
        if (seq !== state.paintSeq) return;
        state.painting = false;
        setStatus(`Render error: ${err && err.message ? err.message : err}`, "error");
      });
  }

  function updateOverlayForContainerResize() {
    if (!state.layoutRaw || !state.layoutRaw.pages) return;
    rebuildOverlayMarks(state.layout, { animate: false });
  }

  // ------------------------------------------------------------------
  // Zoom controls & smooth zoom animation
  // ------------------------------------------------------------------

  let zoomAnim = null;
  let zoomVisualPct = 100;

  function cancelZoomAnimation() {
    if (zoomAnim) {
      cancelAnimationFrame(zoomAnim.raf);
      zoomAnim = null;
    }
  }

  function settleZoomImmediately() {
    if (!zoomAnim) {
      if (pagesStage.style.transform) {
        pagesStage.style.transform = "";
      }
      zoomVisualPct = state.currentZoom;
      return;
    }
    cancelZoomAnimation();
    pagesStage.style.transform = "";
    zoomVisualPct = state.currentZoom;
    if (state.layoutRaw && Math.abs(state.renderedZoom - state.currentZoom) > 0.001) paint();
  }

  function syncZoomUI() {
    const zoom = Core.clampZoomPct(state.currentZoom);
    if (zoomSlider) zoomSlider.value = String(zoom);
    if (zoomLabel) zoomLabel.textContent = `${zoom}%`;
    updateDiagnostics();
  }

  function animateZoomTo(targetPct) {
    if (!state.layoutRaw || !state.layoutRaw.pages) {
      state.renderedZoom = targetPct;
      zoomVisualPct = targetPct;
      return;
    }
    const target = Core.clampZoomPct(targetPct);
    if (Math.abs(state.renderedZoom - target) < 0.01) {
      cancelZoomAnimation();
      pagesStage.style.transform = "";
      zoomVisualPct = state.renderedZoom;
      return;
    }
    const baseRendered = state.renderedZoom;
    const startVisual = zoomAnim ? zoomVisualPct : baseRendered;
    cancelZoomAnimation();
    const startTime = performance.now();
    const duration = 160;
    const anim = { raf: 0 };
    zoomAnim = anim;
    const step = (now) => {
      if (zoomAnim !== anim) return;
      const t = Math.min(1, (now - startTime) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const visual = startVisual + (target - startVisual) * eased;
      zoomVisualPct = visual;
      pagesStage.style.transform = `scale(${visual / baseRendered})`;
      if (t < 1) {
        anim.raf = requestAnimationFrame(step);
      } else {
        zoomAnim = null;
        pagesStage.style.transform = "";
        zoomVisualPct = state.currentZoom;
        if (Math.abs(state.renderedZoom - state.currentZoom) > 0.001) {
          paint();
        }
      }
    };
    anim.raf = requestAnimationFrame(step);
  }

  function setZoomPct(pct, options) {
    const target = Core.clampZoomPct(pct);
    const animate = !(options && options.animate === false);
    const same = target === state.currentZoom;
    state.currentZoom = target;
    syncZoomUI();
    if (!state.layoutRaw || !state.layoutRaw.pages) {
      state.renderedZoom = target;
      zoomVisualPct = target;
      return;
    }
    if (same && state.renderedZoom === target && !zoomAnim) return;
    if (animate && settings.animations && settings.smoothZoom) {
      animateZoomTo(target);
    } else {
      cancelZoomAnimation();
      pagesStage.style.transform = "";
      zoomVisualPct = target;
      if (state.renderedZoom === target && same) return;
      paint();
    }
  }

  function zoomBy(delta) {
    setZoomPct(state.currentZoom + delta);
  }

  function fitWidth() {
    if (!state.layout.pages.length) return;
    const page = state.layout.pages[0];
    const pageWidth = Math.max(1, Number(page.width) || 612);
    let avail = pagesViewport.clientWidth || window.innerWidth || 360;
    try {
      const css = getComputedStyle(pagesViewport);
      avail -= (parseFloat(css.paddingLeft) || 0) + (parseFloat(css.paddingRight) || 0);
    } catch (_err) {
      avail -= 24;
    }
    const target = (Math.max(120, avail) / pageWidth) * 100;
    setZoomPct(target);
    setStatus(`Zoom set to ${Core.clampZoomPct(target)}% to fit page width.`);
  }

  // ------------------------------------------------------------------
  // Worker edit helpers, find, clipboard
  // ------------------------------------------------------------------

  function markDirty(flag) {
    if (flag) {
      state.dirty = true;
      state.editVersion += 1;
    } else {
      state.dirty = false;
    }
    updateSaveState();
    if (flag && settings.autosave) scheduleAutosave();
    updateDiagnostics();
  }

  function modify(action, value, options) {
    return sendEdit(action, value, Object.assign({ dirty: true }, options || {}));
  }

  function updateUndoRedoButtons() {
    for (const btn of qsa('[data-command="undo"]')) {
      if (typeof state.canUndo === "boolean") btn.disabled = !state.canUndo;
      else btn.disabled = false;
    }
    for (const btn of qsa('[data-command="redo"]')) {
      if (typeof state.canRedo === "boolean") btn.disabled = !state.canRedo;
      else btn.disabled = false;
    }
  }

  function clearFindState(options) {
    const opts = options || {};
    state.findQuery = "";
    state.findCount = 0;
    state.findIndex = 0;
    if (findInput && opts.hide) findInput.value = "";
    if (findBar && opts.hide) findBar.hidden = true;
    state.findOpen = false;
    updateFindUI();
    if (opts.notifyWorker && state.workerReady) {
      sendEdit("find", { query: "", case_sensitive: false, whole_word: false, regex: false }, { dirty: false });
    }
  }

  function closeFindIfEmptyQuery() {
    if (!findBar || findBar.hidden) return;
    if (!findInput.value) {
      state.findCount = 0;
      state.findIndex = 0;
      updateFindUI();
    }
  }

  function updateFindUI() {
    if (!findCountEl) return;
    const count = state.findCount;
    if (count > 0) {
      findCountEl.textContent = `${count} match${count === 1 ? "" : "es"} (${state.findIndex + 1} of ${count})`;
    } else {
      findCountEl.textContent = "0 matches";
    }
    if (findInput && findInput.value && count === 0) {
      findInput.setAttribute("aria-invalid", "true");
    } else if (findInput) {
      findInput.removeAttribute("aria-invalid");
    }
  }

  function findOptionsValue(query) {
    return {
      query: String(query || ""),
      case_sensitive: Boolean(findCase && findCase.checked),
      whole_word: Boolean(findWhole && findWhole.checked),
      regex: Boolean(findRegex && findRegex.checked),
    };
  }

  let findDebounceTimer = 0;
  function applyFindQuery(value) {
    state.findQuery = String(value || "");
    state.findIndex = 0;
    if (!state.findQuery) {
      state.findCount = 0;
      updateFindUI();
    }
    sendEdit("find", findOptionsValue(state.findQuery), { dirty: false });
  }

  function openFind(replaceMode) {
    if (!findBar) return;
    state.findOpen = true;
    state.replaceMode = Boolean(replaceMode);
    findBar.hidden = false;
    if (replaceInput) {
      replaceInput.hidden = !state.replaceMode;
    }
    const replaceBtn = $("replaceBtn");
    const replaceAllBtn = $("replaceAllBtn");
    if (replaceBtn) replaceBtn.hidden = !state.replaceMode;
    if (replaceAllBtn) replaceAllBtn.hidden = !state.replaceMode;
    if (findInput) {
      findInput.focus();
      findInput.select();
      if (!findInput.value && state.findQuery) findInput.value = state.findQuery;
    }
    if (replaceInput && state.replaceMode) {
      // Keep focus on the find field first; Tab reaches Replace with.
    }
  }

  function closeFind() {
    if (!findBar || findBar.hidden) return;
    if (findDebounceTimer) {
      clearTimeout(findDebounceTimer);
      findDebounceTimer = 0;
    }
    const hadQuery = Boolean(state.findQuery || (findInput && findInput.value));
    findBar.hidden = true;
    state.findOpen = false;
    state.replaceMode = false;
    state.findQuery = "";
    state.findCount = 0;
    state.findIndex = 0;
    if (findInput) findInput.value = "";
    if (replaceInput) replaceInput.value = "";
    updateFindUI();
    if (hadQuery) sendEdit("find", { query: "" }, { dirty: false });
    if (pagesViewport) pagesViewport.focus({ preventScroll: true });
  }

  function goToFindMatch(direction) {
    if (!findInput.value) {
      findInput.focus();
      return;
    }
    if (state.findCount <= 0) {
      setStatus(`No matches for “${findInput.value}”.`);
      return;
    }
    state.findIndex = (state.findIndex + direction + state.findCount) % state.findCount;
    updateFindUI();
    sendEdit(
      direction > 0 ? "find_next" : "find_previous",
      findOptionsValue(findInput.value),
      { dirty: false },
    );
  }

  function replaceAction(all) {
    const query = findInput ? findInput.value : "";
    if (!query) {
      if (findInput) findInput.focus();
      return;
    }
    if (!findInput) return;
    const replacement = replaceInput ? replaceInput.value : "";
    const payload = {
      query,
      find: query,
      replacement,
      replace: replacement,
      replace_with: replacement,
      all: Boolean(all),
      case_sensitive: Boolean(findCase && findCase.checked),
      whole_word: Boolean(findWhole && findWhole.checked),
      regex: Boolean(findRegex && findRegex.checked),
    };
    sendEdit(all ? "replace_all" : "replace", payload, { dirty: true });
    setStatus(all ? "Replacing all matches" : "Replacing current match");
  }

  async function writeSystemClipboard(text) {
    if (!text) return false;
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_err) {
      /* permission or insecure context; internal fallback stays available */
    }
    return false;
  }

  function selectedText() {
    if (!state.layoutRaw) return "";
    return Core.selectedTextFromLayout(state.layoutRaw, state.layout);
  }

  function hasSelection() {
    if (!state.layout) return false;
    if (state.layout.selectionRects && state.layout.selectionRects.length) return true;
    if (state.layout.selectionRange && state.layout.selectionRange.start !== state.layout.selectionRange.end)
      return true;
    const sel = state.layoutRaw && state.layoutRaw.selection;
    if (sel && typeof sel === "object") {
      if (typeof sel.text === "string" && sel.text) return true;
      if (typeof sel.start === "number" && typeof sel.end === "number" && sel.start !== sel.end) return true;
    }
    return false;
  }

  async function copySelection() {
    const text = selectedText();
    if (text) state.clipboardText = text;
    await writeSystemClipboard(text);
    sendEdit("copy_selection", null, { dirty: false });
    if (text) setStatus("Copied selection");
    else if (hasSelection()) setStatus("Copy requested (browser clipboard text unavailable)");
    else setStatus("Nothing selected to copy");
  }

  async function cutSelection() {
    const text = selectedText();
    if (text) state.clipboardText = text;
    await writeSystemClipboard(text);
    sendEdit("cut_selection", null, { dirty: true });
    if (text) setStatus("Cut selection");
    else if (hasSelection()) setStatus("Cut requested");
    else setStatus("Nothing selected to cut");
  }

  function pasteText(text) {
    if (!text) return;
    state.clipboardText = text;
    const actions = state.capabilities && Array.isArray(state.capabilities.actions) ? state.capabilities.actions : null;
    const action = actions && !actions.includes("paste_text") ? "insert_text" : "paste_text";
    modify(action, text);
    setStatus("Pasted text");
  }

  async function pasteFromClipboard() {
    let text = "";
    try {
      if (navigator.clipboard && typeof navigator.clipboard.readText === "function") {
        text = await navigator.clipboard.readText();
      }
    } catch (_err) {
      text = "";
    }
    if (!text) text = state.clipboardText || "";
    if (!text) {
      setStatus("Clipboard is empty or access was denied. Press Ctrl+V to paste from the browser clipboard.", "error");
      return;
    }
    pasteText(text);
  }

  // ------------------------------------------------------------------
  // Export / save / autosave
  // ------------------------------------------------------------------

  function buildFileName(fmt) {
    const base = sanitizeFileNamePart(stripExtension(state.documentTitle) || "document");
    const extension = fmt === "txt" ? "txt" : fmt;
    return `${base}.${extension}`;
  }

  function downloadBytes(bytes, filename, mime) {
    const blob = new Blob([bytes], { type: mime || "application/octet-stream" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  async function saveExportBytes(fmt, bytes, suggestedName) {
    const filename = suggestedName || buildFileName(fmt);
    const mime = MIME_BY_FMT[fmt] || "application/octet-stream";
    if (typeof window.showSaveFilePicker === "function") {
      try {
        const ext = fmt === "md" ? ".md" : `.${fmt}`;
        const handle = await window.showSaveFilePicker({
          suggestedName: filename,
          types: [{ description: `${fmt.toUpperCase()} document`, accept: { [mime]: [ext] } }],
        });
        const writable = await handle.createWritable();
        await writable.write(bytes);
        await writable.close();
        return { saved: true, name: handle.name || filename, handle };
      } catch (err) {
        if (err && err.name === "AbortError") return { cancelled: true, name: filename };
        /* fall through to a regular download when picker activation fails */
      }
    }
    downloadBytes(bytes, filename, mime);
    return { saved: true, name: filename };
  }

  function pumpExportQueue() {
    if (activeExport || exportQueue.length === 0) return;
    if (!state.workerReady || isDocBusy()) return;
    activeExport = exportQueue.shift();
    activeExport.id = nextRequestId();
    worker.postMessage({ type: "export", fmt: activeExport.fmt, id: activeExport.id, requestId: activeExport.id });
  }

  function requestExport(fmt, intent) {
    const normalized = String(fmt || "").toLowerCase();
    if (!MIME_BY_FMT[normalized]) {
      setStatus(`Unsupported export format: .${normalized}`, "error");
      return;
    }
    if (normalized === "pdf" && !pdfCapability.available) {
      const reason = pdfCapability.reason || "PDF runtime unavailable";
      setStatus(`PDF export unavailable: ${reason}`, "error");
      return;
    }
    const request = { fmt: normalized, intent: intent || "export" };
    if (request.intent === "autosave") request.version = state.editVersion;
    exportQueue.push(request);
    if (!state.workerReady) {
      setStatus("The editor is still loading. Export will start when it is ready.");
    }
    pumpExportQueue();
  }

  async function handleExportResponse(request, bytes) {
    const req = request || { fmt: "docx", intent: "export" };
    if (req.intent === "autosave") {
      const stillWanted = settings.autosave;
      state.autoSaving = false;
      if (!stillWanted) {
        updateSaveState();
        return;
      }
      const stored = storeDraftSnapshot(bytes, {
        name: state.filename || buildFileName("docx"),
        title: state.documentTitle,
      });
      if (stored) {
        state.lastAutosaveAt = Date.now();
        state.autoSavedVersion = req.version != null ? req.version : state.editVersion;
        setStatus("Draft autosaved locally.");
        if (state.editVersion !== state.autoSavedVersion) scheduleAutosave();
      }
      updateSaveState();
      updateDiagnostics();
      return;
    }
    if (req.intent === "save") {
      const result = await saveExportBytes(req.fmt, bytes, buildFileName(req.fmt));
      if (result.cancelled) {
        setStatus("Save cancelled.");
        updateSaveState();
        return;
      }
      state.filename = result.name || buildFileName(req.fmt);
      state.dirty = false;
      state.cleanLabel = "Saved";
      state.autoSavedVersion = state.editVersion;
      updateSaveState();
      setStatus(`Saved ${state.filename}`);
      rememberRecentFile(
        { name: state.filename, size: bytes.length || 0 },
        { access: result.handle ? "file-system" : "save-download", handle: result.handle },
      );
      updateDiagnostics();
      return;
    }
    const result = await saveExportBytes(req.fmt, bytes, buildFileName(req.fmt));
    if (result.cancelled) {
      setStatus(`Export .${req.fmt} cancelled.`);
      return;
    }
    setStatus(`Exported .${req.fmt} (${result.name || buildFileName(req.fmt)})`);
  }

  function scheduleAutosave() {
    if (!settings.autosave) return;
    if (!state.workerReady || !state.layoutRaw) return;
    if (state.autosaveTimer) clearTimeout(state.autosaveTimer);
    const delay = Math.max(300, Number(settings.autosaveDelay) || 1100);
    state.autosaveTimer = setTimeout(() => {
      state.autosaveTimer = 0;
      triggerAutosave();
    }, delay);
  }

  function triggerAutosave() {
    if (!settings.autosave || !state.workerReady || !state.layoutRaw) return;
    if (isDocBusy()) {
      scheduleAutosave();
      return;
    }
    if (!state.dirty && state.autoSavedVersion === state.editVersion && state.lastAutosaveAt) return;
    if (state.autoSaving) return;
    if (activeExport && activeExport.intent === "autosave") return;
    if (exportQueue.some((item) => item.intent === "autosave")) return;
    state.autoSaving = true;
    updateSaveState();
    requestExport("docx", "autosave");
  }

  function saveDocument() {
    if (!state.workerReady) {
      setStatus("The runtime is still starting. Please wait a moment and try again.", "error");
      return;
    }
    setStatus("Preparing .docx for save…");
    requestExport("docx", "save");
  }

  function syncExportUI() {
    for (const btn of qsa('[data-export="pdf"]')) {
      btn.disabled = !pdfCapability.available;
      btn.title = pdfCapability.available
        ? "Export the document as PDF"
        : `PDF export unavailable: ${pdfCapability.reason || "runtime unavailable"}`;
    }
  }

  // ------------------------------------------------------------------
  // Open / New / file input
  // ------------------------------------------------------------------

  function closeOverlaysForDocument() {
    closeContextMenu();
    closeTablePicker();
    closeShapePicker();
  }

  function openLocalFile(file, options) {
    if (!file) return;
    const opts = options || {};
    closeOverlaysForDocument();
    state.titleEdited = false;
    const name = file.name || "document";
    state.filename = name;
    state.documentTitle = stripExtension(name) || name;
    docTitleInput.value = state.documentTitle;
    state.draftId = newDraftId();
    state.lastAutosaveAt = 0;
    state.autoSavedVersion = 0;
    clearFindState({ hide: true, notifyWorker: false });
    closeBackstage();
    setStatus(`Opening ${name}…`);
    state.cleanLabel = "Opened";
    state.dirty = false;
    state.pendingOperation = { label: `Opened ${name}.` };
    rememberRecentFile(file, {
      access: opts.access || "file-input",
      handle: opts.handle,
      recentId: opts.recentId,
    });
    updateSaveState();
    file
      .arrayBuffer()
      .then((buf) => {
        const bytes = new Uint8Array(buf);
        queueDocumentOperation("open", { name, bytes });
      })
      .catch((err) => {
        setStatus(`Could not read ${name}: ${err && err.message ? err.message : err}`, "error");
      });
  }

  async function openPicker() {
    if (hasFileSystemAccess()) {
      try {
        const handles = await window.showOpenFilePicker({ multiple: false });
        if (handles && handles[0]) {
          const file = await handles[0].getFile();
          openLocalFile(file, { access: "file-system", handle: handles[0] });
          return;
        }
      } catch (err) {
        if (err && err.name === "AbortError") return;
        /* fall back to the hidden file input */
      }
    }
    fileInput.value = "";
    fileInput.click();
  }

  function newDocument(templateId) {
    const id = templateId || "blank";
    const tpl = state.catalog.find((item) => item.id === id);
    closeOverlaysForDocument();
    closeBackstage();
    state.titleEdited = false;
    state.documentTitle = "Untitled";
    docTitleInput.value = "Untitled";
    state.filename = "";
    state.draftId = newDraftId();
    state.dirty = false;
    state.cleanLabel = "New document";
    state.lastAutosaveAt = 0;
    state.autoSavedVersion = 0;
    state.pendingOperation = { label: tpl ? `Created ${tpl.title}.` : "Created a new document." };
    clearFindState({ hide: true, notifyWorker: false });
    updateSaveState();
    setStatus(tpl ? `Creating ${tpl.title}…` : "Creating a new document…");
    queueDocumentOperation("new", { template: id });
  }

  // ------------------------------------------------------------------
  // Canvas pointer editing, touch selection, pinch zoom
  // ------------------------------------------------------------------

  function canvasTargetFromClient(clientX, clientY, allowNearest) {
    const canvases = pageCanvases();
    if (!canvases.length || !state.layout.pages.length) return null;
    let chosen = -1;
    let bestDistance = Infinity;
    for (let i = 0; i < canvases.length; i += 1) {
      const rect = canvases[i].getBoundingClientRect();
      if (clientX >= rect.left && clientX <= rect.right && clientY >= rect.top && clientY <= rect.bottom) {
        chosen = i;
        break;
      }
      if (allowNearest) {
        const dx = clientX < rect.left ? rect.left - clientX : clientX > rect.right ? clientX - rect.right : 0;
        const dy = clientY < rect.top ? rect.top - clientY : clientY > rect.bottom ? clientY - rect.bottom : 0;
        const dist = dx + dy;
        if (dist < bestDistance) {
          bestDistance = dist;
          chosen = i;
        }
      }
    }
    if (chosen < 0) return null;
    const canvas = canvases[chosen];
    const page = state.layout.pages[chosen];
    if (!page) return null;
    const rect = canvas.getBoundingClientRect();
    const sx = rect.width / Math.max(1, Number(page.width) || 1);
    const sy = rect.height / Math.max(1, Number(page.height) || 1);
    let x = (clientX - rect.left) / (sx || 1);
    let y = (clientY - rect.top) / (sy || 1);
    x = Math.max(0, Math.min(Number(page.width) || 0, x));
    y = Math.max(0, Math.min(Number(page.height) || 0, y));
    const hit = Core.hitTestLayout(state.layout, chosen, x, y);
    return { pageIndex: chosen, x, y, hit };
  }

  function pointerEditValue(target, extend, collapse) {
    const value = {
      page: target.pageIndex,
      pageIndex: target.pageIndex,
      page_index: target.pageIndex,
      page_number: target.pageIndex + 1,
      pageNumber: target.pageIndex + 1,
      x: target.x,
      y: target.y,
      extend: Boolean(extend),
      shift: Boolean(extend),
      collapse: collapse != null ? Boolean(collapse) : !extend,
    };
    if (target.hit && target.hit.offset != null) {
      value.offset = target.hit.offset;
      value.source_offset = target.hit.offset;
      if (target.hit.blockId) value.block_id = target.hit.blockId;
    }
    return value;
  }

  function sendPointerTarget(target, extend) {
    if (!target) return;
    sendEdit("set_caret_pointer", pointerEditValue(target, extend, !extend), { dirty: false });
  }

  let mouseDrag = null;
  let dragRaf = 0;
  let dragLatestTarget = null;
  let touchPending = null;
  let touchTimer = 0;
  let touchDrag = null;
  let suppressCanvasClickUntil = 0;

  function clearTouchPending() {
    if (touchTimer) {
      clearTimeout(touchTimer);
      touchTimer = 0;
    }
    touchPending = null;
  }

  function finishTouchDrag(pointerId) {
    if (!touchDrag) return;
    if (pointerId != null && touchDrag.pointerId !== pointerId) return;
    try {
      if (pagesViewport.hasPointerCapture && pagesViewport.hasPointerCapture(touchDrag.pointerId)) {
        pagesViewport.releasePointerCapture(touchDrag.pointerId);
      }
    } catch (_err) {
      /* ignore */
    }
    touchDrag = null;
    pagesViewport.classList.remove("touch-selecting");
    pagesViewport.style.touchAction = "";
    suppressCanvasClickUntil = performance.now() + 250;
  }

  pagesViewport.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    if (performance.now() < suppressCanvasClickUntil) return;
    const target = canvasTargetFromClient(event.clientX, event.clientY, false);
    if (!target) return;
    editorInput.focus({ preventScroll: true });
    if (event.pointerType === "touch") {
      clearTouchPending();
      finishTouchDrag();
      touchPending = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        target,
        longPress: false,
      };
      touchTimer = setTimeout(() => {
        touchTimer = 0;
        if (!touchPending) return;
        touchPending.longPress = true;
        touchDrag = { pointerId: touchPending.pointerId, lastTarget: touchPending.target };
        pagesViewport.classList.add("touch-selecting");
        pagesViewport.style.touchAction = "none";
        try {
          pagesViewport.setPointerCapture(touchPending.pointerId);
        } catch (_err) {
          /* ignore */
        }
        sendPointerTarget(touchPending.target, false);
      }, 440);
      return;
    }
    event.preventDefault();
    if (pagesViewport.setPointerCapture) {
      try {
        pagesViewport.setPointerCapture(event.pointerId);
      } catch (_err) {
        /* ignore */
      }
    }
    sendPointerTarget(target, Boolean(event.shiftKey));
    mouseDrag = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      moved: false,
      target,
    };
  });

  pagesViewport.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch") {
      if (touchPending && touchPending.pointerId === event.pointerId && !touchPending.longPress) {
        const dx = event.clientX - touchPending.startX;
        const dy = event.clientY - touchPending.startY;
        if (Math.hypot(dx, dy) > 8) {
          clearTouchPending();
        }
        return;
      }
      if (touchDrag && touchDrag.pointerId === event.pointerId) {
        event.preventDefault();
        const target = canvasTargetFromClient(event.clientX, event.clientY, true);
        if (target) {
          touchDrag.lastTarget = target;
          if (!dragRaf) {
            dragRaf = requestAnimationFrame(() => {
              dragRaf = 0;
              if (touchDrag && touchDrag.lastTarget) sendPointerTarget(touchDrag.lastTarget, true);
            });
          }
        }
      }
      return;
    }
    if (!mouseDrag || mouseDrag.pointerId !== event.pointerId) return;
    if (!(event.buttons & 1)) return;
    const dx = event.clientX - mouseDrag.startX;
    const dy = event.clientY - mouseDrag.startY;
    if (!mouseDrag.moved && Math.hypot(dx, dy) < 3) return;
    mouseDrag.moved = true;
    const target = canvasTargetFromClient(event.clientX, event.clientY, true);
    if (!target) return;
    dragLatestTarget = target;
    if (!dragRaf) {
      dragRaf = requestAnimationFrame(() => {
        dragRaf = 0;
        if (dragLatestTarget) sendPointerTarget(dragLatestTarget, true);
      });
    }
  });

  function handlePointerUp(event) {
    if (event.pointerType === "touch") {
      if (touchPending && touchPending.pointerId === event.pointerId) {
        const pending = touchPending;
        const dx = event.clientX - pending.startX;
        const dy = event.clientY - pending.startY;
        clearTouchPending();
        if (!pending.longPress && Math.hypot(dx, dy) <= 8) {
          sendPointerTarget(pending.target, Boolean(event.shiftKey));
        }
      }
      if (touchDrag && touchDrag.pointerId === event.pointerId) {
        finishTouchDrag(event.pointerId);
      }
      return;
    }
    if (mouseDrag && mouseDrag.pointerId === event.pointerId) {
      mouseDrag = null;
    }
  }

  window.addEventListener("pointerup", handlePointerUp);
  window.addEventListener("pointerup", endPinchPointer);
  window.addEventListener("pointercancel", (event) => {
    if (event.pointerType === "touch") {
      if (touchPending && touchPending.pointerId === event.pointerId) clearTouchPending();
      if (touchDrag && touchDrag.pointerId === event.pointerId) finishTouchDrag(event.pointerId);
      endPinchPointer(event);
    } else if (mouseDrag && mouseDrag.pointerId === event.pointerId) {
      mouseDrag = null;
    }
  });
  window.addEventListener(
    "pointermove",
    (event) => {
      if (event.pointerType !== "touch") return;
      if (!pinch.pointers.has(event.pointerId)) return;
      pinch.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (!pinch.active || pinch.pointers.size < 2) return;
      event.preventDefault();
      const pts = Array.from(pinch.pointers.values());
      const dist = Math.max(1, Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y));
      const target = Core.clampZoomPct((pinch.startZoom * dist) / pinch.startDist);
      pinch.targetZoom = target;
      state.currentZoom = target;
      syncZoomUI();
      pagesStage.style.transform = `scale(${target / Math.max(1, pinch.baseRendered)})`;
    },
    { passive: false },
  );

  // Pinch zoom
  const pinch = {
    pointers: new Map(),
    active: false,
    startDist: 0,
    startZoom: 100,
    targetZoom: 100,
    baseRendered: 100,
  };

  pagesViewport.addEventListener(
    "pointerdown",
    (event) => {
      if (event.pointerType !== "touch") return;
      pinch.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pinch.pointers.size === 2) {
        const pts = Array.from(pinch.pointers.values());
        clearTouchPending();
        finishTouchDrag();
        pinch.active = true;
        pinch.startDist = Math.max(1, Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y));
        pinch.startZoom = state.currentZoom;
        pinch.targetZoom = state.currentZoom;
        pinch.baseRendered = state.renderedZoom;
        cancelZoomAnimation();
      }
    },
    { passive: true },
  );

  pagesViewport.addEventListener(
    "pointermove",
    (event) => {
      if (event.pointerType !== "touch") return;
      if (!pinch.pointers.has(event.pointerId)) return;
      pinch.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (!pinch.active || pinch.pointers.size < 2) return;
      event.preventDefault();
      const pts = Array.from(pinch.pointers.values());
      const dist = Math.max(1, Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y));
      const target = Core.clampZoomPct((pinch.startZoom * dist) / pinch.startDist);
      pinch.targetZoom = target;
      state.currentZoom = target;
      syncZoomUI();
      pagesStage.style.transform = `scale(${target / Math.max(1, pinch.baseRendered)})`;
    },
    { passive: false },
  );

  function endPinchPointer(event) {
    if (event.pointerType !== "touch") return;
    pinch.pointers.delete(event.pointerId);
    if (pinch.active && pinch.pointers.size < 2) {
      pinch.active = false;
      pagesStage.style.transform = "";
      suppressCanvasClickUntil = performance.now() + 350;
      const target = pinch.targetZoom;
      state.currentZoom = target;
      syncZoomUI();
      if (Math.abs(state.renderedZoom - target) > 0.01) paint();
    }
  }

  pagesViewport.addEventListener("pointerup", endPinchPointer);
  pagesViewport.addEventListener("pointercancel", endPinchPointer);

  pagesViewport.addEventListener(
    "wheel",
    (event) => {
      if (!(event.ctrlKey || event.metaKey)) return;
      event.preventDefault();
      const delta = event.deltaY < 0 ? 10 : -10;
      setZoomPct(state.currentZoom + delta, { animate: false });
    },
    { passive: false },
  );

  window.addEventListener("resize", () => {
    if (!state.layoutRaw) return;
    requestAnimationFrame(() => {
      rebuildOverlayMarks();
      updateCurrentPage();
    });
  });

  // ------------------------------------------------------------------
  // Context menu & table picker
  // ------------------------------------------------------------------

  let lastContextFocus = null;

  function closeContextMenu() {
    if (!ctxMenu || ctxMenu.hidden) return;
    ctxMenu.hidden = true;
    if (lastContextFocus && lastContextFocus.isConnected && lastContextFocus !== document.body) {
      try {
        lastContextFocus.focus({ preventScroll: true });
      } catch (_err) {
        /* ignore */
      }
    }
    lastContextFocus = null;
  }

  function openContextMenu(clientX, clientY) {
    closeTablePicker();
    lastContextFocus = document.activeElement;
    ctxMenu.hidden = false;
    const menuRect = ctxMenu.getBoundingClientRect();
    const maxLeft = Math.max(8, window.innerWidth - menuRect.width - 8);
    const maxTop = Math.max(8, window.innerHeight - menuRect.height - 8);
    const left = Math.max(8, Math.min(maxLeft, clientX));
    const top = Math.max(8, Math.min(maxTop, clientY));
    ctxMenu.style.left = `${left}px`;
    ctxMenu.style.top = `${top}px`;
    const first = qs("button:not(:disabled)", ctxMenu);
    if (first) first.focus({ preventScroll: true });
  }

  pagesViewport.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    openContextMenu(event.clientX, event.clientY);
  });

  function buildTableGrid() {
    if (!tableGrid) return;
    tableGrid.replaceChildren();
    for (let r = 1; r <= 6; r += 1) {
      for (let c = 1; c <= 6; c += 1) {
        const cell = makeEl("button", "table-grid-cell");
        cell.type = "button";
        cell.dataset.rows = String(r);
        cell.dataset.cols = String(c);
        cell.setAttribute("aria-label", `Insert ${r} by ${c} table`);
        cell.title = `${r} × ${c} table`;
        tableGrid.appendChild(cell);
      }
    }
  }

  function updateTablePickerHot(rows, cols) {
    if (!tableGrid) return;
    for (const cell of qsa(".table-grid-cell", tableGrid)) {
      const r = Number(cell.dataset.rows);
      const c = Number(cell.dataset.cols);
      cell.classList.toggle("hot", r <= rows && c <= cols);
    }
    if (tablePickerStatus) tablePickerStatus.textContent = `${rows} × ${cols} table`;
  }

  function closeTablePicker() {
    if (!tablePicker || tablePicker.hidden) return;
    tablePicker.hidden = true;
    if (insertTableBtn) {
      insertTableBtn.setAttribute("aria-expanded", "false");
    }
  }

  function openTablePicker() {
    if (!tablePicker || !insertTableBtn) return;
    closeContextMenu();
    buildTableGrid();
    updateTablePickerHot(1, 1);
    tablePicker.hidden = false;
    insertTableBtn.setAttribute("aria-expanded", "true");
    const btnRect = insertTableBtn.getBoundingClientRect();
    const popRect = tablePicker.getBoundingClientRect();
    const left = Math.max(8, Math.min(window.innerWidth - popRect.width - 8, btnRect.left));
    const top = Math.max(8, Math.min(window.innerHeight - popRect.height - 8, btnRect.bottom + 4));
    tablePicker.style.left = `${left}px`;
    tablePicker.style.top = `${top}px`;
    const first = qs(".table-grid-cell", tableGrid);
    if (first) first.focus({ preventScroll: true });
  }

  function collapseSelectionIfNeeded() {
    const sel = state.layoutRaw && state.layoutRaw.selection;
    if (sel && sel.collapsed === false) {
      sendEdit("move_caret", { direction: "right" }, { dirty: false });
    }
  }

  function insertTable(rows, cols) {
    collapseSelectionIfNeeded();
    modify("insert_table", { rows, cols });
    setStatus(`Inserted a ${rows} × ${cols} table.`);
    closeTablePicker();
    pagesViewport.focus({ preventScroll: true });
  }

  function insertImageDataUrl(dataUrl, name) {
    collapseSelectionIfNeeded();
    modify("insert_image", dataUrl);
    setStatus(`Inserted ${name || "image"}`);
  }

  if (tableGrid) {
    tableGrid.addEventListener("mouseover", (event) => {
      const cell = event.target.closest(".table-grid-cell");
      if (!cell) return;
      updateTablePickerHot(Number(cell.dataset.rows), Number(cell.dataset.cols));
    });
    tableGrid.addEventListener("focusin", (event) => {
      const cell = event.target.closest(".table-grid-cell");
      if (!cell) return;
      updateTablePickerHot(Number(cell.dataset.rows), Number(cell.dataset.cols));
    });
    tableGrid.addEventListener("click", (event) => {
      const cell = event.target.closest(".table-grid-cell");
      if (!cell) return;
      insertTable(Number(cell.dataset.rows), Number(cell.dataset.cols));
    });
  }

  // Dismiss menus/popovers on outside pointer input.
  document.addEventListener(
    "pointerdown",
    (event) => {
      const target = event.target;
      if (ctxMenu && !ctxMenu.hidden && !ctxMenu.contains(target)) closeContextMenu();
      if (
        tablePicker &&
        !tablePicker.hidden &&
        !tablePicker.contains(target) &&
        !(insertTableBtn && insertTableBtn.contains(target))
      ) {
        closeTablePicker();
      }
      if (
        shapePicker &&
        !shapePicker.hidden &&
        !shapePicker.contains(target) &&
        !(target.closest && target.closest('[data-command="insert-shape"]'))
      ) {
        closeShapePicker();
      }
    },
    true,
  );

  function closeShapePicker() {
    if (!shapePicker || shapePicker.hidden) return;
    shapePicker.hidden = true;
    if (insertShapeBtn) insertShapeBtn.setAttribute("aria-expanded", "false");
  }

  function openShapePicker(anchor) {
    if (!shapePicker) return;
    closeTablePicker();
    closeContextMenu();
    const btn = anchor || insertShapeBtn;
    shapePicker.hidden = false;
    if (btn && btn.setAttribute) btn.setAttribute("aria-expanded", "true");
    const baseRect = (btn || pagesViewport).getBoundingClientRect();
    const popRect = shapePicker.getBoundingClientRect();
    const left = Math.max(8, Math.min(window.innerWidth - popRect.width - 8, baseRect.left));
    const top = Math.max(8, Math.min(window.innerHeight - popRect.height - 8, baseRect.bottom + 4));
    shapePicker.style.left = `${left}px`;
    shapePicker.style.top = `${top}px`;
    const first = qs(".shape-option", shapePicker);
    if (first) first.focus({ preventScroll: true });
  }

  function toggleShapePicker(anchor) {
    if (!shapePicker) return;
    if (shapePicker.hidden) openShapePicker(anchor);
    else closeShapePicker();
  }

  function showEquationError(message) {
    if (!equationError) return;
    equationError.textContent = message || "";
    equationError.hidden = !message;
  }

  function syncEquationHint() {
    const mode = equationMode ? equationMode.value : "latex";
    const hint = $("equationHint");
    if (hint) {
      hint.textContent =
        mode === "mathml"
          ? "MathML: <math>, <mi>, <mn>, <mo>, <mfrac>, <msup>, <msub>."
          : "LaTeX: \\frac{}{}, ^{}, _{}, \\sqrt{}, \\sum, \\int, \\alpha.";
    }
    if (equationInput) {
      equationInput.placeholder =
        mode === "mathml" ? "<math><mi>x</mi></math>" : "e.g. \\frac{-b \\pm \\sqrt{b^2-4ac}}{2a}";
    }
  }

  function openEquationModal() {
    if (!equationModal) return;
    showEquationError("");
    syncEquationHint();
    openModal(equationModal, { focusSelector: "#equationInput" });
  }

  function submitEquation() {
    if (!equationInput) return;
    const value = equationInput.value.trim();
    const mode = equationMode ? equationMode.value : "latex";
    if (!value) {
      showEquationError("Enter an equation.");
      equationInput.focus();
      return;
    }
    showEquationError("");
    const payload = mode === "mathml" ? { mathml: value } : { latex: value };
    if (insertEquationBtn) insertEquationBtn.disabled = true;
    modify("insert_equation", payload, {
      onSuccess: () => {
        if (insertEquationBtn) insertEquationBtn.disabled = false;
        equationInput.value = "";
        closeModal(equationModal);
        setStatus("Inserted equation.");
      },
      onError: (text) => {
        if (insertEquationBtn) insertEquationBtn.disabled = false;
        showEquationError(text);
        setStatus(text, "error");
      },
    });
  }

  function renderSymbolGrid() {
    if (!symbolGrid) return;
    const category = symbolCategory ? symbolCategory.value : "all";
    const entries = SYMBOL_CATALOG.filter((item) => category === "all" || item.category === category);
    symbolGrid.replaceChildren(
      ...entries.map((item) => {
        const glyph = String.fromCodePoint(item.cp);
        const code = item.cp.toString(16).toUpperCase().padStart(4, "0");
        const btn = makeEl("button", "symbol-btn", glyph);
        btn.type = "button";
        btn.title = `${item.name} (U+${code})`;
        btn.setAttribute("aria-label", `${item.name} U+${code}`);
        btn.addEventListener("click", () => {
          closeModal(symbolModal);
          collapseSelectionIfNeeded();
          modify("insert_symbol", { font: "STIX Two Math", char: code });
          setStatus(`Inserted ${item.name}.`);
          pagesViewport.focus({ preventScroll: true });
        });
        return btn;
      }),
    );
  }

  function openSymbolModal() {
    if (!symbolModal) return;
    renderSymbolGrid();
    openModal(symbolModal, { focusSelector: "#symbolCategory" });
  }

  function showLinkError(message) {
    if (!linkError) return;
    linkError.textContent = message || "";
    linkError.hidden = !message;
  }

  function normalizeLinkUrl(raw) {
    const text = String(raw || "").trim();
    if (!text) return "";
    if (text.startsWith("#") || /^[a-z][a-z0-9+.-]*:/i.test(text)) return text;
    return `https://${text}`;
  }

  function openLinkModal() {
    if (!linkModal) return;
    showLinkError("");
    if (linkUrlInput) linkUrlInput.value = "";
    openModal(linkModal, { focusSelector: "#linkUrlInput" });
  }

  function applyLink() {
    const url = normalizeLinkUrl(linkUrlInput ? linkUrlInput.value : "");
    if (!url) {
      showLinkError("Enter a web address or #heading name.");
      if (linkUrlInput) linkUrlInput.focus();
      return;
    }
    showLinkError("");
    if (applyLinkBtn) applyLinkBtn.disabled = true;
    modify(
      "set_link",
      { url },
      {
        onSuccess: () => {
          if (applyLinkBtn) applyLinkBtn.disabled = false;
          closeModal(linkModal);
          setStatus("Link applied.");
        },
        onError: (text) => {
          if (applyLinkBtn) applyLinkBtn.disabled = false;
          showLinkError(text);
          setStatus(text, "error");
        },
      },
    );
  }

  function removeLink() {
    if (removeLinkBtn) removeLinkBtn.disabled = true;
    modify(
      "set_link",
      { remove: true },
      {
        onSuccess: () => {
          if (removeLinkBtn) removeLinkBtn.disabled = false;
          closeModal(linkModal);
          setStatus("Link removed.");
        },
        onError: (text) => {
          if (removeLinkBtn) removeLinkBtn.disabled = false;
          showLinkError(text);
          setStatus(text, "error");
        },
      },
    );
  }

  function printDocument() {
    if (!state.layoutRaw || !state.layoutRaw.pages || pageCanvases().length === 0) {
      setStatus("Nothing to print yet.", "error");
      return;
    }
    setStatus("Opening the print dialog…");
    setTimeout(() => {
      try {
        window.print();
      } catch (err) {
        setStatus(`Print unavailable: ${err && err.message ? err.message : err}`, "error");
      }
    }, 30);
  }

  if (shapeGrid) {
    shapeGrid.addEventListener("click", (event) => {
      const btn = event.target.closest && event.target.closest("[data-shape-preset]");
      if (!btn) return;
      const preset = btn.dataset.shapePreset;
      const label = btn.textContent.trim().toLowerCase();
      closeShapePicker();
      collapseSelectionIfNeeded();
      modify("insert_shape", { preset });
      setStatus(`Inserted ${label} shape.`);
      pagesViewport.focus({ preventScroll: true });
    });
  }
  if (equationMode) equationMode.addEventListener("change", syncEquationHint);
  if (insertEquationBtn) insertEquationBtn.addEventListener("click", submitEquation);
  if (symbolCategory) symbolCategory.addEventListener("change", renderSymbolGrid);
  if (applyLinkBtn) applyLinkBtn.addEventListener("click", applyLink);
  if (removeLinkBtn) removeLinkBtn.addEventListener("click", removeLink);
  if (linkUrlInput) {
    linkUrlInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        applyLink();
      }
    });
  }

  // ------------------------------------------------------------------
  // Commands
  // ------------------------------------------------------------------

  const COMMANDS = {};

  function registerCommand(name, spec) {
    COMMANDS[name] = Object.assign({ name }, spec);
  }

  function toggleFormatCommand(action, commandName) {
    const buttons = qsa(`[data-command="${commandName}"]`);
    const next = !buttons.every((btn) => btn.getAttribute("aria-pressed") === "true");
    for (const btn of buttons) btn.setAttribute("aria-pressed", String(next));
    modify(action, null);
    setStatus(`${commandName.replace("toggle-", "").replace(/-/g, " ")} ${next ? "on" : "off"}`);
  }

  function setAlign(align) {
    for (const btn of qsa("[data-align]")) {
      btn.setAttribute("aria-pressed", String(btn.dataset.align === align));
    }
    modify("set_align", align);
    setStatus(`Alignment: ${align}`);
  }

  function toggleList(commandName, action, label) {
    const buttons = qsa(`[data-command="${commandName}"]`);
    const next = !buttons.every((btn) => btn.getAttribute("aria-pressed") === "true");
    for (const btn of buttons) btn.setAttribute("aria-pressed", String(next));
    modify(action, null);
    setStatus(`${label} ${next ? "applied" : "removed"}`);
  }

  function toggleHighlight() {
    const turningOn = !state.highlightOn;
    state.highlightOn = turningOn;
    for (const btn of qsa('[data-command="toggle-highlight"]')) {
      btn.setAttribute("aria-pressed", String(turningOn));
    }
    modify("set_highlight", turningOn ? $("highlightColorInput").value || "#fff59d" : null);
    setStatus(turningOn ? "Highlight applied" : "Highlight removed");
  }

  function toggleFocusMode() {
    state.focusMode = !state.focusMode;
    appEl.classList.toggle("focus-mode", state.focusMode);
    for (const btn of qsa('[data-command="toggle-focus"]')) {
      btn.setAttribute("aria-pressed", String(state.focusMode));
    }
    setStatus(state.focusMode ? "Focus mode on. Press Esc to exit." : "Focus mode off.");
    if (state.focusMode) {
      pagesViewport.focus({ preventScroll: true });
    }
    updateDiagnostics();
  }

  async function toggleFullscreen() {
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
        setStatus("Exited fullscreen.");
      } else if (document.documentElement.requestFullscreen) {
        await document.documentElement.requestFullscreen();
        setStatus("Fullscreen enabled. Press Esc to exit.");
      } else {
        setStatus("Fullscreen is not available in this browser.", "error");
      }
    } catch (err) {
      setStatus(`Fullscreen unavailable: ${err && err.message ? err.message : err}`, "error");
    }
  }

  function toggleStatusBar() {
    settings.showStatusBar = !settings.showStatusBar;
    persistSettings();
    applySettings();
    setStatus(settings.showStatusBar ? "Status bar shown." : "Status bar hidden. Enable it in Options > General.");
    if (!settings.showStatusBar) {
      openSettingsModal("general");
    }
  }

  function openCommandPalette() {
    if (!commandModal) return;
    const search = $("commandSearch");
    if (search) search.value = "";
    state.paletteSelected = 0;
    renderCommandPalette();
    openModal(commandModal, { focusSelector: "#commandSearch" });
  }

  function commandPaletteItems() {
    return Object.values(COMMANDS).filter((cmd) => cmd.palette !== false && cmd.label);
  }

  function renderCommandPalette() {
    const search = $("commandSearch");
    const list = $("commandList");
    const empty = $("commandEmpty");
    if (!list) return;
    const query = search ? search.value.trim().toLowerCase() : "";
    const terms = query.split(/\s+/).filter(Boolean);
    const items = commandPaletteItems().filter((cmd) => {
      if (!terms.length) return true;
      const haystack = `${cmd.label} ${cmd.keywords || ""} ${cmd.name}`.toLowerCase();
      return terms.every((term) => haystack.includes(term));
    });
    if (state.paletteSelected >= items.length) state.paletteSelected = Math.max(0, items.length - 1);
    list.replaceChildren(
      ...items.map((cmd, index) => {
        const btn = makeEl("button", "command-item");
        btn.type = "button";
        btn.setAttribute("role", "option");
        btn.setAttribute("aria-selected", String(index === state.paletteSelected));
        btn.dataset.paletteCommand = cmd.name;
        btn.appendChild(makeEl("span", "", cmd.label));
        if (cmd.shortcut) btn.appendChild(makeEl("span", "shortcut", cmd.shortcut));
        btn.addEventListener("click", () => {
          closeModal(commandModal);
          runCommand(cmd.name);
        });
        return btn;
      }),
    );
    if (empty) empty.hidden = items.length > 0;
    return items;
  }

  function movePaletteSelection(delta) {
    const list = $("commandList");
    if (!list) return;
    const items = qsa(".command-item", list);
    if (!items.length) return;
    state.paletteSelected = (state.paletteSelected + delta + items.length) % items.length;
    items.forEach((item, index) => item.setAttribute("aria-selected", String(index === state.paletteSelected)));
    const active = items[state.paletteSelected];
    if (active && active.scrollIntoView) active.scrollIntoView({ block: "nearest" });
  }

  function runPaletteSelected() {
    const items = qsa(".command-item", $("commandList"));
    const active = items[state.paletteSelected];
    if (active && active.dataset.paletteCommand) {
      const name = active.dataset.paletteCommand;
      closeModal(commandModal);
      runCommand(name);
    }
  }

  function runCommand(name) {
    closeContextMenu();
    const spec = COMMANDS[name];
    if (!spec) {
      setStatus(`Command unavailable: ${name}`, "error");
      return;
    }
    if (spec.enabled && !spec.enabled()) return;
    try {
      const result = spec.run();
      if (result && typeof result.catch === "function") {
        result.catch((err) => setStatus(`Command failed: ${err && err.message ? err.message : err}`, "error"));
      }
    } catch (err) {
      setStatus(`Command failed: ${err && err.message ? err.message : err}`, "error");
    }
  }

  registerCommand("new", { label: "New Document", shortcut: "Ctrl+N", run: () => newDocument("blank") });
  registerCommand("open", { label: "Open File…", shortcut: "Ctrl+O", run: () => openPicker() });
  registerCommand("start-screen", { label: "Start Screen / Backstage", run: () => openBackstage("home") });
  registerCommand("close-backstage", { label: "Close Backstage", palette: false, run: () => closeBackstage() });
  registerCommand("save", { label: "Save (.docx)", shortcut: "Ctrl+S", run: () => saveDocument() });
  registerCommand("export-backstage", {
    label: "Export / Save As…",
    run: () => openBackstage("export"),
  });
  registerCommand("print", {
    label: "Print",
    shortcut: "Ctrl+P",
    run: () => printDocument(),
  });
  registerCommand("undo", { label: "Undo", shortcut: "Ctrl+Z", run: () => sendEdit("undo", null, { dirty: true }) });
  registerCommand("redo", { label: "Redo", shortcut: "Ctrl+Y", run: () => sendEdit("redo", null, { dirty: true }) });
  registerCommand("paste", { label: "Paste", shortcut: "Ctrl+V", run: () => pasteFromClipboard() });
  registerCommand("cut", { label: "Cut", shortcut: "Ctrl+X", run: () => cutSelection() });
  registerCommand("copy", { label: "Copy", shortcut: "Ctrl+C", run: () => copySelection() });
  registerCommand("toggle-bold", {
    label: "Bold",
    shortcut: "Ctrl+B",
    run: () => toggleFormatCommand("toggle_bold", "toggle-bold"),
  });
  registerCommand("toggle-italic", {
    label: "Italic",
    shortcut: "Ctrl+I",
    run: () => toggleFormatCommand("toggle_italic", "toggle-italic"),
  });
  registerCommand("toggle-underline", {
    label: "Underline",
    shortcut: "Ctrl+U",
    run: () => toggleFormatCommand("toggle_underline", "toggle-underline"),
  });
  registerCommand("toggle-strike", {
    label: "Strikethrough",
    run: () => toggleFormatCommand("toggle_strike", "toggle-strike"),
  });
  registerCommand("toggle-subscript", {
    label: "Subscript",
    run: () => toggleFormatCommand("toggle_subscript", "toggle-subscript"),
  });
  registerCommand("toggle-superscript", {
    label: "Superscript",
    run: () => toggleFormatCommand("toggle_superscript", "toggle-superscript"),
  });
  registerCommand("toggle-highlight", {
    label: "Highlight",
    run: () => toggleHighlight(),
  });
  registerCommand("toggle-bullet-list", {
    label: "Bulleted List",
    run: () => toggleList("toggle-bullet-list", "toggle_bullet_list", "Bulleted list"),
  });
  registerCommand("toggle-numbered-list", {
    label: "Numbered List",
    run: () => toggleList("toggle-numbered-list", "toggle_numbered_list", "Numbered list"),
  });
  registerCommand("decrease-indent", {
    label: "Decrease Indent",
    run: () => {
      modify("decrease_indent", null);
      setStatus("Decreased indent");
    },
  });
  registerCommand("increase-indent", {
    label: "Increase Indent",
    run: () => {
      modify("increase_indent", null);
      setStatus("Increased indent");
    },
  });
  registerCommand("align-left", { label: "Align Left", run: () => setAlign("left") });
  registerCommand("align-center", { label: "Align Center", run: () => setAlign("center") });
  registerCommand("align-right", { label: "Align Right", run: () => setAlign("right") });
  registerCommand("align-justify", { label: "Justify", run: () => setAlign("justify") });
  registerCommand("find", { label: "Find", shortcut: "Ctrl+F", run: () => openFind(false) });
  registerCommand("replace", { label: "Replace", shortcut: "Ctrl+H", run: () => openFind(true) });
  registerCommand("select-all", {
    label: "Select All",
    shortcut: "Ctrl+A",
    run: () => sendEdit("select_all", null, { dirty: false }),
  });
  registerCommand("insert-page-break", {
    label: "Page Break",
    run: () => {
      modify("insert_page_break", null);
      setStatus("Inserted page break");
    },
  });
  registerCommand("open-table-picker", {
    label: "Insert Table…",
    run: () => {
      if (!tablePicker || tablePicker.hidden) openTablePicker();
      else closeTablePicker();
    },
  });
  registerCommand("insert-picture", {
    label: "Insert Picture…",
    palette: false,
    run: () => {
      imageInput.value = "";
      imageInput.click();
    },
  });
  registerCommand("insert-shape", {
    label: "Insert Shape…",
    run: () => {
      const active = document.activeElement;
      const anchor =
        active && active.matches && active.matches('[data-command="insert-shape"]') ? active : insertShapeBtn;
      toggleShapePicker(anchor);
    },
  });
  registerCommand("insert-text-box", {
    label: "Insert Text Box",
    run: () => {
      collapseSelectionIfNeeded();
      modify("insert_text_box", null);
      setStatus("Inserted text box.");
      pagesViewport.focus({ preventScroll: true });
    },
  });
  registerCommand("insert-equation", {
    label: "Insert Equation…",
    run: () => openEquationModal(),
  });
  registerCommand("insert-symbol", {
    label: "Insert Symbol…",
    run: () => openSymbolModal(),
  });
  registerCommand("insert-link", {
    label: "Insert Link…",
    run: () => openLinkModal(),
  });
  registerCommand("clear-formatting", {
    label: "Clear Formatting",
    run: () => {
      modify("clear_formatting", null);
      setStatus("Cleared character formatting.");
    },
  });
  registerCommand("focus-editor", {
    label: "Focus Document",
    run: () => {
      editorInput.focus({ preventScroll: true });
      setStatus("Editing document");
    },
  });
  registerCommand("word-count", {
    label: "Word Count",
    run: () => {
      updateWordCountModal();
      openModal(wordCountModal);
    },
  });
  registerCommand("toggle-focus", { label: "Focus Mode", run: () => toggleFocusMode() });
  registerCommand("toggle-fullscreen", { label: "Fullscreen", run: () => toggleFullscreen() });
  registerCommand("toggle-statusbar", { label: "Toggle Status Bar", run: () => toggleStatusBar() });
  registerCommand("zoom-in", { label: "Zoom In", shortcut: "Ctrl+=", run: () => zoomBy(10) });
  registerCommand("zoom-out", { label: "Zoom Out", shortcut: "Ctrl+-", run: () => zoomBy(-10) });
  registerCommand("zoom-100", { label: "Zoom 100%", shortcut: "Ctrl+0", run: () => setZoomPct(100) });
  registerCommand("zoom-fit", { label: "Fit Page Width", shortcut: "Ctrl+Shift+F", run: () => fitWidth() });
  registerCommand("open-settings", { label: "Options and Settings", run: () => openSettingsModal("general") });
  registerCommand("open-guide", { label: "User Guide", run: () => openAboutModal("guide") });
  registerCommand("open-shortcuts", { label: "Keyboard Shortcuts", run: () => openAboutModal("shortcuts") });
  registerCommand("open-commands", { label: "Command Palette", shortcut: "Ctrl+K", run: () => openCommandPalette() });
  registerCommand("open-about", { label: "About SolidWriting", run: () => openAboutModal("about") });
  registerCommand("open-licenses", { label: "Licenses and Notices", run: () => openAboutModal("licenses") });
  registerCommand("open-diagnostics", { label: "Runtime Diagnostics", run: () => openAboutModal("diagnostics") });

  // ------------------------------------------------------------------
  // Keyboard & editor input
  // ------------------------------------------------------------------

  let composing = false;

  function consumeEditorInput() {
    if (!editorInput) return;
    const text = editorInput.value;
    if (!text) return;
    editorInput.value = "";
    if (/[\r\n]/.test(text)) {
      const parts = text.split(/\r\n|\r|\n/);
      parts.forEach((part, index) => {
        if (index > 0) sendEdit("insert_paragraph", null, { dirty: true });
        if (part) sendEdit("insert_text", part, { dirty: true });
      });
      return;
    }
    modify("insert_text", text);
  }

  editorInput.addEventListener("compositionstart", () => {
    composing = true;
  });
  editorInput.addEventListener("compositionend", () => {
    composing = false;
    consumeEditorInput();
  });
  editorInput.addEventListener("input", () => {
    if (composing) return;
    consumeEditorInput();
  });
  editorInput.addEventListener("paste", (event) => {
    event.preventDefault();
    if (!event.clipboardData) return;
    const html = event.clipboardData.getData("text/html");
    const text = event.clipboardData.getData("text/plain");
    if (text) state.clipboardText = text;
    if (html) {
      modify("paste_html", html);
      setStatus("Pasted formatted content");
    } else if (text) {
      pasteText(text);
    }
  });
  editorInput.addEventListener("blur", () => {
    composing = false;
  });

  function isTextEntryTarget(target) {
    if (!target || !target.closest) return false;
    return Boolean(target.closest('input, textarea, select, [contenteditable="true"]'));
  }

  function handleGlobalShortcut(event) {
    const mod = event.ctrlKey || event.metaKey;
    const key = (event.key || "").toLowerCase();
    const target = event.target;
    const inFormField = isTextEntryTarget(target);
    const inEditor = target === editorInput;
    if (mod) {
      if (key === "s") {
        event.preventDefault();
        saveDocument();
        return true;
      }
      if (key === "o") {
        event.preventDefault();
        openPicker();
        return true;
      }
      if (key === "n") {
        event.preventDefault();
        newDocument("blank");
        return true;
      }
      if (key === "f" && event.shiftKey) {
        event.preventDefault();
        fitWidth();
        return true;
      }
      if (key === "f") {
        event.preventDefault();
        openFind(false);
        return true;
      }
      if (key === "h") {
        event.preventDefault();
        openFind(true);
        return true;
      }
      if (key === "k") {
        event.preventDefault();
        openCommandPalette();
        return true;
      }
      if (key === "p") {
        event.preventDefault();
        printDocument();
        return true;
      }
      if (key === "=" || key === "+") {
        event.preventDefault();
        zoomBy(10);
        return true;
      }
      if (key === "-" || key === "_") {
        event.preventDefault();
        zoomBy(-10);
        return true;
      }
      if (key === "0") {
        event.preventDefault();
        setZoomPct(100);
        return true;
      }
      if (inFormField && !inEditor) return false;
      if (key === "z") {
        event.preventDefault();
        if (event.shiftKey) sendEdit("redo", null, { dirty: true });
        else sendEdit("undo", null, { dirty: true });
        return true;
      }
      if (key === "y") {
        event.preventDefault();
        sendEdit("redo", null, { dirty: true });
        return true;
      }
      if (key === "a") {
        event.preventDefault();
        sendEdit("select_all", null, { dirty: false });
        return true;
      }
      if (key === "c") {
        event.preventDefault();
        copySelection();
        return true;
      }
      if (key === "x") {
        event.preventDefault();
        cutSelection();
        return true;
      }
      if (key === "v") {
        if (inEditor) return false;
        event.preventDefault();
        pasteFromClipboard();
        return true;
      }
      if (key === "b") {
        event.preventDefault();
        runCommand("toggle-bold");
        return true;
      }
      if (key === "i") {
        event.preventDefault();
        runCommand("toggle-italic");
        return true;
      }
      if (key === "u") {
        event.preventDefault();
        runCommand("toggle-underline");
        return true;
      }
      return false;
    }
    if (!mod && event.key === "F3") {
      event.preventDefault();
      if (findBar.hidden) openFind(false);
      else goToFindMatch(event.shiftKey ? -1 : 1);
      return true;
    }
    return false;
  }

  function moveCaretByKey(event) {
    const key = event.key;
    const ctrl = event.ctrlKey || event.metaKey;
    let direction = "";
    if (key === "ArrowLeft") direction = "left";
    else if (key === "ArrowRight") direction = "right";
    else if (key === "ArrowUp") direction = "up";
    else if (key === "ArrowDown") direction = "down";
    else if (key === "Home") direction = ctrl ? "doc_start" : "home";
    else if (key === "End") direction = ctrl ? "doc_end" : "end";
    else if (key === "PageUp") direction = "page_up";
    else if (key === "PageDown") direction = "page_down";
    if (!direction) return false;
    event.preventDefault();
    const byWord = ctrl && (direction === "left" || direction === "right");
    sendEdit(
      "move_caret",
      {
        direction,
        extend: Boolean(event.shiftKey),
        shift: Boolean(event.shiftKey),
        by_word: byWord,
        word: byWord,
      },
      { dirty: false },
    );
    return true;
  }

  function handleEditorKey(event, fromEditorInput) {
    if (event.isComposing || composing) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === "Enter") {
      event.preventDefault();
      modify(event.shiftKey ? "insert_line_break" : "insert_paragraph", null);
      return;
    }
    if (event.key === "Backspace") {
      event.preventDefault();
      modify("delete_backward", null);
      return;
    }
    if (event.key === "Delete") {
      event.preventDefault();
      modify("delete_forward", null);
      return;
    }
    if (
      event.key === "ArrowLeft" ||
      event.key === "ArrowRight" ||
      event.key === "ArrowUp" ||
      event.key === "ArrowDown" ||
      event.key === "Home" ||
      event.key === "End" ||
      event.key === "PageUp" ||
      event.key === "PageDown"
    ) {
      moveCaretByKey(event);
      return;
    }
    if (event.key === "Tab") return;
    if (event.key.length === 1) {
      if (fromEditorInput) return; // native input event inserts the character
      if (event.key === " " || event.key.length === 1) {
        event.preventDefault();
        modify("insert_text", event.key);
      }
    }
  }

  function onDocumentKeydown(event) {
    if (modalStack.length > 0) {
      const top = modalStack[modalStack.length - 1].backdrop;
      if (event.key === "Escape") {
        event.preventDefault();
        closeTopModal();
        return;
      }
      trapFocus(top, event);
      return;
    }
    if (startModal && !startModal.hidden) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeBackstage();
        return;
      }
      trapFocus(startModal, event);
      if (event.ctrlKey || event.metaKey) {
        const key = (event.key || "").toLowerCase();
        if (key === "k") {
          event.preventDefault();
          openCommandPalette();
          return;
        }
      }
      return;
    }
    if (event.key === "Escape") {
      if (ctxMenu && !ctxMenu.hidden) {
        event.preventDefault();
        closeContextMenu();
        return;
      }
      if (tablePicker && !tablePicker.hidden) {
        event.preventDefault();
        closeTablePicker();
        if (insertTableBtn) insertTableBtn.focus({ preventScroll: true });
        return;
      }
      if (shapePicker && !shapePicker.hidden) {
        event.preventDefault();
        closeShapePicker();
        if (insertShapeBtn) insertShapeBtn.focus({ preventScroll: true });
        return;
      }
      if (state.focusMode) {
        event.preventDefault();
        toggleFocusMode();
        return;
      }
      if (findBar && !findBar.hidden && !isTextEntryTarget(event.target)) {
        event.preventDefault();
        closeFind();
        return;
      }
    }
    if (event.key === "Tab") return;
    if (handleGlobalShortcut(event)) return;
    if (event.isComposing || composing) return;
    const target = event.target;
    if (target === editorInput) {
      handleEditorKey(event, true);
      return;
    }
    if (isTextEntryTarget(target)) {
      if (event.key === "Escape" && findBar && !findBar.hidden) {
        closeFind();
      }
      return;
    }
    if (target && target.closest && target.closest("button, a, [role='menuitem']")) {
      if (event.key === "Enter" || event.key === " ") return;
    }
    if (findBar && !findBar.hidden && (event.key === "Enter" || event.key === "F3")) {
      event.preventDefault();
      goToFindMatch(event.shiftKey ? -1 : 1);
      return;
    }
    if (ctxMenu && !ctxMenu.hidden) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        const items = qsa("button:not(:disabled)", ctxMenu);
        const idx = items.indexOf(document.activeElement);
        const next = (idx + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        if (items[next]) items[next].focus();
        event.preventDefault();
        return;
      }
    }
    handleEditorKey(event, false);
  }

  document.addEventListener("keydown", onDocumentKeydown);

  // ------------------------------------------------------------------
  // Ribbon tabs, dialog tabs, tabs keyboard navigation
  // ------------------------------------------------------------------

  function selectRibbonTab(name) {
    state.currentTab = name;
    for (const btn of qsa(".ribbon-top [data-tab]")) {
      const selected = btn.dataset.tab === name;
      btn.setAttribute("aria-selected", String(selected));
      btn.tabIndex = selected ? 0 : -1;
    }
    for (const panel of qsa(".ribbon-panel")) {
      panel.hidden = panel.dataset.panel !== name;
    }
  }

  function handleRibbonKeydown(event) {
    const tabs = qsa(".ribbon-top [data-tab]").filter(isVisibleElement);
    if (!tabs.length) return;
    const currentIndex = tabs.indexOf(document.activeElement);
    let nextIndex = -1;
    if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % tabs.length;
    else if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") nextIndex = 0;
    else if (event.key === "End") nextIndex = tabs.length - 1;
    if (nextIndex < 0) return;
    event.preventDefault();
    const next = tabs[nextIndex];
    next.focus();
    selectRibbonTab(next.dataset.tab);
  }

  document.addEventListener("click", (event) => {
    const tab = event.target.closest && event.target.closest(".ribbon-top [data-tab]");
    if (tab) selectRibbonTab(tab.dataset.tab);
  });
  const ribbonTop = qs(".ribbon-top");
  if (ribbonTop) ribbonTop.addEventListener("keydown", handleRibbonKeydown);

  const settingsModalEl = qs(".modal", settingsModal);
  const aboutModalEl = qs(".modal", aboutModal);
  if (settingsModal) {
    settingsModal.addEventListener("click", (event) => {
      if (event.target === settingsModal) closeModal(settingsModal);
      const tab = event.target.closest && event.target.closest("[data-settings-tab]");
      if (tab) selectSettingsTab(tab.dataset.settingsTab);
      if (event.target.closest && event.target.closest("[data-close-dialog]")) closeModal(settingsModal);
    });
    if (settingsModalEl) {
      settingsModalEl.addEventListener("keydown", (event) => {
        if (event.key === "ArrowLeft" || event.key === "ArrowRight" || event.key === "Home" || event.key === "End") {
          if (event.target.closest && event.target.closest("[data-settings-tab]")) {
            event.preventDefault();
            handleTablistKeydown(event, "[data-settings-tab]", selectSettingsTab);
          }
        }
      });
    }
  }
  if (aboutModal) {
    aboutModal.addEventListener("click", (event) => {
      if (event.target === aboutModal) closeModal(aboutModal);
      const tab = event.target.closest && event.target.closest("[data-about-tab]");
      if (tab) selectAboutTab(tab.dataset.aboutTab);
      if (event.target.closest && event.target.closest("[data-close-dialog]")) closeModal(aboutModal);
    });
    if (aboutModalEl) {
      aboutModalEl.addEventListener("keydown", (event) => {
        if (event.key === "ArrowLeft" || event.key === "ArrowRight" || event.key === "Home" || event.key === "End") {
          if (event.target.closest && event.target.closest("[data-about-tab]")) {
            handleTablistKeydown(event, "[data-about-tab]", selectAboutTab);
          }
        }
      });
    }
  }
  if (commandModal) {
    commandModal.addEventListener("click", (event) => {
      if (event.target === commandModal) closeModal(commandModal);
      if (event.target.closest && event.target.closest("[data-close-dialog]")) closeModal(commandModal);
    });
  }
  if (wordCountModal) {
    wordCountModal.addEventListener("click", (event) => {
      if (event.target === wordCountModal) closeModal(wordCountModal);
      if (event.target.closest && event.target.closest("[data-close-dialog]")) closeModal(wordCountModal);
    });
  }

  // Modal backdrops close on click (handled by each modal's click listener);
  // Escape and the header close buttons also dismiss them.

  // Settings controls
  const settingInputs = {
    settingShowStatusBar: "showStatusBar",
    settingCaretBlink: "caretBlink",
    settingCaretGlide: "caretGlide",
    settingAutosave: "autosave",
    settingAnimations: "animations",
    settingSmoothZoom: "smoothZoom",
  };
  for (const [id, key] of Object.entries(settingInputs)) {
    const input = $(id);
    if (!input) continue;
    input.addEventListener("change", () => {
      settings[key] = input.checked;
      persistSettings();
      applySettings();
      if (key === "autosave") {
        if (settings.autosave && state.dirty) scheduleAutosave();
        setStatus(settings.autosave ? "Local autosave enabled." : "Local autosave disabled.");
      }
    });
  }
  const backstageAutosave = $("backstageAutosave");
  if (backstageAutosave) {
    backstageAutosave.addEventListener("change", () => {
      settings.autosave = backstageAutosave.checked;
      persistSettings();
      applySettings();
      if (settings.autosave && state.dirty) scheduleAutosave();
      setStatus(settings.autosave ? "Autosave drafts enabled." : "Autosave drafts disabled.");
    });
  }
  if (settingAutosaveDelay) {
    settingAutosaveDelay.addEventListener("change", () => {
      const delay = Number(settingAutosaveDelay.value);
      settings.autosaveDelay = Number.isFinite(delay) ? Math.max(300, Math.min(10000, delay)) : 1100;
      persistSettings();
      applySettings();
      if (settings.autosave && state.dirty) scheduleAutosave();
      setStatus(`Autosave delay: ${(settings.autosaveDelay / 1000).toFixed(1)} seconds.`);
    });
  }
  if (settingsSearch) {
    settingsSearch.addEventListener("input", filterSettings);
  }
  for (const btn of qsa("[data-theme-set]")) {
    btn.addEventListener("click", () => applyTheme(btn.dataset.themeSet));
  }
  for (const btn of qsa("[data-density]")) {
    btn.addEventListener("click", () => {
      settings.ribbonDensity = btn.dataset.density === "compact" ? "compact" : "comfortable";
      persistSettings();
      applySettings();
    });
  }
  const resetSettingsBtn = $("resetSettingsBtn");
  if (resetSettingsBtn) {
    resetSettingsBtn.addEventListener("click", () => {
      settings = Settings.resetSettings();
      persistSettings();
      applySettings();
      renderDraftLists();
      setStatus("Settings reset to defaults.");
    });
  }
  const settingsShortcutsBtn = $("settingsShortcutsBtn");
  if (settingsShortcutsBtn) {
    settingsShortcutsBtn.addEventListener("click", () => {
      closeModal(settingsModal);
      openAboutModal("shortcuts");
    });
  }

  // Backstage interactions
  document.addEventListener("click", (event) => {
    const backstageBtn = event.target.closest && event.target.closest("[data-backstage]");
    if (backstageBtn) {
      const page = backstageBtn.dataset.backstage;
      if (page === "options") {
        openSettingsModal("general");
      } else {
        switchBackstagePage(page);
      }
      return;
    }
    const templateCard = event.target.closest && event.target.closest("[data-template]");
    if (templateCard) {
      newDocument(templateCard.dataset.template);
    }
  });

  const homeTemplateSearch = $("homeTemplateSearch");
  if (homeTemplateSearch) homeTemplateSearch.addEventListener("input", renderHomeTemplates);
  const newTemplateSearch = $("newTemplateSearch");
  if (newTemplateSearch) newTemplateSearch.addEventListener("input", renderNewTemplates);
  const allTemplatesBtn = $("allTemplatesBtn");
  if (allTemplatesBtn) {
    allTemplatesBtn.addEventListener("click", () => {
      if (newTemplateSearch && homeTemplateSearch) newTemplateSearch.value = homeTemplateSearch.value;
      renderNewTemplates();
      switchBackstagePage("new");
      if (newTemplateSearch) newTemplateSearch.focus();
    });
  }
  const clearNewTemplateSearch = $("clearNewTemplateSearch");
  if (clearNewTemplateSearch) {
    clearNewTemplateSearch.addEventListener("click", () => {
      if (newTemplateSearch) newTemplateSearch.value = "";
      renderNewTemplates();
      if (newTemplateSearch) newTemplateSearch.focus();
    });
  }

  // Generic command buttons & export buttons
  document.addEventListener("click", (event) => {
    const exportBtn = event.target.closest && event.target.closest("[data-export]");
    if (exportBtn) {
      if (exportBtn.disabled) return;
      const fmt = exportBtn.dataset.export;
      if (fmt === "pdf" && !pdfCapability.available) {
        setStatus(`PDF export unavailable: ${pdfCapability.reason || "runtime unavailable"}`, "error");
        return;
      }
      if (startModal && !startModal.hidden) closeBackstage();
      requestExport(fmt, "export");
      return;
    }
    const cmdBtn = event.target.closest && event.target.closest("[data-command]");
    if (cmdBtn) {
      if (cmdBtn.disabled) return;
      runCommand(cmdBtn.dataset.command);
    }
  });

  // Ribbon formatting inputs
  const fontFamilySelect = $("fontFamilySelect");
  if (fontFamilySelect) {
    fontFamilySelect.addEventListener("change", () => {
      modify("set_font_family", fontFamilySelect.value);
      setStatus(`Font family: ${fontFamilySelect.value}`);
    });
  }
  const fontSizeSelect = $("fontSizeSelect");
  if (fontSizeSelect) {
    fontSizeSelect.addEventListener("change", () => {
      const size = Number(fontSizeSelect.value);
      if (Number.isFinite(size)) {
        modify("set_font_size", size);
        setStatus(`Font size: ${size}`);
      }
    });
  }
  const textColorInput = $("textColorInput");
  if (textColorInput) {
    textColorInput.addEventListener("change", () => {
      modify("set_text_color", textColorInput.value);
      setStatus(`Text color: ${textColorInput.value}`);
    });
  }
  const highlightColorInput = $("highlightColorInput");
  if (highlightColorInput) {
    highlightColorInput.addEventListener("change", () => {
      state.highlightOn = true;
      for (const btn of qsa('[data-command="toggle-highlight"]')) btn.setAttribute("aria-pressed", "true");
      modify("set_highlight", highlightColorInput.value);
      setStatus(`Highlight color: ${highlightColorInput.value}`);
    });
  }
  for (const select of qsa(".line-spacing-select")) {
    select.addEventListener("change", () => {
      const value = Number(select.value);
      for (const other of qsa(".line-spacing-select")) other.value = select.value;
      modify("set_line_spacing", value);
      setStatus(`Line spacing: ${select.value}`);
    });
  }
  if (paragraphSpacingSelect) {
    paragraphSpacingSelect.addEventListener("change", () => {
      const px = Number(paragraphSpacingSelect.value);
      if (Number.isFinite(px)) {
        modify("set_paragraph_spacing", { before: px, after: px });
        setStatus(`Paragraph spacing: ${px} pt`);
      }
    });
  }
  for (const btn of qsa("[data-pkind]")) {
    btn.addEventListener("click", () => {
      for (const other of qsa("[data-pkind]")) {
        other.setAttribute("aria-pressed", String(other === btn));
      }
      modify("set_paragraph_style", btn.dataset.pkind);
      setStatus(`Style: ${btn.dataset.pkind}`);
    });
  }

  // Title input
  if (docTitleInput) {
    docTitleInput.addEventListener("input", () => {
      state.titleEdited = true;
      state.documentTitle = docTitleInput.value || "Untitled";
      markDirty(true);
      updateDiagnostics();
    });
    docTitleInput.addEventListener("blur", () => {
      if (!docTitleInput.value.trim()) {
        docTitleInput.value = "Untitled";
        state.documentTitle = "Untitled";
      }
      state.titleEdited = false;
      const finalTitle = docTitleInput.value.trim() || "Untitled";
      if (state.workerReady && finalTitle !== state.lastSentTitle) {
        state.lastSentTitle = finalTitle;
        sendEdit("set_title", finalTitle, { dirty: true });
      }
    });
    docTitleInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") docTitleInput.blur();
    });
  }

  // File / image inputs
  fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    fileInput.value = "";
    if (file) openLocalFile(file, { access: "file-input" });
  });
  imageInput.addEventListener("change", () => {
    const file = imageInput.files && imageInput.files[0];
    imageInput.value = "";
    if (!file) return;
    if (!/^image\//.test(file.type || "")) {
      setStatus("Please choose an image file (PNG, JPEG, GIF, WebP, BMP or SVG).", "error");
      return;
    }
    if (file.size > 4000000) {
      setStatus("That image is larger than 4 MB and cannot be inserted in the web edition.", "error");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = String(reader.result || "");
      if (!dataUrl.startsWith("data:image/")) {
        setStatus("Could not read the selected image.", "error");
        return;
      }
      insertImageDataUrl(dataUrl, file.name);
    };
    reader.onerror = () => setStatus("Could not read the selected image.", "error");
    reader.readAsDataURL(file);
  });

  // Drag and drop
  pagesViewport.addEventListener("dragenter", (event) => {
    event.preventDefault();
    pagesViewport.classList.add("dragover");
    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
  });
  pagesViewport.addEventListener("dragover", (event) => {
    event.preventDefault();
    pagesViewport.classList.add("dragover");
    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
  });
  pagesViewport.addEventListener("dragleave", (event) => {
    if (!pagesViewport.contains(event.relatedTarget)) pagesViewport.classList.remove("dragover");
  });
  pagesViewport.addEventListener("drop", (event) => {
    event.preventDefault();
    pagesViewport.classList.remove("dragover");
    const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
    if (file) openLocalFile(file, { access: "file-drop" });
  });
  window.addEventListener("dragover", (event) => {
    if (event.dataTransfer && Array.from(event.dataTransfer.types || []).includes("Files")) {
      event.preventDefault();
    }
  });
  window.addEventListener("drop", (event) => {
    if (pagesViewport.contains(event.target)) return;
    event.preventDefault();
    pagesViewport.classList.remove("dragover");
    const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
    if (file) openLocalFile(file, { access: "file-drop" });
  });

  // Find bar
  if (findInput) {
    findInput.addEventListener("input", () => {
      state.findQuery = findInput.value;
      state.findIndex = 0;
      if (findDebounceTimer) clearTimeout(findDebounceTimer);
      if (!findInput.value) {
        applyFindQuery("");
        return;
      }
      findDebounceTimer = setTimeout(() => {
        findDebounceTimer = 0;
        applyFindQuery(findInput.value);
      }, 90);
    });
    findInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        if (findDebounceTimer) {
          clearTimeout(findDebounceTimer);
          findDebounceTimer = 0;
          applyFindQuery(findInput.value);
        }
        goToFindMatch(event.shiftKey ? -1 : 1);
      }
    });
  }
  for (const checkbox of [findCase, findWhole, findRegex]) {
    if (!checkbox) continue;
    checkbox.addEventListener("change", () => {
      if (findInput && findInput.value.trim()) applyFindQuery(findInput.value);
    });
  }
  const findNextBtn = $("findNextBtn");
  if (findNextBtn) findNextBtn.addEventListener("click", () => goToFindMatch(1));
  const findPrevBtn = $("findPrevBtn");
  if (findPrevBtn) findPrevBtn.addEventListener("click", () => goToFindMatch(-1));
  const closeFindBtn = $("closeFindBtn");
  if (closeFindBtn) closeFindBtn.addEventListener("click", closeFind);
  const replaceBtn = $("replaceBtn");
  if (replaceBtn) replaceBtn.addEventListener("click", () => replaceAction(false));
  const replaceAllBtn = $("replaceAllBtn");
  if (replaceAllBtn) replaceAllBtn.addEventListener("click", () => replaceAction(true));

  // Zoom slider & buttons
  if (zoomSlider) {
    zoomSlider.addEventListener("input", () => {
      setZoomPct(Number(zoomSlider.value), { animate: true });
    });
  }

  // Command palette input & keyboard
  const commandSearch = $("commandSearch");
  if (commandSearch) {
    commandSearch.addEventListener("input", () => {
      state.paletteSelected = 0;
      renderCommandPalette();
    });
    commandSearch.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        event.stopPropagation();
        movePaletteSelection(1);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        event.stopPropagation();
        movePaletteSelection(-1);
      } else if (event.key === "Enter") {
        event.preventDefault();
        event.stopPropagation();
        runPaletteSelected();
      }
    });
  }
  const commandListEl = $("commandList");
  if (commandListEl) {
    commandListEl.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        event.stopPropagation();
        movePaletteSelection(event.key === "ArrowDown" ? 1 : -1);
      } else if (event.key === "Enter") {
        const active = event.target.closest && event.target.closest(".command-item");
        if (active) {
          event.preventDefault();
          event.stopPropagation();
          active.click();
        }
      }
    });
  }

  // ------------------------------------------------------------------
  // Init
  // ------------------------------------------------------------------

  function registerServiceWorker() {
    if (
      typeof navigator === "undefined" ||
      !("serviceWorker" in navigator) ||
      typeof window === "undefined" ||
      !window.location
    ) {
      return;
    }
    const isSecure =
      window.location.protocol === "https:" ||
      window.location.hostname === "localhost" ||
      window.location.hostname === "127.0.0.1";
    if (!isSecure) return;
    navigator.serviceWorker
      .register("./sw.js", { scope: "./" })
      .then((registration) => {
        state.swRegistered = true;
        if (registration && typeof registration.addEventListener === "function") {
          registration.addEventListener("updatefound", () => {
            setStatus("Offline app update available. Reload to apply.");
          });
        }
      })
      .catch(() => {
        state.swRegistered = false;
      });
  }

  function init() {
    docTitleInput.value = state.documentTitle;
    state.cleanLabel = "Starting runtime…";
    applySettings();
    selectRibbonTab("home");
    renderHomeTemplates();
    renderNewTemplates();
    renderDraftLists();
    syncZoomUI();
    updateFindUI();
    updateSaveState();
    setPdfCapability({ available: false, reason: "Initializing Pyodide runtime..." });
    updateStatsUI();
    updateDiagnostics();
    registerServiceWorker();
    setStatus("Initializing Pyodide runtime…");
    if (docTitleInput) docTitleInput.value = state.documentTitle;
  }

  init();

  // Expose a small inspection/test surface for browser smoke checks.
  window.SolidWritingApp = {
    state,
    settings: () => settings,
    commands: COMMANDS,
    runCommand,
    openBackstage,
    closeBackstage,
    openSettingsModal,
    openAboutModal,
    openCommandPalette,
    setZoomPct,
    fitWidth,
    requestExport,
    saveDocument,
    openLocalFile,
    newDocument,
    readDrafts,
    applyTheme,
  };
})();
