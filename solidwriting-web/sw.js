/* SolidWriting Web - Verified offline-first PWA Service Worker.
 *
 * The release staging script (packaging/web/stage_pyodide.py) injects the
 * SHA-256 digest of asset-manifest.json below. During install, the Service
 * Worker verifies asset-manifest.json and every precached same-origin asset
 * against its pinned SHA-256 hash before storing it in Cache Storage.
 * Cross-origin requests are never intercepted or cached.
 */
const ASSET_MANIFEST_PATH = "./asset-manifest.json";
const ASSET_MANIFEST_SHA256 = "__ASSET_MANIFEST_SHA256__";
const CACHE_PREFIX = "solidwriting-web-";
const CACHE_NAME =
  /^[0-9a-f]{64}$/.test(ASSET_MANIFEST_SHA256)
    ? `${CACHE_PREFIX}v1-${ASSET_MANIFEST_SHA256.slice(0, 12)}`
    : `${CACHE_PREFIX}dev`;

function resolveSiteUrl(relativePath) {
  return new URL(relativePath, self.location.href).href;
}

async function sha256Hex(bytes) {
  if (!globalThis.crypto || !globalThis.crypto.subtle) {
    throw new Error("Web Crypto SHA-256 is unavailable in Service Worker.");
  }
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const view = new Uint8Array(digest);
  let out = "";
  for (let i = 0; i < view.length; i += 1) {
    out += view[i].toString(16).padStart(2, "0");
  }
  return out;
}

async function fetchVerifiedBytes(relativePath, expectedSha256, expectedSize) {
  const url = resolveSiteUrl(relativePath);
  const response = await fetch(url, { credentials: "same-origin", cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Precache fetch failed for ${relativePath}: HTTP ${response.status}`);
  }
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (typeof expectedSize === "number" && bytes.byteLength !== expectedSize) {
    throw new Error(`Precache size mismatch for ${relativePath}`);
  }
  if (expectedSha256) {
    const actual = await sha256Hex(bytes);
    if (actual !== expectedSha256) {
      throw new Error(`Precache SHA-256 mismatch for ${relativePath}`);
    }
  }
  const headers = new Headers(response.headers);
  return {
    url,
    bytes,
    response: new Response(bytes, {
      status: response.status,
      statusText: response.statusText,
      headers,
    }),
  };
}

async function precacheVerifiedSite() {
  if (!/^[0-9a-f]{64}$/.test(ASSET_MANIFEST_SHA256)) {
    return;
  }
  const manifestRes = await fetchVerifiedBytes(ASSET_MANIFEST_PATH, ASSET_MANIFEST_SHA256);
  const manifest = JSON.parse(new TextDecoder("utf-8").decode(manifestRes.bytes));
  if (!manifest || !manifest.files || typeof manifest.files !== "object") {
    throw new Error("Invalid asset manifest in Service Worker.");
  }

  const cache = await caches.open(CACHE_NAME);
  await cache.put(manifestRes.url, manifestRes.response);

  for (const [rel, entry] of Object.entries(manifest.files)) {
    if (!entry || !/^[0-9a-f]{64}$/.test(entry.sha256 || "")) {
      throw new Error(`Asset manifest missing valid SHA-256 for ${rel}`);
    }
    const fetched = await fetchVerifiedBytes(`./${rel}`, entry.sha256, entry.size);
    await cache.put(fetched.url, fetched.response);
    if (rel === "index.html") {
      await cache.put(resolveSiteUrl("./"), fetched.response.clone());
    }
  }

  const workerFetched = await fetchVerifiedBytes("./worker.js", null);
  await cache.put(workerFetched.url, workerFetched.response);
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    precacheVerifiedSite().then(() => {
      if (typeof self.skipWaiting === "function") return self.skipWaiting();
      return undefined;
    }),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME)
            .map((key) => caches.delete(key)),
        ),
      )
      .then(() => {
        if (self.clients && typeof self.clients.claim === "function") {
          return self.clients.claim();
        }
        return undefined;
      }),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (!request || request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  event.respondWith(
    caches.open(CACHE_NAME).then(async (cache) => {
      const cached = await cache.match(request, { ignoreSearch: false });
      if (cached) return cached;
      try {
        return await fetch(request);
      } catch (err) {
        if (request.mode === "navigate") {
          const fallback =
            (await cache.match(resolveSiteUrl("./index.html"))) ||
            (await cache.match(resolveSiteUrl("./")));
          if (fallback) return fallback;
        }
        throw err;
      }
    }),
  );
});
