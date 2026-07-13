const STORAGE_KEY = "cronotreta:draft:v1";

const defaultConfig = Object.freeze({
  model: "",
  model_user_selected: false,
  num_ctx: 8192,
  max_turns: 60,
  temperature: 0.8,
  buffer_mode: "equilibrado",
  auto_tts: true,
  volume: 0.85,
  playback_rate: 1,
  allow_twelve: false,
});

function loadDraft() {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
    return value && typeof value === "object" ? value : {};
  } catch {
    return {};
  }
}

const draft = loadDraft();
let state = {
  screen: "home",
  topic: typeof draft.topic === "string" ? draft.topic : "",
  selectedIds: Array.isArray(draft.selectedIds) ? draft.selectedIds : [],
  config: { ...defaultConfig, ...(draft.config || {}) },
  health: null,
  models: [],
  characters: [],
  sessions: [],
  activeSession: null,
  transcript: [],
  queuedTurnIds: new Set(),
  finishedTurnIds: new Set(),
  preparation: {
    ready_turns: 0,
    ready_seconds: 0,
    average_generation_seconds: 0,
    current_character: "",
    stage: "Verificando serviços locais",
    target_turns: 8,
    target_seconds: 25,
  },
  metrics: {},
  wsStatus: "desconectado",
  muted: false,
  paused: false,
  playbackFocusTurnId: "",
  technicalOpen: false,
  interventionNotice: "",
  recoveryNotice: "",
  recoveryCharacterId: "",
  recoveryStartedAt: 0,
  loading: false,
};

const listeners = new Set();

function persistDraft() {
  try {
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        topic: state.topic,
        selectedIds: state.selectedIds,
        config: state.config,
      }),
    );
  } catch {
    // A aplicação continua funcional quando o armazenamento privado está bloqueado.
  }
}

export const store = {
  get() {
    return state;
  },

  set(partial, { silent = false, persist = false } = {}) {
    state = { ...state, ...partial };
    if (persist) persistDraft();
    if (!silent) listeners.forEach((listener) => listener(state));
    return state;
  },

  update(key, value, options = {}) {
    return this.set({ [key]: value }, options);
  },

  updateConfig(partial, { silent = false } = {}) {
    state = { ...state, config: { ...state.config, ...partial } };
    persistDraft();
    if (!silent) listeners.forEach((listener) => listener(state));
  },

  setTopic(topic, { silent = false } = {}) {
    state = { ...state, topic };
    persistDraft();
    if (!silent) listeners.forEach((listener) => listener(state));
  },

  setSelected(selectedIds, { silent = false } = {}) {
    state = { ...state, selectedIds: [...new Set(selectedIds)] };
    persistDraft();
    if (!silent) listeners.forEach((listener) => listener(state));
  },

  resetSession() {
    state = {
      ...state,
      activeSession: null,
      transcript: [],
      queuedTurnIds: new Set(),
      finishedTurnIds: new Set(),
      metrics: {},
      paused: false,
      playbackFocusTurnId: "",
      recoveryNotice: "",
      recoveryCharacterId: "",
      recoveryStartedAt: 0,
      interventionNotice: "",
    };
    listeners.forEach((listener) => listener(state));
  },

  subscribe(listener) {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
};

export { defaultConfig };
