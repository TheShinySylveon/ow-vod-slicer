// API client for the FastAPI backend.
//
// In the Tauri app, JSON requests go through the Rust `api_request` command
// (avoids CORS / mixed-origin issues with tauri://localhost). File uploads
// and media URLs talk to http://127.0.0.1:<port>/api directly. In a plain
// browser (vite dev), everything uses relative /api via the dev proxy.
import axios from "axios";

const PART_UPLOAD_CONCURRENCY = 3;

export const isTauri = () => !!window.__TAURI__;

// ── Tauri bridge ─────────────────────────────────────────────────────────

let cachedInvoke = null;
async function getInvoke() {
  if (cachedInvoke) return cachedInvoke;
  if (window.__TAURI__?.core?.invoke) {
    cachedInvoke = (...args) => window.__TAURI__.core.invoke(...args);
    return cachedInvoke;
  }
  return null;
}

async function tauriRequest(method, path, body) {
  const invoke = await getInvoke();
  if (!invoke) throw new Error("Tauri invoke not available");
  const serialized = body ? JSON.stringify(body) : undefined;
  try {
    const data = await invoke("api_request", { method, path, body: serialized });
    return { data, status: 200 };
  } catch (raw) {
    let parsed;
    try {
      parsed = JSON.parse(raw);
    } catch {
      parsed = { detail: raw };
    }
    const err = new Error(parsed.detail || raw);
    err.status = parsed.status || 500;
    err.data = parsed;
    throw err;
  }
}

function initialBaseURL() {
  if (!isTauri()) return "/api";
  const port = window.__BACKEND_PORT__ || localStorage.getItem("backend_port") || "8000";
  return `http://127.0.0.1:${port}/api`;
}

const api = axios.create({ baseURL: initialBaseURL(), timeout: 30000 });

export function setBackendPort(port) {
  api.defaults.baseURL = `http://127.0.0.1:${port}/api`;
  localStorage.setItem("backend_port", String(port));
  window.__BACKEND_PORT__ = port;
}

// Route JSON calls through Tauri when available; uploads stay on axios.
api._get = api.get;
api._post = api.post;
api._put = api.put;
api._delete = api.delete;
api.get = async (url, config) => (isTauri() ? tauriRequest("GET", "/api" + url) : api._get(url, config));
api.post = async (url, data, config) => {
  if (config?._isUpload || data instanceof FormData) return api._post(url, data, config);
  return isTauri() ? tauriRequest("POST", "/api" + url, data) : api._post(url, data, config);
};
api.put = async (url, data, config) =>
  isTauri() ? tauriRequest("PUT", "/api" + url, data) : api._put(url, data, config);
api.delete = async (url, config) =>
  isTauri() ? tauriRequest("DELETE", "/api" + url) : api._delete(url, config);

api.interceptors.response.use(
  (res) => res,
  (error) => {
    const message =
      error.response?.data?.detail ||
      error.response?.data?.message ||
      error.response?.data?.error ||
      error.message ||
      "An error occurred";
    console.error("[API Error]", error.config?.url, message);
    const err = new Error(message);
    err.status = error.response?.status;
    err.data = error.response?.data;
    return Promise.reject(err);
  },
);

export default api;

// ── Uploads ──────────────────────────────────────────────────────────────

function uploadPart(url, blob, partNumber) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url, true);
    xhr._partLoaded = 0;
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) xhr._partLoaded = e.loaded;
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve((xhr.getResponseHeader("ETag") || "").replace(/"/g, ""));
      } else if (xhr.status === 403) {
        reject(new Error(`Part ${partNumber}: signature rejected (403). URL may have expired.`));
      } else {
        reject(new Error(`Part ${partNumber} upload failed with status ${xhr.status}`));
      }
    };
    xhr.onerror = () => reject(new Error(`Part ${partNumber}: network error`));
    xhr.send(blob);
  });
}

/** Multipart VOD upload: init → PUT parts (3 at a time) → confirm. */
export const uploadVOD = async (file, onProgress) => {
  const { data: init } = await api.post("/upload/init-vod", {
    filename: file.name,
    file_size: file.size,
    content_type: file.type || "video/mp4",
  });
  const { job_id, upload_id, s3_key, part_urls, part_size } = init;
  const parts = [];
  let uploaded = 0;

  try {
    for (let i = 0; i < part_urls.length; i += PART_UPLOAD_CONCURRENCY) {
      const batch = part_urls.slice(i, i + PART_UPLOAD_CONCURRENCY);
      const results = await Promise.all(
        batch.map(({ part_number, url }) => {
          const start = (part_number - 1) * part_size;
          const end = Math.min(start + part_size, file.size);
          return uploadPart(url, file.slice(start, end), part_number).then((etag) => ({
            part_number,
            etag,
            size: end - start,
          }));
        }),
      );
      for (const r of results) {
        parts.push({ part_number: r.part_number, etag: r.etag });
        uploaded += r.size;
        onProgress(Math.round((uploaded / file.size) * 100));
      }
    }
  } catch (err) {
    try {
      await api.post("/upload/abort-vod", { s3_key, upload_id });
    } catch {
      /* best effort */
    }
    throw err;
  }

  const { data: confirmed } = await api.post("/upload/confirm-vod", {
    job_id,
    s3_key,
    upload_id,
    parts,
  });
  return { data: { job_id, vod_url: s3_key, ...confirmed } };
};

export const uploadOutro = async (file, onProgress) => {
  const form = new FormData();
  form.append("file", file);
  return api.post("/upload/outro", form, {
    onUploadProgress: (e) => onProgress(Math.round((e.loaded / e.total) * 100)),
  });
};

// ── Jobs ─────────────────────────────────────────────────────────────────

export const startDetection = async (jobId, outroUrl = null) =>
  api.post(`/jobs/${jobId}/detect`, outroUrl ? { outro_url: outroUrl } : {});
export const batchStartDetection = async (jobIds, outroUrl = null) =>
  api.post("/jobs/batch-detect", { job_ids: jobIds, outro_url: outroUrl });
export const batchStartProcessing = async (jobIds) => api.post("/jobs/batch-process", { job_ids: jobIds });
export const redetectRegion = async (jobId, startTime, endTime, replaceClipIds = null) =>
  api.post(`/jobs/${jobId}/redetect-region`, {
    start_time: startTime,
    end_time: endTime,
    replace_clip_ids: replaceClipIds,
  });
export const getJob = async (jobId) => api.get(`/jobs/${jobId}`);
export const getAllJobs = async (skip = 0, limit = 50) => api.get(`/jobs?skip=${skip}&limit=${limit}`);
export const updateJobSplits = async (jobId, clips) => api.put(`/jobs/${jobId}/splits`, { clips });
export const processJob = async (jobId) => api.post(`/jobs/${jobId}/process`, {});
export const deleteJob = async (jobId) => api.delete(`/jobs/${jobId}`);
export const startAnalysis = async (jobId) => api.post(`/jobs/${jobId}/analyze`);
export const getDetectionProgress = async (jobId) => api.get(`/jobs/${jobId}/progress`);
export const getProcessingProgress = async (jobId) => api.get(`/jobs/${jobId}/processing-progress`);

// ── Clips ────────────────────────────────────────────────────────────────

export const generateClipThumbnail = async (clipId) => api.post(`/clips/${clipId}/thumbnail`);
export const getVideoPresignedUrl = async (s3Key) =>
  (await api.post("/clips/presigned-url", { s3_key: s3Key })).data.url;
export const getClipPreviewUrl = (clipId, withOutro = false) =>
  `${api.defaults.baseURL || "/api"}/clips/${clipId}/preview${withOutro ? "?with_outro=true" : ""}`;
export const downloadClip = (clipId) => `${api.defaults.baseURL || "/api"}/clips/${clipId}/download`;
export const bulkUpdateMetadata = async (clips) => api.put("/clips/bulk/metadata", { clips });

// ── Feedback ─────────────────────────────────────────────────────────────

export const submitFeedback = async (payload) => api.post("/feedback", payload);

// ── YouTube ──────────────────────────────────────────────────────────────

export const saveYouTubeSetup = async (clientId, clientSecret) =>
  api.post("/youtube/setup", { client_id: clientId, client_secret: clientSecret });
export const getYouTubeStatus = async () => api.get("/youtube/status");
export const connectYouTube = async () => api.get("/youtube/connect");
export const disconnectYouTube = async () => api.post("/youtube/disconnect");
export const uploadAllToYouTube = async (jobId, privacy = null) =>
  api.post(`/youtube/${jobId}/upload-all`, privacy ? { privacy } : {});
export const getYouTubeUploadStatus = async (jobId) => api.get(`/youtube/${jobId}/upload-status`);
export const batchUploadToYouTube = async (jobIds, privacy = null) => {
  const body = { job_ids: jobIds };
  if (privacy) body.privacy = privacy;
  return api.post("/youtube/batch-upload", body);
};
export const batchGetYouTubeUploadStatus = async (jobIds) =>
  api.post("/youtube/batch-upload-status", { job_ids: jobIds });

// ── Settings (stored by the Tauri shell in app_settings when available) ──

async function saveLocalSetting(key, value) {
  const invoke = await getInvoke();
  if (!invoke) throw new Error("Not in Tauri mode");
  await invoke("db_save_setting", { key, value: typeof value === "string" ? value : JSON.stringify(value) });
}
async function loadLocalSetting(key) {
  const invoke = await getInvoke();
  if (!invoke) throw new Error("Not in Tauri mode");
  return invoke("db_load_setting", { key });
}
async function deleteLocalSetting(key) {
  const invoke = await getInvoke();
  if (!invoke) throw new Error("Not in Tauri mode");
  await invoke("db_delete_setting", { key });
}

export const getAnthropicKeyStatus = async () => {
  if (isTauri()) {
    try {
      const key = await loadLocalSetting("anthropic_api_key");
      return key
        ? { data: { configured: true, key_preview: "…" + key.slice(-4) } }
        : { data: { configured: false, key_preview: "" } };
    } catch {
      /* fall back to backend */
    }
  }
  return api.get("/settings/anthropic/status");
};

export const saveAnthropicKey = async (apiKey) => {
  if (isTauri()) {
    try {
      await saveLocalSetting("anthropic_api_key", apiKey);
      return { data: { message: "Anthropic API key saved." } };
    } catch {
      /* fall back to backend */
    }
  }
  return api.post("/settings/anthropic/setup", { api_key: apiKey });
};

export const removeAnthropicKey = async () => {
  if (isTauri()) {
    try {
      await deleteLocalSetting("anthropic_api_key");
      return { data: { message: "Anthropic API key removed." } };
    } catch {
      /* fall back to backend */
    }
  }
  return api.post("/settings/anthropic/setup/remove");
};

const DEFAULT_PROFILE = { channel_name: "", youtube_url: "", twitch_url: "", twitter_url: "", discord_url: "" };
export const getCreatorProfile = async () => {
  if (isTauri()) {
    try {
      const raw = await loadLocalSetting("creator_profile");
      return { data: raw ? JSON.parse(raw) : { ...DEFAULT_PROFILE } };
    } catch {
      /* fall back to backend */
    }
  }
  return api.get("/settings/profile");
};
export const saveCreatorProfile = async (profile) => {
  if (isTauri()) {
    try {
      await saveLocalSetting("creator_profile", profile);
      return { data: { message: "Creator profile saved." } };
    } catch {
      /* fall back to backend */
    }
  }
  return api.post("/settings/profile", profile);
};

const DEFAULT_TEMPLATES = {
  title_template: "{hero} on {map} - {result}",
  description_template: "",
  default_tags: "",
};
export const getClipTemplates = async () => {
  if (isTauri()) {
    try {
      const raw = await loadLocalSetting("clip_templates");
      return { data: raw ? JSON.parse(raw) : { ...DEFAULT_TEMPLATES } };
    } catch {
      /* fall back to backend */
    }
  }
  return api.get("/settings/templates");
};
export const saveClipTemplates = async (templates) => {
  if (isTauri()) {
    try {
      await saveLocalSetting("clip_templates", templates);
      return { data: { message: "Clip templates saved." } };
    } catch {
      /* fall back to backend */
    }
  }
  return api.post("/settings/templates", templates);
};

export const getYouTubePrivacy = async () => {
  if (isTauri()) {
    try {
      const raw = await loadLocalSetting("youtube_privacy");
      return { data: raw ? JSON.parse(raw) : { privacy: "unlisted" } };
    } catch {
      /* fall back to backend */
    }
  }
  return api.get("/settings/youtube-privacy");
};
export const saveYouTubePrivacy = async (privacy) => {
  if (isTauri()) {
    try {
      await saveLocalSetting("youtube_privacy", { privacy });
      return { data: { message: `YouTube privacy set to ${privacy}.` } };
    } catch {
      /* fall back to backend */
    }
  }
  return api.post("/settings/youtube-privacy", { privacy });
};

export const getGlobalOutro = async () => api.get("/settings/outro");
export const uploadGlobalOutro = async (file, onProgress) => {
  const form = new FormData();
  form.append("file", file);
  return api.post("/settings/outro", form, {
    onUploadProgress: (e) => onProgress && onProgress(Math.round((e.loaded / e.total) * 100)),
  });
};
export const removeGlobalOutro = async () => api.delete("/settings/outro");

export const generateClipMetadata = async ({ hero, map_name, game_result, game_number }) =>
  api.post("/settings/generate-metadata", { hero, map_name, game_result, game_number });
export const batchGenerateClipMetadata = async (clips) => api.post("/settings/generate-metadata/batch", { clips });

// ── Analytics ────────────────────────────────────────────────────────────

export const getAnalyticsOverview = async () => api.get("/analytics/overview");
export const getAnalyticsDetection = async () => api.get("/analytics/detection");
export const getAnalyticsGames = async () => api.get("/analytics/games");
export const getAnalyticsYouTube = async () => api.get("/analytics/youtube");
