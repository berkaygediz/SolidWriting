/* SolidWriting Web - Pyodide module Web Worker running the pure-Python SolidWriting core.
 *
 * Decision A25/A42: latest stable Pyodide 314.0.8 (CPython 3.14.2),
 * micropip, its package dependencies, and the PDF runtime wheels are self-hosted
 * on the same origin. The release staging script (packaging/web/stage_pyodide.py)
 * verifies pinned SHA-256 hashes, writes asset-manifest.json, and embeds that
 * manifest's own SHA-256 below. At boot the worker verifies the manifest and
 * every asset it fetches before executing or installing it.
 *
 * Pyodide 314.0.8 rejects classic Web Workers upstream ("Classic web workers are
 * not supported") and loads its WASM module with dynamic import(), so the shell
 * creates this file as a module Worker. Dynamic import has no SRI attribute;
 * pyodide.mjs/pyodide.asm.mjs are preflight-verified against the pinned manifest
 * and loaded from the same origin under CSP (no CDN is ever requested).
 *
 * Protocol messages:
 *   open {name, bytes, password?}      -> layout | password_required
 *   new {template}                     -> layout
 *   edit {action, value}               -> layout (copy/cut include clipboard)
 *   replace {all?, query, replace}     -> layout
 *   export {fmt, password?}            -> export {bytes, metadata?}
 *   templates                          -> templates {templates}
 *   capabilities                       -> capabilities
 *   metadata / styles                  -> metadata / styles
 *   copy / cut / paste / paste_text / paste_html (edit aliases) -> layout
 */
const PYODIDE_BASE = "./vendor/pyodide/";
const ASSET_MANIFEST_PATH = "./asset-manifest.json";
const ASSET_MANIFEST_SHA256 = "__ASSET_MANIFEST_SHA256__";
const EXPECTED_PYODIDE_VERSION = "314.0.8";
const EXPECTED_WHEEL_BASENAME = "solidwriting_web-2.2.0-py3-none-any.whl";

let pyodide = null;
let booted = false;
let messageChain = Promise.resolve();
let pdfCapability = { available: false, reason: "PDF runtime not initialized" };
const pendingMessages = [];

function requestIdOf(msg) {
  return msg && msg.id !== undefined ? msg.id : msg ? msg.requestId : undefined;
}

function cleanError(err) {
  const text = String(err && err.message ? err.message : err);
  const lines = text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  return lines.length ? lines[lines.length - 1] : text;
}

function resolveSiteUrl(relativePath) {
  return new URL(relativePath, self.location.href).href;
}

async function sha256Hex(bytes) {
  if (!globalThis.crypto || !globalThis.crypto.subtle) {
    throw new Error("Web Crypto SHA-256 is unavailable; serve SolidWriting Web over HTTPS or localhost.");
  }
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const view = new Uint8Array(digest);
  let out = "";
  for (let i = 0; i < view.length; i += 1) out += view[i].toString(16).padStart(2, "0");
  return out;
}

async function fetchBytes(relativePath) {
  const response = await fetch(resolveSiteUrl(relativePath), { credentials: "same-origin" });
  if (!response.ok) {
    throw new Error(`Failed to fetch ${relativePath}: HTTP ${response.status}`);
  }
  return new Uint8Array(await response.arrayBuffer());
}

async function fetchVerified(relativePath, manifest) {
  const entry = manifest.files && manifest.files[relativePath];
  if (!entry || !/^[0-9a-f]{64}$/.test(entry.sha256 || "")) {
    throw new Error(`Asset manifest has no valid hash for ${relativePath}`);
  }
  const bytes = await fetchBytes(relativePath);
  if (typeof entry.size === "number" && bytes.byteLength !== entry.size) {
    throw new Error(`Asset size mismatch for ${relativePath}`);
  }
  const actual = await sha256Hex(bytes);
  if (actual !== entry.sha256) {
    throw new Error(`Asset SHA-256 mismatch for ${relativePath}`);
  }
  return bytes;
}

async function loadManifest() {
  if (!/^[0-9a-f]{64}$/.test(ASSET_MANIFEST_SHA256)) {
    throw new Error("Asset manifest pin was not injected. Stage the site with packaging/web/stage_pyodide.py.");
  }
  const manifestBytes = await fetchBytes(ASSET_MANIFEST_PATH);
  const actual = await sha256Hex(manifestBytes);
  if (actual !== ASSET_MANIFEST_SHA256) {
    throw new Error("Asset manifest integrity check failed (SHA-256 mismatch).");
  }
  const manifest = JSON.parse(new TextDecoder("utf-8").decode(manifestBytes));
  if (!manifest.files || !manifest.wheel || !manifest.pyodide || !manifest.pyodide.base) {
    throw new Error("Asset manifest is missing required fields.");
  }
  if (manifest.pyodide.version !== EXPECTED_PYODIDE_VERSION) {
    throw new Error(
      `Asset manifest Pyodide version mismatch: expected ${EXPECTED_PYODIDE_VERSION}, ` +
        `got ${manifest.pyodide.version}`,
    );
  }
  return manifest;
}

function wheelBaseName(relativePath) {
  const parts = String(relativePath).split("/");
  return parts[parts.length - 1];
}

async function installEmfsWheels(wheelBytesByPath) {
  const lines = ["import micropip"];
  for (const [relativePath, bytes] of Object.entries(wheelBytesByPath)) {
    const base = wheelBaseName(relativePath);
    const fsPath = `/tmp/${base}`;
    pyodide.FS.writeFile(fsPath, bytes);
    // deps=False: all runtime dependencies are staged and installed explicitly
    // from the same origin; this avoids any package-index network access and
    // handles reportlab 5.1.3's Pillow>=13 metadata vs Pyodide's Pillow 12.2.0
    // wasm build (API-compatible for SolidWriting's PDF path, smoke-verified).
    lines.push(`await micropip.install("emfs://${fsPath}", deps=False)`);
  }
  await pyodide.runPythonAsync(lines.join("\n"));
}

function bytesToBase64(bytes) {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    const slice = bytes.subarray(i, i + chunk);
    binary += String.fromCharCode.apply(null, slice);
  }
  return btoa(binary);
}

function toUint8Array(value) {
  if (value instanceof Uint8Array) return value;
  if (value instanceof ArrayBuffer) return new Uint8Array(value);
  if (ArrayBuffer.isView(value)) return new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
  return null;
}

function decodeBase64ToBytes(text) {
  const binary = atob(String(text));
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) out[i] = binary.charCodeAt(i);
  return out;
}

function normalizeEditValue(action, value, extraBytes) {
  if (action !== "insert_image") return value;
  let out = value;
  if (typeof out === "string") return out;
  const obj =
    out && typeof out === "object" && !(out instanceof Uint8Array) && !(out instanceof ArrayBuffer) ? { ...out } : {};
  let bytes = toUint8Array(extraBytes);
  if (!bytes) bytes = toUint8Array(out);
  if (!bytes && obj.bytes !== undefined) bytes = toUint8Array(obj.bytes);
  if (bytes && !obj.data_url && !obj.base64 && !obj.b64) {
    obj.base64 = bytesToBase64(bytes);
  }
  delete obj.bytes;
  return obj;
}

function publicMessage(extra, requestId) {
  if (requestId !== undefined && requestId !== null) {
    return { ...extra, requestId };
  }
  return extra;
}

function postStructuredError(err, context) {
  const ctx = context || {};
  self.postMessage(
    publicMessage(
      {
        type: "error",
        message: cleanError(err),
        action: ctx.action || null,
        stage: ctx.stage || "worker",
      },
      ctx.requestId,
    ),
  );
}

function parseJson(text) {
  return JSON.parse(text);
}

async function handleEditMessage(msg) {
  const action = String(msg.action || "");
  const requestId = requestIdOf(msg);
  let rawValue = msg.value !== undefined ? msg.value : msg.data !== undefined ? msg.data : msg.payload;
  if (rawValue === undefined && action === "insert_image") {
    rawValue = msg;
  }
  if (
    rawValue === undefined &&
    (action === "paste" || action === "paste_clipboard") &&
    (msg.html !== undefined || msg.text !== undefined || msg.token !== undefined)
  ) {
    rawValue = { html: msg.html, text: msg.text, token: msg.token, internal: msg.internal };
  }
  if (action === "copy" || action === "copy_selection") {
    const clipboard = parseJson(pyodide.runPython("copy_selection()"));
    const layout = parseJson(pyodide.runPython("get_layout_json()"));
    self.postMessage(publicMessage({ type: "layout", layout, clipboard, action }, requestId));
    return;
  }
  if (action === "cut" || action === "cut_selection") {
    const clipboard = parseJson(pyodide.runPython("cut_selection()"));
    const layout = parseJson(pyodide.runPython("get_layout_json()"));
    self.postMessage(publicMessage({ type: "layout", layout, clipboard, action }, requestId));
    return;
  }
  const value = normalizeEditValue(action, rawValue, msg.bytes);
  pyodide.globals.set("_edit_action", action);
  pyodide.globals.set("_edit_val_json", JSON.stringify(value === undefined ? null : value));
  const layout = parseJson(pyodide.runPython("apply_edit_json(_edit_action, _edit_val_json)"));
  self.postMessage(publicMessage({ type: "layout", layout, action }, requestId));
}

async function boot() {
  try {
    const manifest = await loadManifest();
    if (manifest.pyodide.base !== "vendor/pyodide/") {
      throw new Error("Asset manifest Pyodide base must be vendor/pyodide/.");
    }
    const pyodideBase = manifest.pyodide.base;
    const wheelPath = manifest.wheel;
    if (wheelBaseName(wheelPath) !== EXPECTED_WHEEL_BASENAME) {
      throw new Error("Asset manifest wheel does not match the pinned SolidWriting version.");
    }
    const pdfWheelPaths = Array.isArray(manifest.pdf_wheels) ? manifest.pdf_wheels : [];
    const bridgeBytes = await fetchVerified("bridge.py", manifest);
    const wheelBytes = await fetchVerified(wheelPath, manifest);
    const pdfWheelBytes = {};
    for (const rel of pdfWheelPaths) {
      pdfWheelBytes[rel] = await fetchVerified(rel, manifest);
    }
    // Preflight every self-hosted Pyodide core/package asset before loading it.
    for (const rel of Object.keys(manifest.files)) {
      if (rel === "bridge.py" || rel === wheelPath) continue;
      if (rel.startsWith(pyodideBase)) {
        if (!(rel in pdfWheelBytes)) await fetchVerified(rel, manifest);
      }
    }
    const pyodideModule = await import(resolveSiteUrl(pyodideBase + "pyodide.mjs"));
    if (typeof pyodideModule.loadPyodide !== "function") {
      throw new Error("Pyodide loader did not initialize from self-hosted assets.");
    }
    const baseUrl = resolveSiteUrl(pyodideBase);
    pyodide = await pyodideModule.loadPyodide({
      indexURL: baseUrl,
      packageBaseUrl: baseUrl,
      lockFileURL: resolveSiteUrl(pyodideBase + "pyodide-lock.json"),
    });
    await pyodide.loadPackage("micropip");
    await installEmfsWheels({ [wheelPath]: wheelBytes });
    pyodide.runPython(new TextDecoder("utf-8").decode(bridgeBytes));

    let pdfInstallError = "";
    try {
      // Pillow is a Pyodide-compiled wasm package from the pinned lock/index.
      await pyodide.loadPackage("pillow");
      await installEmfsWheels(pdfWheelBytes);
    } catch (err) {
      pdfInstallError = cleanError(err);
    }
    try {
      const supportJson = pyodide.runPython("pdf_support()");
      const support = JSON.parse(supportJson);
      pdfCapability = {
        available: Boolean(support.available) && !pdfInstallError,
        engine: support.engine || "solidwriting.formats.pdf",
        rtl_shaping: Boolean(support.rtl_shaping),
        reason: pdfInstallError || support.reason || "",
      };
    } catch (err) {
      pdfCapability = {
        available: false,
        reason: pdfInstallError || cleanError(err),
      };
    }

    const layoutJson = pyodide.runPython("get_layout_json()");
    let capabilities = { pdf: pdfCapability };
    let templates = [];
    try {
      const caps = parseJson(pyodide.runPython("capabilities_json()"));
      capabilities = { ...caps, pdf: pdfCapability };
    } catch (err) {
      capabilities = { pdf: pdfCapability, error: cleanError(err) };
    }
    try {
      templates = parseJson(pyodide.runPython("templates_json()")).templates || [];
    } catch (err) {
      templates = [];
    }
    self.postMessage({
      type: "ready",
      layout: parseJson(layoutJson),
      capabilities,
      templates,
    });
    booted = true;
    for (const pending of pendingMessages.splice(0)) {
      messageChain = messageChain.then(() => handleMessage(pending));
    }
  } catch (err) {
    booted = true;
    pendingMessages.length = 0;
    self.postMessage({ type: "error", message: "Worker boot failed: " + cleanError(err), stage: "boot" });
  }
}

async function handleMessage(msg) {
  if (!msg || typeof msg.type !== "string") return;
  const requestId = requestIdOf(msg);
  try {
    if (msg.type === "open") {
      const name = String(msg.name || "document");
      let bytes = toUint8Array(msg.bytes);
      if (!bytes && typeof msg.bytes === "string") {
        try {
          bytes = decodeBase64ToBytes(msg.bytes);
        } catch (err) {
          throw new Error("open bytes must be a Uint8Array or valid base64 text");
        }
      }
      if (!bytes) bytes = new Uint8Array(0);
      pyodide.globals.set("_in_name", name);
      pyodide.globals.set("_in_bytes", bytes);
      pyodide.globals.set("_in_password", typeof msg.password === "string" ? msg.password : null);
      try {
        const layout = parseJson(
          pyodide.runPython("open_bytes(_in_name, bytes(_in_bytes), _in_password)"),
        );
        self.postMessage(
          publicMessage({ type: "layout", layout, filename: name, metadata: layout.metadata || null }, requestId),
        );
      } catch (err) {
        const detail = cleanError(err);
        const match = /WebPasswordRequiredError:\s*(PASSWORD_REQUIRED|INVALID_PASSWORD):\s*(.*)$/.exec(
          detail,
        );
        if (match) {
          self.postMessage(
            publicMessage(
              {
                type: "password_required",
                name,
                retry: match[1] === "INVALID_PASSWORD",
                message: match[2] || "Document is password-protected.",
              },
              requestId,
            ),
          );
          return;
        }
        throw err;
      }
    } else if (msg.type === "new") {
      const template = String(msg.template || msg.name || "blank");
      pyodide.globals.set("_tpl_name", template);
      const layout = parseJson(pyodide.runPython("new_document(_tpl_name)"));
      self.postMessage(
        publicMessage({ type: "layout", layout, filename: "Untitled", metadata: layout.metadata || null }, requestId),
      );
    } else if (msg.type === "edit") {
      await handleEditMessage(msg);
    } else if (msg.type === "replace") {
      const action = msg.all || msg.replaceAll ? "replace_all" : "replace";
      const value =
        msg.value !== undefined
          ? msg.value
          : {
              query: msg.query !== undefined ? msg.query : msg.find,
              replace: msg.replace !== undefined ? msg.replace : msg.replacement,
              case_sensitive: msg.case_sensitive,
              whole_word: msg.whole_word,
              regex: msg.regex,
            };
      await handleEditMessage({ ...msg, type: "edit", action, value });
    } else if (
      [
        "copy",
        "copy_selection",
        "cut",
        "cut_selection",
        "paste",
        "paste_text",
        "paste_html",
        "paste_clipboard",
      ].includes(msg.type)
    ) {
      const action = msg.type === "paste" && msg.action ? String(msg.action) : msg.type;
      await handleEditMessage({ ...msg, type: "edit", action: action === "paste" ? "paste" : action });
    } else if (msg.type === "clipboard") {
      const action = String(msg.action || msg.op || "copy");
      await handleEditMessage({
        ...msg,
        type: "edit",
        action,
      });
    } else if (msg.type === "edit_image" || msg.type === "insert_image") {
      await handleEditMessage({
        ...msg,
        type: "edit",
        action: "insert_image",
        value: msg.value !== undefined ? msg.value : msg,
      });
    } else if (msg.type === "templates" || msg.type === "get_templates") {
      const parsed = parseJson(pyodide.runPython("templates_json()"));
      self.postMessage(
        publicMessage({ type: "templates", templates: parsed.templates || [], catalog: parsed }, requestId),
      );
    } else if (msg.type === "capabilities" || msg.type === "get_capabilities") {
      const caps = parseJson(pyodide.runPython("capabilities_json()"));
      caps.pdf = pdfCapability;
      self.postMessage(publicMessage({ type: "capabilities", capabilities: caps }, requestId));
    } else if (msg.type === "metadata" || msg.type === "get_metadata") {
      const metadata = parseJson(pyodide.runPython("get_metadata_json()"));
      self.postMessage(publicMessage({ type: "metadata", metadata }, requestId));
    } else if (msg.type === "styles" || msg.type === "get_styles") {
      const metadata = parseJson(pyodide.runPython("get_metadata_json()"));
      self.postMessage(publicMessage({ type: "styles", styles: metadata.styles || [], metadata }, requestId));
    } else if (msg.type === "export") {
      const fmt = String(msg.fmt || msg.format || "");
      try {
        pyodide.globals.set("_out_fmt", fmt);
        pyodide.globals.set(
          "_out_password",
          typeof msg.password === "string" && msg.password.length > 0 ? msg.password : null,
        );
        const outProxy = pyodide.runPython("export_bytes(_out_fmt, _out_password)");
        let bytes;
        try {
          const converted = outProxy.toJs({ create_proxies: false });
          bytes = converted instanceof Uint8Array ? converted : new Uint8Array(converted);
        } finally {
          if (outProxy && typeof outProxy.destroy === "function") outProxy.destroy();
        }
        let metadata = null;
        try {
          metadata = parseJson(pyodide.runPython("get_metadata_json()"));
        } catch (err) {
          metadata = null;
        }
        self.postMessage(publicMessage({ type: "export", fmt, bytes, metadata }, requestId));
      } catch (err) {
        self.postMessage(publicMessage({ type: "export-error", fmt, message: cleanError(err) }, requestId));
      }
    }
  } catch (err) {
    postStructuredError(err, {
      action: msg.action ? String(msg.action) : msg.type,
      stage: msg.type || "message",
      requestId,
    });
  }
}

self.onmessage = (ev) => {
  if (!booted) {
    pendingMessages.push(ev.data);
    return;
  }
  messageChain = messageChain.then(() => handleMessage(ev.data));
};

boot();
