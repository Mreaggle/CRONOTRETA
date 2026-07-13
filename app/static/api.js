const JSON_HEADERS = Object.freeze({ "Content-Type": "application/json" });

export class ApiError extends Error {
  constructor(message, code = "REQUEST_FAILED", details = {}, status = 0) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.details = details;
    this.status = status;
  }
}

function unwrap(payload, response) {
  if (payload && typeof payload === "object" && "ok" in payload) {
    if (payload.ok) return payload.data;
    const error = payload.error || {};
    throw new ApiError(
      error.message || `A operação falhou (${response.status}).`,
      error.code || "REQUEST_FAILED",
      error.details || {},
      response.status,
    );
  }
  if (!response.ok) {
    throw new ApiError(
      payload?.detail?.message || payload?.detail || `A operação falhou (${response.status}).`,
      payload?.detail?.code || "HTTP_ERROR",
      payload?.detail?.details || {},
      response.status,
    );
  }
  return payload;
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    cache: "no-store",
    credentials: "same-origin",
    ...options,
    headers: { ...JSON_HEADERS, ...(options.headers || {}) },
  });
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    return unwrap(await response.json(), response);
  }
  if (!response.ok) throw new ApiError(`A operação falhou (${response.status}).`, "HTTP_ERROR", {}, response.status);
  return response;
}

function body(value) {
  return JSON.stringify(value);
}

function sessionId(value) {
  return encodeURIComponent(String(value));
}

export const api = {
  health: () => request("/api/health"),
  models: () => request("/api/models"),
  characters: () => request("/api/characters"),
  sessions: () => request("/api/sessions"),
  session: (id) => request(`/api/sessions/${sessionId(id)}`),
  settings: () => request("/api/settings"),
  updateSettings: (settings) => request("/api/settings", { method: "PUT", body: body(settings) }),

  createSession: (payload) => request("/api/sessions", { method: "POST", body: body(payload) }),
  deleteSession: (id) => request(`/api/sessions/${sessionId(id)}`, { method: "DELETE" }),
  prepareSession: (id) => request(`/api/sessions/${sessionId(id)}/prepare`, { method: "POST", body: "{}" }),
  startSession: (id) => request(`/api/sessions/${sessionId(id)}/start`, { method: "POST", body: "{}" }),
  pauseSession: (id) => request(`/api/sessions/${sessionId(id)}/pause`, { method: "POST", body: "{}" }),
  resumeSession: (id) => request(`/api/sessions/${sessionId(id)}/resume`, { method: "POST", body: "{}" }),
  stopSession: (id) => request(`/api/sessions/${sessionId(id)}/stop`, { method: "POST", body: "{}" }),
  intervene: (id, content) =>
    request(`/api/sessions/${sessionId(id)}/interventions`, {
      method: "POST",
      body: body({ content }),
    }),

  previewVoice: async (payload) => {
    const result = await request("/api/characters/preview", { method: "POST", body: body(payload) });
    if (result instanceof Response) return URL.createObjectURL(await result.blob());
    if (typeof result === "string") return result;
    return result?.audio_url || result?.url || result?.audio || "";
  },
  createCustomCharacter: (payload) =>
    request("/api/characters/custom", { method: "POST", body: body(payload) }),
  updateCustomCharacter: (id, payload) =>
    request(`/api/characters/custom/${encodeURIComponent(id)}`, { method: "PUT", body: body(payload) }),
  generateAvatar: (character_id, force = false) =>
    request("/api/avatars/generate", { method: "POST", body: body({ character_id, force }) }),
  deleteCustomCharacter: (id) =>
    request(`/api/characters/custom/${encodeURIComponent(id)}`, { method: "DELETE" }),

  audioUrl: (session, turn) =>
    `/api/sessions/${sessionId(session)}/audio/${encodeURIComponent(String(turn))}`,
  markdownUrl: (id) => `/api/sessions/${sessionId(id)}/markdown`,
};

export function normalizeList(value, keys = []) {
  if (Array.isArray(value)) return value;
  for (const key of keys) if (Array.isArray(value?.[key])) return value[key];
  return [];
}

export function readableError(error) {
  if (error instanceof ApiError) return error.message;
  if (error instanceof TypeError) return "O servidor local não respondeu. Verifique se a aplicação continua em execução.";
  return error?.message || "Ocorreu um erro inesperado.";
}
