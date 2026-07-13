import { api, normalizeList, readableError } from "./api.js";
import { CouncilAudioPlayer } from "./audio-player.js";
import {
  button,
  characterAvatar,
  characterCard,
  dialogueTurn,
  el,
  field,
  formatDate,
  formatSeconds,
  icon,
  statusPill,
  toast,
} from "./components.js";
import { store } from "./state.js";
import { SessionSocket } from "./websocket.js";

const app = document.getElementById("app");
const modalRoot = document.getElementById("modal-root");
const socket = new SessionSocket();
const player = new CouncilAudioPlayer();
const examples = [
  "O livre-arbítrio existe?",
  "A consciência pode surgir de uma máquina?",
  "A ordem é superior ao caos?",
  "O universo precisa de um criador?",
  "A verdade deve ser útil?",
];
const filters = ["Todos", "Filosofia", "Religião", "Mitologia", "Ciência", "Misticismo"];
const preparationSteps = ["Consultando o Oráculo", "Despertando a mente", "Traçando o círculo", "Semeando ideias", "Dando voz", "Firmando o fluxo"];
const preparationStageKeys = ["ollama", "modelo", "conselho", "argumentos", "vozes", "continuidade"];
const preparationPhrases = [
  "Invocando espíritos antigos...",
  "Despertando seres ancestrais...",
  "Traçando o círculo do conselho...",
  "Colocando entidades face a face...",
  "Semeando a discórdia divina...",
  "Afinando vozes além do véu...",
  "Consultando memórias esquecidas...",
  "Costurando ecos do passado...",
  "Acendendo a chama do debate...",
  "Abrindo as portas do limiar...",
  "Ordenando o caos das ideias...",
  "Preparando a primeira provocação...",
  "As entidades reconhecem o tema...",
  "O conselho toma seus lugares...",
  "Silêncio. Algo antigo está acordando...",
  "O véu se torna mais fino...",
  "As primeiras palavras procuram forma...",
  "As vozes atravessam a escuridão...",
  "Firmando o pacto entre as ideias...",
];
const technicalLabels = {
  model: "Mente invocada",
  context: "Memória preservada",
  state: "Estado do círculo",
  ready: "Ecos preparados",
  buffer: "Fôlego restante",
  ewma: "Tempo entre mundos",
  p95: "Eco mais distante",
  tts: "Tempo para dar voz",
  next: "Próxima entidade",
  tokens: "Memória estimada",
  summary: "Última crônica",
  mode: "Círculo",
  repairs: "Rupturas remendadas",
  ws: "Canal do éter",
};
let preparationPhraseTimer = 0;
const resumableStates = new Set(["interrupted", "created", "ready", "paused", "error"]);
const activeStates = new Set(["preparing", "ready", "running", "paused", "stopping"]);
let characterFilter = "Todos";
let characterSearch = "";
let startIssued = false;
let renderQueued = false;
let preparationUpdateQueued = false;
let interventionDraft = "";
let focusSnapshot = null;

function valueOf(object, ...keys) {
  for (const key of keys) if (object?.[key] !== undefined && object?.[key] !== null) return object[key];
  return undefined;
}

function sessionObject(value) {
  return value?.session || value?.data || value || {};
}

function getSessionId(session = store.get().activeSession) {
  return valueOf(session, "id", "session_id");
}

function getSessionState(session = store.get().activeSession) {
  return valueOf(session, "status", "state") || "created";
}

function charId(character) {
  return String(valueOf(character, "id", "character_id") || "");
}

function speakerId(turn) {
  return String(valueOf(turn, "speaker_id", "character_id", "speaker") || "");
}

function turnId(turn) {
  return String(valueOf(turn, "id", "turn_id") || "");
}

function characterById(id) {
  return store.get().characters.find((character) => charId(character) === String(id));
}

function audioUrlForTurn(turn, sessionId = getSessionId()) {
  const id = turnId(turn);
  return turn?.audio_url || (sessionId && id ? api.audioUrl(sessionId, id) : "");
}

function canReplayTurn(turn) {
  return Boolean(turnId(turn) && (turn?.audio_url || ["ready", "playing", "played"].includes(String(turn?.status || ""))));
}

function replayableTurns(turns = store.get().transcript, sessionId = getSessionId()) {
  return turns
    .filter(canReplayTurn)
    .map((turn) => ({ ...turn, audio_url: audioUrlForTurn(turn, sessionId) }))
    .filter((turn) => turn.audio_url)
    .sort((a, b) => Number(a.turn_number || 0) - Number(b.turn_number || 0));
}

function participantsFor(session = store.get().activeSession) {
  const embedded = normalizeList(session?.characters || session?.participants || session?.session_characters, ["items"]);
  if (embedded.length) {
    return embedded.map((item) => item.character || characterById(item.character_id || item.id) || item).filter(Boolean);
  }
  const ids = session?.character_ids || store.get().selectedIds;
  return (ids || []).map(characterById).filter(Boolean);
}

function turnsFrom(value) {
  return normalizeList(value?.turns || value?.transcript || value?.dialogue || value, ["items", "results"]);
}

function safeColor(value, fallback = "#b68a52") {
  return /^#[0-9a-f]{6}$/i.test(value || "") ? value : fallback;
}

function narrativeStatusMessage(message) {
  const text = String(message || "").trim();
  if (!text) return "";
  const normalized = text.toLocaleLowerCase("pt-BR");
  if (normalized.includes("buffer") || normalized.includes("starvation")) return "O conselho reorganiza o pensamento. As próximas palavras ainda estão tomando forma.";
  if (normalized.includes("tts") || normalized.includes("wav") || normalized.includes("áudio") || normalized.includes("audio")) return "Dando voz aos arquétipos.";
  if (normalized.includes("ollama") || normalized.includes("modelo")) return "Consultando o Oráculo.";
  if (normalized.includes("websocket")) return "O canal do éter oscila.";
  if (normalized.includes("racioc")) return text;
  return text;
}

function queueRender() {
  if (store.get().screen === "preparing" && app.querySelector("[data-preparation-root]")) {
    if (preparationUpdateQueued) return;
    preparationUpdateQueued = true;
    requestAnimationFrame(() => {
      preparationUpdateQueued = false;
      if (store.get().screen === "preparing" && app.querySelector("[data-preparation-root]")) {
        updatePreparationView();
      }
    });
    return;
  }
  if (renderQueued) return;
  const active = document.activeElement;
  if (active?.id) {
    focusSnapshot = {
      id: active.id,
      start: typeof active.selectionStart === "number" ? active.selectionStart : null,
      end: typeof active.selectionEnd === "number" ? active.selectionEnd : null,
    };
  }
  renderQueued = true;
  requestAnimationFrame(() => {
    renderQueued = false;
    render();
    if (focusSnapshot) {
      const target = document.getElementById(focusSnapshot.id);
      if (target) {
        target.focus({ preventScroll: true });
        if (focusSnapshot.start !== null && typeof target.setSelectionRange === "function") {
          target.setSelectionRange(focusSnapshot.start, focusSnapshot.end);
        }
      }
      focusSnapshot = null;
    }
  });
}

store.subscribe(queueRender);

function navigate(screen, hash = screen) {
  store.set({ screen });
  if (location.hash !== `#${hash}`) history.pushState({ screen }, "", `#${hash}`);
  window.scrollTo({ top: 0, behavior: "smooth" });
  app.focus({ preventScroll: true });
}

function homeHealth() {
  const health = store.get().health || {};
  const ollama = valueOf(health, "ollama", "ollama_status");
  const tts = valueOf(health, "tts", "espeak", "espeak_status");
  const ollamaOk = typeof ollama === "object" ? Boolean(valueOf(ollama, "connected", "ok", "available")) : Boolean(ollama);
  const ttsOk = typeof tts === "object" ? Boolean(valueOf(tts, "detected", "ok", "available")) : Boolean(tts);
  const currentModel = valueOf(health, "model", "selected_model") || valueOf(ollama, "model") || store.get().models[0]?.name || store.get().models[0]?.model || store.get().models[0];
  return { ollamaOk, ttsOk, currentModel };
}

function renderHome() {
  const state = store.get();
  const health = homeHealth();
  const textarea = el("textarea", {
    id: "topic",
    maxlength: "2000",
    placeholder: "Convoque o conselho com uma pergunta que mereça mais de uma resposta…",
    "aria-describedby": "topic-help topic-error",
  });
  textarea.value = state.topic;
  const count = el("span", { className: "character-count", text: `${state.topic.length} / 2.000` });
  const error = el("span", { className: "error-text", id: "topic-error" });
  textarea.addEventListener("input", () => {
    store.setTopic(textarea.value, { silent: true });
    count.textContent = `${textarea.value.length} / 2.000`;
    error.textContent = "";
  });
  const proceed = () => {
    const topic = textarea.value.trim();
    if (topic.length < 10) {
      error.textContent = "Escreva ao menos 10 caracteres para formar uma questão.";
      textarea.focus();
      return;
    }
    store.setTopic(topic, { silent: true });
    navigate("participants", "participantes");
  };
  const composer = el("div", { className: "topic-composer" }, [
    textarea,
    el("div", { className: "composer-footer" }, [
      el("div", {}, [count, el("small", { id: "topic-help", className: "muted", text: " · salvo somente neste navegador" }), error]),
      button("Escolher os Arquétipos", { onclick: proceed }),
    ]),
  ]);
  const exampleList = el(
    "div",
    { className: "examples", "aria-label": "Exemplos de temas" },
    examples.map((example) =>
      el("button", {
        type: "button",
        className: "example-chip",
        text: example,
        onclick: () => {
          textarea.value = example;
          textarea.dispatchEvent(new Event("input"));
          textarea.focus();
        },
      }),
    ),
  );
  const healthStrip = el("div", { className: "health-strip", "aria-label": "Serviços locais" }, [
    statusPill(health.ollamaOk ? "O Oráculo responde" : "O Oráculo permanece em silêncio", health.ollamaOk ? "ok" : "error"),
    statusPill(health.currentModel ? `Uma mente aguarda: ${health.currentModel}` : "Nenhuma mente respondeu", health.currentModel ? "ok" : "warn"),
    statusPill(health.ttsOk ? "As vozes estão prontas" : "Nenhuma voz atravessa o véu", health.ttsOk ? "ok" : "error"),
    statusPill("O selo local está intacto", "ok"),
  ]);
  return el("section", { className: "page hero", "aria-labelledby": "home-title" }, [
    el("div", { className: "hero-mark", "aria-hidden": "true" }, [el("span", { text: "◈" })]),
    el("p", { className: "eyebrow", text: "Jogo filosófico procedural" }),
    el("h1", { id: "home-title", text: "CRONOTRETA" }),
    el("p", { className: "hero-subtitle", text: "Questões antigas. Vozes locais. Um círculo à beira do abismo." }),
    composer,
    exampleList,
    healthStrip,
  ]);
}

function renderParticipants() {
  const state = store.get();
  const max = state.config.allow_twelve ? 12 : 8;
  const selectionCount = el("strong", { text: `${state.selectedIds.length} de ${max} arquétipos convocados` });
  const warning = el("span", { className: "muted", text: state.selectedIds.length > 8 ? "Um círculo amplo exige mais fôlego da máquina local." : "Convoque entre 2 e 8 vozes." });
  const grid = el("div", { className: "character-grid", "aria-live": "polite" });
  const search = el("input", { type: "search", value: characterSearch, placeholder: "Buscar por nome, tradição ou ideia…", "aria-label": "Buscar personagens" });
  search.value = characterSearch;

  function refreshSelectionUi() {
    const current = store.get();
    selectionCount.textContent = `${current.selectedIds.length} de ${max} arquétipos convocados`;
    warning.textContent = current.selectedIds.length > 8 ? "Um círculo amplo exige mais fôlego da máquina local." : "Convoque entre 2 e 8 vozes.";
    continueButton.disabled = current.selectedIds.length < 2;
    grid.querySelectorAll("[data-character-id]").forEach((card) => {
      const selected = current.selectedIds.includes(card.dataset.characterId);
      card.classList.toggle("selected", selected);
      const checkbox = card.querySelector("input[type='checkbox']");
      if (checkbox) checkbox.checked = selected;
    });
  }

  function updateGrid() {
    const query = characterSearch.toLocaleLowerCase("pt-BR");
    const filtered = state.characters.filter((character) => {
      const categories = (character.categories || []).map(String);
      const inCategory = characterFilter === "Todos" || categories.some((item) => item.toLocaleLowerCase("pt-BR") === characterFilter.toLocaleLowerCase("pt-BR"));
      const haystack = [character.name, character.tradition, character.short_description, character.argumentative_style, ...categories].join(" ").toLocaleLowerCase("pt-BR");
      return inCategory && (!query || haystack.includes(query));
    });
    grid.replaceChildren(
      ...filtered.map((character) =>
        characterCard(character, store.get().selectedIds.includes(charId(character)), {
          onToggle: () => {
            toggleCharacter(character, max, { silent: true });
            refreshSelectionUi();
          },
          onPreview: previewCharacter,
          onEdit: openCharacterModal,
        }),
      ),
    );
    if (!filtered.length) grid.append(el("div", { className: "empty-state" }, [el("strong", { text: "NENHUM ARQUÉTIPO RESPONDEU" }), el("span", { text: "Altere a busca ou o filtro." })]));
  }
  search.addEventListener("input", () => {
    characterSearch = search.value;
    updateGrid();
  });
  const tabs = el(
    "div",
    { className: "filter-tabs", role: "group", "aria-label": "Filtrar por categoria" },
    filters.map((filterName) =>
      el("button", {
        type: "button",
        className: `filter-tab${filterName === characterFilter ? " active" : ""}`,
        text: filterName,
        "aria-pressed": filterName === characterFilter ? "true" : "false",
        onclick: (event) => {
          characterFilter = filterName;
          event.currentTarget.parentElement.querySelectorAll("button").forEach((tab) => {
            tab.classList.toggle("active", tab === event.currentTarget);
            tab.setAttribute("aria-pressed", String(tab === event.currentTarget));
          });
          updateGrid();
        },
      }),
    ),
  );
  const continueButton = button("Prosseguir ao Círculo", {
    disabled: state.selectedIds.length < 2,
    onclick: () => {
      if (store.get().selectedIds.length < 2) return toast("Convoque ao menos dois arquétipos.", "error");
      navigate("config", "configuracao");
    },
  });
  updateGrid();
  return el("section", { className: "page", "aria-labelledby": "participants-title" }, [
    el("div", { className: "page-heading" }, [
      el("p", { className: "eyebrow", text: "Reunir o conselho" }),
      el("h1", { id: "participants-title", text: "Escolher os Arquétipos" }),
      el("p", { text: "Cada voz guarda uma forma de pensar. Um círculo diverso produz confrontos mais vivos." }),
    ]),
    el("div", { className: "toolbar" }, [
      el("div", { className: "search-control" }, [icon("search"), search]),
      tabs,
      button("Forjar Arquétipo", { className: "button button-secondary", onclick: () => openCharacterModal(null, false) }),
    ]),
    grid,
    el("div", { className: "selection-bar" }, [
      el("div", {}, [selectionCount, el("br"), warning]),
      el("div", { className: "selection-actions" }, [
        button("Confiar ao Destino", {
          className: "button-ghost",
          onclick: () => {
            const ids = [...state.characters].sort(() => crypto.getRandomValues(new Uint32Array(1))[0] / 2 ** 32 - 0.5).slice(0, Math.min(4, max)).map(charId);
            store.setSelected(ids, { silent: true });
            refreshSelectionUi();
          },
        }),
        button("Desfazer Convocação", { className: "button-ghost", onclick: () => { store.setSelected([], { silent: true }); refreshSelectionUi(); } }),
        continueButton,
      ]),
    ]),
  ]);
}

function toggleCharacter(character, max, { silent = false } = {}) {
  const state = store.get();
  const id = charId(character);
  const selected = state.selectedIds.includes(id);
  if (!selected && state.selectedIds.length >= max) {
    toast(`O limite atual é de ${max} arquétipos. Ative o conselho ampliado nas configurações.`, "error");
    return;
  }
  store.setSelected(selected ? state.selectedIds.filter((item) => item !== id) : [...state.selectedIds, id], { silent });
}

async function previewCharacter(character, control) {
  const previous = control?.textContent;
  if (control) control.disabled = true;
  try {
    await player.unlock();
    const url = await api.previewVoice({ character_id: charId(character) });
    if (!url) throw new Error("A prévia não retornou uma voz.");
    const preview = new Audio(url);
    preview.volume = store.get().config.volume;
    await preview.play();
    preview.addEventListener("ended", () => url.startsWith("blob:") && URL.revokeObjectURL(url), { once: true });
  } catch (error) {
    toast(readableError(error), "error");
  } finally {
    if (control) {
      control.disabled = false;
      const span = control.querySelector("span");
      if (span && previous) span.textContent = "Ouvir";
    }
  }
}

function renderConfig() {
  const state = store.get();
  const selected = state.selectedIds.map(characterById).filter(Boolean);
  const config = state.config;
  const models = store.get().models.map((model) => (typeof model === "string" ? model : model.name || model.model)).filter(Boolean);
  const modelLabel = (model) => model === "qwen3:1.7b" ? `${model} · recomendado` : /(?:^|:)0[.,]?6b/i.test(model) ? `${model} · ultraleve` : model;
  const modelGuidance = (model) => /(?:^|:)0[.,]?6b/i.test(model)
    ? "Mente ultraleve: economiza memória, mas pode perder personalidade, coerência e exigir mais reparos. Prefira 1,7B ou maior quando possível."
    : model === "qwen3:1.7b"
      ? "Recomendado entre as opções compactas: tende a seguir melhor personalidade, coerência e estrutura."
      : "Somente mentes locais já instaladas; modelos maiores tendem a sustentar melhor os personagens.";
  const modelSelect = el("select", { id: "session-model", "aria-label": "Mente do Oráculo" }, models.map((model) => el("option", { value: model, text: modelLabel(model) })));
  if (config.model && models.includes(config.model)) modelSelect.value = config.model;
  const modelHint = el("small", { text: models.length ? modelGuidance(modelSelect.value) : "Nenhuma mente local respondeu." });
  modelSelect.addEventListener("change", () => { modelHint.textContent = modelGuidance(modelSelect.value); });
  const modelField = el("div", { className: "field" }, [el("label", { for: "session-model", text: "Mente do Oráculo" }), modelSelect, modelHint]);
  const ctx = el("select", {}, [4096, 8192, 16384, 32768].map((n) => el("option", { value: n, text: new Intl.NumberFormat("pt-BR").format(n) })));
  ctx.value = String(config.num_ctx);
  const duration = el("select", {}, [20, 40, 60, 80, 120].map((n) => el("option", { value: n, text: `${n} falas` })));
  duration.value = String(config.max_turns);
  const temperature = el("input", { type: "range", min: ".2", max: "1.3", step: ".1", value: config.temperature });
  const temperatureOutput = el("span", { className: "range-output", text: Number(config.temperature).toLocaleString("pt-BR", { minimumFractionDigits: 1 }) });
  temperature.addEventListener("input", () => (temperatureOutput.textContent = Number(temperature.value).toLocaleString("pt-BR", { minimumFractionDigits: 1 })));
  const buffer = el("select", {}, [
    el("option", { value: "economico", text: "Véu Fino · 5 ecos / 18 s" }),
    el("option", { value: "equilibrado", text: "Círculo Estável · 8 ecos / 25 s" }),
    el("option", { value: "seguro", text: "Círculo Fortificado · 10 ecos / 40 s" }),
  ]);
  buffer.value = ({ economy: "economico", balanced: "equilibrado", safe: "seguro" })[config.buffer_mode] || config.buffer_mode;
  const autoTts = el("input", { type: "checkbox", checked: config.auto_tts, "aria-label": "Reproduzir voz automaticamente" });
  const extended = el("input", { type: "checkbox", checked: config.allow_twelve, "aria-label": "Permitir até doze participantes" });
  extended.addEventListener("change", () => store.updateConfig({ allow_twelve: extended.checked }, { silent: true }));
  const volume = el("input", { type: "range", min: "0", max: "1", step: ".05", value: config.volume });
  const volumeOutput = el("span", { className: "range-output", text: `${Math.round(config.volume * 100)}%` });
  volume.addEventListener("input", () => (volumeOutput.textContent = `${Math.round(Number(volume.value) * 100)}%`));
  const rateOptions = [
    [0.7, "0,7× · lento"],
    [0.8, "0,8×"],
    [0.9, "0,9×"],
    [1, "1× · natural"],
    [1.1, "1,1×"],
    [1.25, "1,25×"],
    [1.5, "1,5× · rápido"],
  ];
  const rate = el("select", {}, rateOptions.map(([value, label]) => el("option", { value, text: label })));
  rate.value = String(config.playback_rate);

  const saveConfig = () => {
    store.updateConfig(
      {
        model: modelSelect.value,
        model_user_selected: true,
        num_ctx: Number(ctx.value),
        max_turns: Number(duration.value),
        temperature: Number(temperature.value),
        buffer_mode: buffer.value,
        auto_tts: autoTts.checked,
        volume: Number(volume.value),
        playback_rate: Number(rate.value),
        allow_twelve: extended.checked,
      },
      { silent: true },
    );
  };
  const start = async () => {
    saveConfig();
    if (state.topic.trim().length < 10 || state.selectedIds.length < 2) return toast("A questão e ao menos dois arquétipos são obrigatórios.", "error");
    if (state.selectedIds.length > (extended.checked ? 12 : 8)) return toast("Reduza o conselho ou habilite o limite ampliado.", "error");
    await beginSession();
  };
  const configPanel = el("div", { className: "panel" }, [
    el("section", { className: "panel-section" }, [el("h2", { text: "Mente local" }), el("div", { className: "form-grid" }, [modelField, field("Memória do Conselho", ctx, "Resumo e falas recentes permanecem na memória ativa.")])]),
    el("section", { className: "panel-section" }, [el("h2", { text: "Ritmo do conselho" }), el("div", { className: "form-grid" }, [field("Extensão do Debate", duration), field("Imprevisibilidade", el("div", {}, [temperature, temperatureOutput]), "Valores altos ampliam a diversidade."), field("Margem do Véu", buffer), field("Velocidade da voz", rate)])]),
    el("section", { className: "panel-section" }, [
      el("h2", { text: "Voz e capacidade" }),
      el("div", { className: "switch-row" }, [el("div", {}, [el("strong", { text: "Dar voz automaticamente" }), el("br"), el("small", { className: "muted", text: "As vozes começam quando o círculo estiver pronto." })]), autoTts]),
      el("div", { className: "switch-row" }, [el("div", {}, [el("strong", { text: "Conselho ampliado" }), el("br"), el("small", { className: "muted", text: "Permite até 12 vozes, com possível impacto de desempenho." })]), extended]),
      field("Intensidade das Vozes", el("div", {}, [volume, volumeOutput])),
    ]),
  ]);
  const summary = el("aside", { className: "panel sticky-summary" }, [
    el("section", { className: "panel-section" }, [el("p", { className: "eyebrow", text: "Questão lançada" }), el("p", { className: "summary-topic", text: state.topic })]),
    el("section", { className: "panel-section" }, [
      el("h3", { text: `Arquétipos · ${selected.length}` }),
      el("div", { className: "participant-mini-list" }, selected.map((character) => el("span", { className: "participant-mini", style: `--character:${safeColor(character.color)};--character-soft:${safeColor(character.color)}22` }, [el("span", { text: character.symbol || "◇" }), el("span", { text: character.name })]))),
      button("Alterar Arquétipos", { className: "button-ghost", onclick: () => { saveConfig(); navigate("participants", "participantes"); } }),
    ]),
    el("section", { className: "panel-section" }, [button("Abrir o Conselho", { disabled: !models.length, onclick: start }), el("p", { className: "muted", text: "O primeiro clique autoriza as vozes; o conselho só começa quando o círculo estiver pronto." })]),
  ]);
  return el("section", { className: "page", "aria-labelledby": "config-title" }, [
    el("div", { className: "page-heading" }, [el("p", { className: "eyebrow", text: "Preparar o rito" }), el("h1", { id: "config-title", text: "Ritmo, memória e voz" }), el("p", { text: "Ajuste apenas o necessário. O círculo estável funciona bem na maioria dos computadores." })]),
    el("div", { className: "config-layout" }, [configPanel, summary]),
  ]);
}

async function beginSession() {
  const state = store.get();
  if (state.loading) return;
  store.set({ loading: true }, { silent: true });
  try {
    await player.unlock();
    player.stop();
    player.configure({ volume: state.config.volume, rate: state.config.playback_rate, autoPlay: false, muted: false });
    const payload = {
      topic: state.topic.trim(),
      character_ids: state.selectedIds,
      model: state.config.model,
      num_ctx: state.config.num_ctx,
      temperature: state.config.temperature,
      max_turns: state.config.max_turns,
      buffer_mode: state.config.buffer_mode,
      auto_tts: state.config.auto_tts,
      volume: state.config.volume,
      playback_rate: state.config.playback_rate,
    };
    const created = sessionObject(await api.createSession(payload));
    const id = getSessionId(created);
    if (!id) throw new Error("O servidor criou a sessão sem informar seu identificador.");
    startIssued = false;
    store.set({
      activeSession: { ...created, ...payload, id },
      transcript: [],
      queuedTurnIds: new Set(),
      finishedTurnIds: new Set(),
      playbackFocusTurnId: "",
      preparation: { ready_turns: 0, ready_seconds: 0, average_generation_seconds: 0, current_character: "", stage: "verificando_ollama", target_turns: state.config.buffer_mode === "seguro" ? 10 : state.config.buffer_mode === "economico" ? 5 : 8, target_seconds: state.config.buffer_mode === "seguro" ? 40 : state.config.buffer_mode === "economico" ? 18 : 25 },
      metrics: {},
      loading: false,
      screen: "preparing",
    });
    history.pushState({ screen: "preparing" }, "", `#preparacao-${id}`);
    socket.connect(id);
    await api.prepareSession(id);
  } catch (error) {
    socket.disconnect();
    store.set({ loading: false, screen: "config" });
    history.replaceState({ screen: "config" }, "", "#configuracao");
    toast(readableError(error), "error", 6500);
  }
}

function renderPreparation() {
  const state = store.get();
  const progress = state.preparation || {};
  const participants = participantsFor();
  const view = preparationViewModel(progress);
  const orbital = el("div", { className: "orbital-stage", "aria-hidden": "true" }, [el("div", { className: "orbit-ring" }), el("div", { className: "core-sigil" }, [el("span", { text: "◈" })])]);
  participants.slice(0, 12).forEach((character, index) => {
    const angle = `${(360 / Math.max(1, participants.length)) * index}deg`;
    orbital.append(el("span", { className: "orbit-symbol", style: `--angle:${angle};--character:${safeColor(character.color)};--character-soft:${safeColor(character.color)}33`, text: character.symbol || "◇" }));
  });
  return el("section", { className: "page preparation-page", "aria-labelledby": "preparation-title", dataset: { preparationRoot: "true", maxStage: String(view.activeStep) } }, [
    orbital,
    el("div", { className: "preparation-copy" }, [
      el("p", { className: "eyebrow", text: "O limiar se abre" }),
      el("h1", { id: "preparation-title", text: "O conselho desperta" }),
      el("p", { className: "muted", text: "As vozes se reúnem além do véu. Quando o círculo estiver completo, o conselho começará." }),
      el("p", { className: "prep-incantation", text: preparationPhrases[0], "aria-hidden": "true", dataset: { prepPhrase: "true", phraseIndex: "0" } }),
      el("div", { className: "stage-list" }, preparationSteps.map((step, index) => el("div", { className: `stage-item${index < view.activeStep ? " done" : index === view.activeStep ? " active" : ""}`, dataset: { prepStage: String(index) } }, [el("span", { className: "stage-marker", text: index < view.activeStep ? "✓" : String(index + 1), dataset: { prepMarker: String(index) } }), el("span", { text: step })]))),
      el("div", { className: "real-progress" }, [el("div", { className: "progress-track", role: "progressbar", "aria-label": "Margem do Véu", "aria-valuenow": String(Math.round(view.percent)), "aria-valuemin": "0", "aria-valuemax": "100", dataset: { prepProgress: "true" } }, [el("div", { className: "progress-fill", style: `width:${view.percent}%`, dataset: { prepFill: "true" } })]), el("small", { className: "muted", text: view.summary, dataset: { prepSummary: "true" } })]),
      el("div", { className: "preparation-metrics" }, [
        metric("Vozes no limiar", view.readyTurns, "ready"), metric("Fôlego acumulado", `${view.readySeconds.toFixed(1)} s`, "seconds"), metric("Tempo entre mundos", view.latency ? `${view.latency.toFixed(1)} s` : "medindo", "latency"), metric("Entidade em vigília", view.currentCharacter, "character"),
      ]),
      button("Romper o círculo", { className: "button button-danger", onclick: stopCurrentSession }),
    ]),
  ]);
}

function preparationViewModel(progress, previousStage = -1) {
  const readyTurns = Number(valueOf(progress, "ready_turns", "turns_ready") || 0);
  const readySeconds = Number(valueOf(progress, "ready_seconds", "buffer_seconds", "audio_seconds") || 0);
  const targetTurns = Number(valueOf(progress, "minimum_ready_turns", "target_turns") || 8);
  const targetSeconds = Number(valueOf(progress, "target_seconds", "target_buffer_seconds") || 25);
  const percent = Math.min(100, Math.max(0, Math.min(readyTurns / Math.max(1, targetTurns), readySeconds / Math.max(1, targetSeconds)) * 100));
  const normalizedStage = String(valueOf(progress, "stage", "message") || "gerando_argumentos").replaceAll("_", " ").toLocaleLowerCase("pt-BR");
  let activeStep = preparationStageKeys.findIndex((key) => normalizedStage.includes(key));
  if (activeStep < 0) activeStep = Math.min(5, Math.floor(percent / 18));
  activeStep = Math.max(previousStage, activeStep);
  const currentId = valueOf(progress, "current_character_id", "current_speaker_id");
  const currentCharacter = characterById(currentId)?.name || valueOf(progress, "current_participant", "current_character", "participant", "speaker_name") || "—";
  const latency = Number(valueOf(progress, "average_generation_seconds", "ewma_generation_seconds", "generation_latency_seconds") || 0);
  const adaptive = Boolean(progress.adaptive_start) ? " · margem adaptativa" : "";
  const statusMessage = String(valueOf(progress, "status_message", "statusMessage") || "");
  const summary = `Bufferizando: ${Math.round(percent)}%${adaptive}`;
  return { readyTurns, readySeconds, targetTurns, targetSeconds, percent, activeStep, currentCharacter, latency, summary, statusMessage };
}

function startPreparationPhraseRotation() {
  if (preparationPhraseTimer) return;
  preparationPhraseTimer = window.setInterval(() => {
    const target = app.querySelector("[data-prep-phrase]");
    if (!target || store.get().screen !== "preparing") return stopPreparationPhraseRotation();
    const next = (Number(target.dataset.phraseIndex || 0) + 1) % preparationPhrases.length;
    target.dataset.phraseIndex = String(next);
    target.textContent = preparationPhrases[next];
  }, 3000);
}

function stopPreparationPhraseRotation() {
  if (!preparationPhraseTimer) return;
  window.clearInterval(preparationPhraseTimer);
  preparationPhraseTimer = 0;
}

function updatePreparationView() {
  const root = app.querySelector("[data-preparation-root]");
  if (!root) return;
  const previousStage = Number(root.dataset.maxStage || -1);
  const view = preparationViewModel(store.get().preparation || {}, previousStage);
  root.dataset.maxStage = String(view.activeStep);
  root.querySelectorAll("[data-prep-stage]").forEach((item) => {
    const index = Number(item.dataset.prepStage);
    item.classList.toggle("done", index < view.activeStep);
    item.classList.toggle("active", index === view.activeStep);
    const marker = item.querySelector("[data-prep-marker]");
    if (marker) marker.textContent = index < view.activeStep ? "✓" : String(index + 1);
  });
  const progress = root.querySelector("[data-prep-progress]");
  const fill = root.querySelector("[data-prep-fill]");
  const summary = root.querySelector("[data-prep-summary]");
  if (progress) progress.setAttribute("aria-valuenow", String(Math.round(view.percent)));
  if (fill) fill.style.width = `${view.percent}%`;
  if (summary) summary.textContent = view.summary;
  const values = { ready: view.readyTurns, seconds: `${view.readySeconds.toFixed(1)} s`, latency: view.latency ? `${view.latency.toFixed(1)} s` : "medindo", character: view.currentCharacter };
  Object.entries(values).forEach(([key, value]) => {
    const target = root.querySelector(`[data-prep-metric="${key}"]`);
    if (target) target.textContent = String(value);
  });
}

function metric(label, value, key = "") {
  return el("div", { className: "metric" }, [el("span", { text: label }), el("strong", { text: String(value), dataset: key ? { prepMetric: key } : {} })]);
}

function renderLive() {
  const state = store.get();
  const session = state.activeSession || {};
  const status = getSessionState(session);
  const participants = participantsFor(session);
  const current = player.current;
  const currentSpeaker = current ? characterById(speakerId(current)) : null;
  const elapsedSeconds = state.transcript.reduce((total, turn) => total + Number(turn.audio_duration_ms || 0) / 1000, 0);
  const transcript = el("div", { className: "dialogue-panel", id: "dialogue", "aria-live": "polite", "aria-label": "Transcrição do debate" });
  const interventions = normalizeList(session.interventions, ["items"]).slice().sort((a, b) => Number(a.applied_from_turn || 0) - Number(b.applied_from_turn || 0));
  if (!state.transcript.length && !interventions.length) transcript.append(el("div", { className: "empty-dialogue" }, [el("div", {}, [el("p", { text: "◈" }), el("p", { text: state.recoveryNotice || "A primeira voz está prestes a atravessar o conselho." })])]));
  else {
    let interventionIndex = 0;
    state.transcript.forEach((turn) => {
      while (interventionIndex < interventions.length && Number(interventions[interventionIndex].applied_from_turn || 0) <= Number(turn.turn_number || 0)) {
        transcript.append(userIntervention(interventions[interventionIndex++]));
      }
      transcript.append(dialogueTurn(
        turn,
        characterById(speakerId(turn)),
        current?.id === (turn.id || turn.turn_id),
        canReplayTurn(turn) ? { onReplay: replaySingleTurn } : {},
      ));
    });
    while (interventionIndex < interventions.length) transcript.append(userIntervention(interventions[interventionIndex++]));
    if (state.recoveryNotice) transcript.append(raciocinioNotice(state.recoveryNotice, characterById(state.recoveryCharacterId), state.recoveryStartedAt));
  }
  const backPresent = button("Retornar ao Presente", { className: "button back-present", onclick: () => {
    scrollDialogueToBottom();
  } });
  const interventionInput = el("input", { id: "intervention-input", maxlength: "2000", placeholder: "Falar ao círculo…", "aria-label": "Sua intervenção" });
  interventionInput.value = interventionDraft;
  interventionInput.addEventListener("input", () => (interventionDraft = interventionInput.value));
  const interventionForm = el("form", { className: "intervention-form" }, [interventionInput, button("Lançar", { className: "button button-secondary", type: "submit" })]);
  interventionForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const content = interventionInput.value.trim();
    if (content.length < 2) return toast("Escreva uma intervenção antes de enviar.", "error");
    interventionInput.disabled = true;
    try {
      const applied = await api.intervene(getSessionId(), content);
      player.discardPending();
      const currentId = player.current?.id;
      const currentInterventions = normalizeList(store.get().activeSession?.interventions, ["items"]);
      const nextInterventions = applied?.id && !currentInterventions.some((item) => item.id === applied.id) ? [...currentInterventions, applied] : currentInterventions;
      store.set({ activeSession: { ...store.get().activeSession, interventions: nextInterventions }, queuedTurnIds: new Set(currentId ? [currentId] : []), interventionNotice: "O conselho recebeu sua intervenção." });
      interventionInput.value = "";
      interventionDraft = "";
    } catch (error) {
      toast(readableError(error), "error");
    } finally {
      interventionInput.disabled = false;
      interventionInput.focus();
    }
  });
  const paused = state.paused || status === "paused";
  const pauseButton = el("button", { type: "button", className: "control-button primary", "aria-label": paused ? "Retomar o Rito" : "Suspender o Rito", title: paused ? "Retomar" : "Suspender", onclick: paused ? resumeCurrentSession : pauseCurrentSession }, [icon(paused ? "play" : "pause")]);
  const muteButton = el("button", { type: "button", className: "control-button", "aria-label": state.muted ? "Restaurar as vozes" : "Silenciar as Vozes", title: state.muted ? "Restaurar as vozes" : "Silenciar", onclick: () => {
    const muted = !store.get().muted;
    player.configure({ muted });
    store.set({ muted });
  } }, [icon(state.muted ? "mute" : "volume")]);
  const volume = el("input", { type: "range", min: "0", max: "1", step: ".05", value: state.config.volume, "aria-label": "Intensidade das Vozes" });
  volume.addEventListener("input", () => {
    player.configure({ volume: Number(volume.value) });
    store.updateConfig({ volume: Number(volume.value) }, { silent: true });
  });
  const completed = status === "completed";
  const readOnly = completed || ["interrupted", "created", "stopping", "error"].includes(status);
  const replayCount = replayableTurns().length;
  const controls = readOnly
    ? el("div", { className: "live-controls" }, [
        el("div", { className: "playback-controls" }, [
          button("Voltar às Crônicas", { className: "button button-secondary", onclick: openArchive }),
          replayCount ? button("Ouvir Crônica", { className: "button-ghost", iconName: "play", onclick: replayCurrentTranscript }) : null,
        ]),
        el("span", {
          className: "muted",
          text: completed
            ? replayCount
              ? "Esta crônica foi selada e pode ser ouvida novamente enquanto as vozes locais existirem."
              : "Esta crônica foi selada e preservada localmente."
            : status === "stopping"
              ? "O conselho prepara a síntese final e sela a crônica."
              : "Este conselho foi disperso; reabra para recompor o círculo.",
        }),
        status === "stopping"
          ? null
          : resumableStates.has(status)
            ? button("Reabrir o Conselho", { iconName: "refresh", onclick: () => continueSession(getSessionId()) })
            : button("Selar em Crônica", { iconName: "download", onclick: () => downloadMarkdown(getSessionId()) }),
      ])
    : el("div", { className: "live-controls" }, [
        el("div", { className: "playback-controls" }, [pauseButton, muteButton, el("label", { className: "volume-control" }, [volume])]),
        interventionForm,
        el("div", { className: "utility-controls" }, [
          el("button", { type: "button", className: "control-button", title: "Olho do Oráculo", "aria-label": "Mostrar ou ocultar Olho do Oráculo", "aria-pressed": String(state.technicalOpen), onclick: () => store.set({ technicalOpen: !store.get().technicalOpen }) }, [icon("settings")]),
          el("button", { type: "button", className: "control-button", title: "Encerrar o Conselho", "aria-label": "Encerrar o Conselho", onclick: stopCurrentSession }, [icon("stop")]),
        ]),
      ]);
  return el("section", { className: "page live-page", "aria-labelledby": "live-title" }, [
    el("header", { className: "live-header" }, [el("div", { className: "live-topic" }, [el("p", { className: "eyebrow", text: `${state.transcript.length} / ${session.max_turns || state.config.max_turns} falas · ${formatSeconds(elapsedSeconds)}` }), el("h1", { id: "live-title", text: session.topic || state.topic })]), el("span", { className: "live-indicator" }, [el("i"), el("span", { text: completed ? "CRÔNICA · LOCAL" : "CONSELHO EM CURSO" })])]),
    el("div", { className: "council-strip", "aria-label": "Participantes" }, participants.map((character) => el("span", { className: `council-member${charId(character) === charId(currentSpeaker || {}) ? " active" : ""}`, style: `--character:${safeColor(character.color)};--character-soft:${safeColor(character.color)}22` }, [el("span", { text: character.symbol || "◇" }), el("span", { text: character.name })]))),
    state.interventionNotice ? el("div", { className: "intervention-banner", role: "status", text: state.interventionNotice }) : null,
    el("div", { className: `discussion-layout${state.technicalOpen ? " with-tech" : ""}` }, [el("div", {}, [transcript, backPresent, completed ? synthesisPanel(session.final_synthesis) : null]), technicalPanel()]),
    controls,
  ]);
}

function raciocinioNotice(message, character = null, startedAt = 0) {
  const color = safeColor(character?.color);
  const elapsed = startedAt ? `há ${formatThoughtElapsed(Date.now() - Number(startedAt))}` : "";
  return el("article", {
    className: "raciocinio-notice",
    role: "status",
    style: `--character:${color};--character-soft:${color}22`,
  }, [
    characterAvatar(character),
    el("div", { className: "turn-body" }, [
      el("div", { className: "turn-meta" }, [
        el("strong", { text: character?.name || "Raciocínio" }),
        el("span", { text: elapsed || "em andamento" }),
        el("span", { className: "voice-wave", "aria-label": "Raciocinando" }, [el("i"), el("i"), el("i"), el("i")]),
      ]),
      el("p", { text: message }),
    ]),
  ]);
}

function formatThoughtElapsed(milliseconds) {
  const total = Math.max(1, Math.floor(Number(milliseconds || 0) / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return minutes ? `${minutes}m${seconds}s` : `${seconds}s`;
}

function userIntervention(intervention) {
  return el("article", { className: "user-intervention" }, [
    el("span", { className: "user-symbol", text: "◆", "aria-hidden": "true" }),
    el("div", {}, [
      el("div", { className: "turn-meta" }, [el("strong", { text: "Você" }), el("span", { text: "Intervenção do conselho" })]),
      el("p", { text: intervention.content || "" }),
    ]),
  ]);
}

function synthesisPanel(synthesis) {
  if (!synthesis || typeof synthesis !== "object") return null;
  const sections = [
    ["Acordos", synthesis.agreements],
    ["Divergências", synthesis.disagreements],
    ["Questões abertas", synthesis.open_questions],
  ];
  const panel = el("section", { className: "panel synthesis-panel", "aria-labelledby": "synthesis-title" }, [
    el("div", { className: "panel-section" }, [
      el("p", { className: "eyebrow", text: "Memória do conselho" }),
      el("h2", { id: "synthesis-title", text: "Síntese final" }),
      el("p", { text: synthesis.summary || "A crônica foi selada sem uma síntese textual disponível." }),
    ]),
  ]);
  sections.forEach(([title, items]) => {
    if (!Array.isArray(items) || !items.length) return;
    panel.append(el("div", { className: "panel-section" }, [el("h3", { text: title }), el("ul", {}, items.map((item) => el("li", { text: String(item) })))]));
  });
  if (synthesis.most_original_moment) panel.append(el("div", { className: "panel-section" }, [el("h3", { text: "Momento mais original" }), el("p", { text: synthesis.most_original_moment })]));
  return panel;
}

function technicalPairs() {
  const state = store.get();
  const session = state.activeSession || {};
  const metrics = state.metrics || {};
  return [
    ["model", "Modelo", session.model || state.config.model || "—"], ["context", "Contexto", new Intl.NumberFormat("pt-BR").format(session.num_ctx || state.config.num_ctx)], ["state", "Estado", getSessionState(session)],
    ["ready", "Turnos prontos", valueOf(metrics, "ready_turns", "turns_ready") ?? player.pendingCount], ["buffer", "Buffer", `${Number(valueOf(metrics, "ready_seconds", "buffer_seconds") || 0).toFixed(1)} s`],
    ["ewma", "Latência EWMA", `${Number(valueOf(metrics, "ewma_generation_seconds", "average_generation_seconds") || 0).toFixed(1)} s`], ["p95", "P95", `${Number(valueOf(metrics, "p95_generation_seconds", "p95_seconds") || 0).toFixed(1)} s`],
    ["tts", "TTS médio", `${Number(valueOf(metrics, "average_tts_seconds", "tts_average_seconds") || 0).toFixed(2)} s`], ["next", "Próximo agente", characterById(valueOf(metrics, "next_agent", "next_speaker_id"))?.name || valueOf(metrics, "next_agent", "next_speaker") || "—"],
    ["tokens", "Contexto estimado", `${Number(valueOf(metrics, "estimated_context_tokens", "context_tokens") || Math.ceil(([session.topic, ...state.transcript.map((turn) => turn.speech)].join(" ").length || 0) / 3.5))} tokens`], ["summary", "Último resumo", formatDate(valueOf(metrics, "last_summary_at", "summary_updated_at"))],
    ["mode", "Modo", metrics.recovery_mode ? "recuperação" : "normal"], ["repairs", "Falhas reparadas", valueOf(metrics, "repaired_failures", "repaired_outputs", "repair_count") || 0], ["ws", "WebSocket", state.wsStatus],
  ];
}

function technicalPanel() {
  const pairs = technicalPairs();
  const list = el("dl", { className: "tech-list" });
  pairs.forEach(([key, name, value]) => list.append(el("dt", { text: technicalLabels[key] || name }), el("dd", { text: String(value), dataset: { techKey: key } })));
  return el("aside", { className: "tech-panel", "aria-label": "Olho do Oráculo" }, [el("div", { className: "tech-card" }, [el("h2", { text: "OLHO DO ORÁCULO" }), list])]);
}

function updateTechnicalPanel() {
  technicalPairs().forEach(([key, , value]) => {
    const target = document.querySelector(`[data-tech-key="${key}"]`);
    if (target) target.textContent = String(value);
  });
}

function renderArchive() {
  const sessions = store.get().sessions;
  const list = el("div", { className: "archive-list" });
  if (!sessions.length) list.append(el("div", { className: "empty-state" }, [el("strong", { text: "NENHUMA CRÔNICA FOI SELADA" }), el("span", { text: "Os conselhos encerrados aparecerão aqui." }), el("br"), button("Convocar o Conselho", { className: "button button-secondary", onclick: () => navigate("home", "inicio") })]));
  sessions.forEach((session) => {
    const id = getSessionId(session);
    const status = getSessionState(session);
    const participantNames = normalizeList(session.participants || session.characters, ["items"]).map((item) => item.name || characterById(item.character_id || item)?.name || item).filter(Boolean).join(" · ");
    const actions = [
      button("Consultar", { className: "button-ghost", onclick: () => openSavedSession(id) }),
      button("Ouvir", { className: "button-ghost", iconName: "play", onclick: () => replaySavedSession(id) }),
      button("Selar", { className: "button-ghost", iconName: "download", onclick: () => downloadMarkdown(id) }),
    ];
    if (resumableStates.has(status)) actions.push(button("Reabrir", { className: "button button-secondary", iconName: "refresh", onclick: () => continueSession(id) }));
    actions.push(el("button", { type: "button", className: "control-button", title: "Apagar dos Registros", "aria-label": `Excluir sessão ${session.topic || "sem título"}`, onclick: () => deleteSavedSession(id, session.topic) }, [icon("trash")]));
    list.append(el("article", { className: "session-card" }, [
      el("div", {}, [el("h2", { text: session.topic || "Crônica sem tema" }), el("div", { className: "session-meta" }, [el("span", { text: formatDate(session.created_at) }), el("span", { text: `${session.current_turn || session.turn_count || 0} falas` }), el("span", { text: session.model || "mente local" }), statusPill(statusLabel(status), status === "completed" ? "ok" : status === "error" ? "error" : "warn")]), participantNames ? el("p", { className: "session-participants", text: participantNames }) : null]),
      el("div", { className: "session-actions" }, actions),
    ]));
  });
  return el("section", { className: "page", "aria-labelledby": "archive-title" }, [
    el("div", { className: "page-heading" }, [el("p", { className: "eyebrow", text: "Memória local" }), el("h1", { id: "archive-title", text: "Crônicas Anteriores" }), el("p", { text: "Transcrições, intervenções, vozes e sínteses permanecem somente nesta instalação." })]),
    list,
  ]);
}

function statusLabel(status) {
  const labels = { created: "círculo traçado", preparing: "limiar aberto", ready: "conselho reunido", running: "em curso", paused: "rito suspenso", stopping: "selando", completed: "crônica selada", interrupted: "conselho disperso", error: "círculo rompido" };
  return labels[status] || status;
}

async function openArchive() {
  if (store.get().screen === "preparing") {
    toast("A preparação está em curso. Aguarde a margem inicial ou cancele a sessão antes de abrir o arquivo.", "info");
    return;
  }
  if (store.get().screen === "live" && getSessionState() === "running") await pauseCurrentSession();
  try {
    const result = await api.sessions();
    if (store.get().screen === "live") {
      player.stop();
      socket.disconnect();
    }
    store.set({ sessions: normalizeList(result, ["sessions", "items", "results"]), screen: "archive" });
    if (location.hash !== "#arquivo") history.pushState({ screen: "archive" }, "", "#arquivo");
  } catch (error) {
    toast(readableError(error), "error");
  }
}

async function openSavedSession(id) {
  try {
    const detail = sessionObject(await api.session(id));
    if (activeStates.has(getSessionState(detail))) {
      await restoreSession(id);
      return;
    }
    openSavedSessionFromDetail(detail, id);
  } catch (error) {
    toast(readableError(error), "error");
  }
}

async function replaySavedSession(id) {
  try {
    const detail = sessionObject(await api.session(id));
    if (activeStates.has(getSessionState(detail))) {
      toast("Sessão ainda ativa. Abra ou continue a sessão para ouvir sem conflito com o motor.", "info");
      return;
    }
    openSavedSessionFromDetail(detail, id);
    await replayCurrentTranscript();
  } catch (error) {
    toast(readableError(error), "error");
  }
}

function openSavedSessionFromDetail(detail, id = getSessionId(detail)) {
  const turns = turnsFrom(detail);
  player.stop();
  socket.disconnect();
  store.set({
    activeSession: detail,
    transcript: turns.filter((turn) => (turn.speech || turn.text) && turn.status !== "discarded"),
    finishedTurnIds: new Set(turns.filter((turn) => ["finished", "played", "completed"].includes(turn.status)).map((turn) => turn.id || turn.turn_id)),
    queuedTurnIds: new Set(),
    paused: false,
    playbackFocusTurnId: "",
    screen: "live",
    recoveryNotice: "",
    interventionNotice: "",
  });
  history.pushState({ screen: "live" }, "", `#sessao-${id}`);
}

async function replayCurrentTranscript() {
  const id = getSessionId();
  const turns = replayableTurns(store.get().transcript, id);
  if (!turns.length) {
    toast("Nenhuma voz local disponível para esta crônica.", "info");
    return;
  }
  const unlocked = await player.unlock();
  if (!unlocked) {
    store.set({ recoveryNotice: "O navegador bloqueou as vozes. Use Retomar para autorizar a reprodução.", paused: true });
    return;
  }
  player.stop();
  player.configure({
    volume: Number(store.get().activeSession?.settings?.volume ?? store.get().config.volume),
    rate: Number(store.get().activeSession?.settings?.playback_rate ?? store.get().config.playback_rate),
    autoPlay: true,
  });
  const ids = new Set();
  turns.forEach((turn) => {
    if (player.enqueue(turn, turn.audio_url)) ids.add(turnId(turn));
  });
  store.set({ queuedTurnIds: ids, paused: false, recoveryNotice: "" }, { silent: true });
  toast(`Reproduzindo ${turns.length} falas da crônica.`, "success");
}

async function replaySingleTurn(turn) {
  const id = getSessionId();
  const audioUrl = audioUrlForTurn(turn, id);
  if (!audioUrl || !canReplayTurn(turn)) {
    toast("Esta fala não tem voz local disponível.", "info");
    return;
  }
  const unlocked = await player.unlock();
  if (!unlocked) {
    store.set({ recoveryNotice: "O navegador bloqueou as vozes. Use Retomar para autorizar a reprodução.", paused: true });
    return;
  }
  player.stop();
  player.configure({
    volume: Number(store.get().activeSession?.settings?.volume ?? store.get().config.volume),
    rate: Number(store.get().activeSession?.settings?.playback_rate ?? store.get().config.playback_rate),
    autoPlay: true,
  });
  player.enqueue({ ...turn, audio_url: audioUrl }, audioUrl);
  store.set({ queuedTurnIds: new Set([turnId(turn)]), paused: false, recoveryNotice: "" }, { silent: true });
}

async function restoreSession(id) {
  try {
    const detail = sessionObject(await api.session(id));
    const turns = turnsFrom(detail);
    const finished = turns.filter((turn) => ["finished", "played", "completed"].includes(turn.status) || turn.finished_at);
    const ids = (detail.character_ids || normalizeList(detail.participants, ["items"]).map(charId)).map(String);
    const status = getSessionState(detail);
    const reconnect = activeStates.has(status);
    const screen = ["preparing", "ready"].includes(status) ? "preparing" : "live";
    player.stop();
    player.configure({
      volume: Number(detail.settings?.volume ?? store.get().config.volume),
      rate: Number(detail.settings?.playback_rate ?? store.get().config.playback_rate),
      autoPlay: false,
    });
    store.set({
      activeSession: detail,
      selectedIds: ids.length ? ids : store.get().selectedIds,
      transcript: finished,
      finishedTurnIds: new Set(finished.map((turn) => turn.id || turn.turn_id)),
      queuedTurnIds: new Set(),
      playbackFocusTurnId: "",
      paused: status === "paused" || status === "running",
      screen,
      metrics: detail.buffer || {},
      preparation: {
        ...store.get().preparation,
        ...(detail.buffer || {}),
        target_turns: detail.buffer_mode === "seguro" ? 10 : detail.buffer_mode === "economico" ? 5 : 8,
      },
      recoveryNotice: status === "running" ? "A página foi restaurada. Use Retomar para reautorizar a voz local." : "",
    });
    if (reconnect) socket.connect(id);
  } catch (error) {
    toast(readableError(error), "error");
    navigate("archive", "arquivo");
  }
}

async function continueSession(id) {
  try {
    await player.unlock();
    const detail = sessionObject(await api.session(id));
    const status = getSessionState(detail);
    const turns = turnsFrom(detail);
    const finished = turns.filter((turn) => ["finished", "played", "completed"].includes(turn.status) || turn.finished_at);
    const participantIds = (detail.character_ids || normalizeList(detail.characters || detail.participants, ["items"]).map((item) => item.character_id || item.id)).map(String).filter(Boolean);
    const screen = status === "paused" ? "live" : "preparing";
    player.stop();
    player.configure({ volume: Number(detail.settings?.volume ?? store.get().config.volume), rate: Number(detail.settings?.playback_rate ?? store.get().config.playback_rate), autoPlay: false });
    store.set({ activeSession: detail, transcript: finished, selectedIds: participantIds.length ? participantIds : store.get().selectedIds, finishedTurnIds: new Set(finished.map((turn) => turn.id || turn.turn_id)), queuedTurnIds: new Set(), playbackFocusTurnId: "", screen, recoveryNotice: "", interventionNotice: "" });
    history.pushState({ screen }, "", status === "paused" ? `#sessao-${id}` : `#preparacao-${id}`);
    startIssued = false;
    socket.connect(id);
    if (status === "paused") await api.resumeSession(id);
    else if (status === "ready") {
      startIssued = true;
      await api.startSession(id);
    } else await api.prepareSession(id);
  } catch (error) {
    toast(readableError(error), "error");
  }
}

async function deleteSavedSession(id, topic) {
  if (!confirm(`Apagar definitivamente a crônica “${topic || "sem título"}” e suas vozes locais?`)) return;
  try {
    await api.deleteSession(id);
    store.set({ sessions: store.get().sessions.filter((session) => getSessionId(session) !== id) });
    toast("Crônica apagada dos registros locais.", "success");
  } catch (error) {
    toast(readableError(error), "error");
  }
}

function downloadMarkdown(id) {
  const anchor = document.createElement("a");
  anchor.href = api.markdownUrl(id);
  anchor.download = "";
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
}

async function pauseCurrentSession() {
  const id = getSessionId();
  if (!id) return;
  player.pause();
  store.set({ paused: true });
  try { await api.pauseSession(id); } catch (error) { toast(readableError(error), "error"); }
}

async function resumeCurrentSession() {
  const id = getSessionId();
  if (!id) return;
  await player.unlock();
  player.configure({ autoPlay: true });
  player.resume();
  store.set({ paused: false, recoveryNotice: "", recoveryCharacterId: "", recoveryStartedAt: 0 });
  if (getSessionState() === "paused") {
    try { await api.resumeSession(id); } catch (error) { toast(readableError(error), "error"); }
  }
}

async function stopCurrentSession() {
  const id = getSessionId();
  if (!id) return navigate("home", "inicio");
  if (!confirm("Encerrar este conselho? As falas válidas serão preservadas e a síntese será gerada localmente.")) return;
  const previousStatus = getSessionState();
  try {
    player.stop();
    store.set({
      activeSession: { ...store.get().activeSession, status: "stopping" },
      recoveryNotice: "O conselho reúne as últimas ideias e prepara a síntese.",
      recoveryStartedAt: Date.now(),
    });
    if (store.get().screen === "preparing") navigate("live", `sessao-${id}`);
    const stopped = sessionObject(await api.stopSession(id));
    store.set({
      activeSession: { ...store.get().activeSession, ...stopped },
      recoveryNotice: "A síntese final foi salva no arquivo local.",
      recoveryCharacterId: "",
      recoveryStartedAt: 0,
    });
  } catch (error) {
    store.set({ activeSession: { ...store.get().activeSession, status: previousStatus } });
    toast(readableError(error), "error");
  }
}

function render() {
  const state = store.get();
  let page;
  if (state.screen === "participants") page = renderParticipants();
  else if (state.screen === "config") page = renderConfig();
  else if (state.screen === "preparing") page = renderPreparation();
  else if (state.screen === "live") page = renderLive();
  else if (state.screen === "archive") page = renderArchive();
  else page = renderHome();
  app.replaceChildren(page);
  if (state.screen === "preparing") startPreparationPhraseRotation();
  else stopPreparationPhraseRotation();
  if (state.screen === "live") {
    const status = getSessionState(state.activeSession);
    const readOnly = status === "completed" || ["interrupted", "created", "stopping", "error"].includes(status);
    if (readOnly && state.playbackFocusTurnId) scrollDialogueToTurn(state.playbackFocusTurnId);
    else scrollDialogueToBottom();
  }
}

function scrollDialogueToBottom() {
  const transcript = document.getElementById("dialogue");
  if (!transcript) return;
  transcript.scrollTop = transcript.scrollHeight;
  requestAnimationFrame(() => {
    const current = document.getElementById("dialogue");
    if (current) current.scrollTop = current.scrollHeight;
  });
}

function scrollDialogueToTurn(id) {
  if (!id) return;
  const scroll = () => {
    const item = document.querySelector(`[data-turn-id="${CSS.escape(id)}"]`);
    if (!item) return;
    item.scrollIntoView({ block: "center", behavior: "smooth" });
  };
  requestAnimationFrame(() => {
    scroll();
    requestAnimationFrame(scroll);
  });
}

function updateSpeechHighlight(turn, currentTime = 0, duration = 0) {
  const id = turnId(turn);
  if (!id) return;
  const item = document.querySelector(`[data-turn-id="${CSS.escape(id)}"]`);
  if (!item) return;
  const blocks = [...item.querySelectorAll("[data-speech-block]")];
  if (!blocks.length) return;
  const safeDuration = Number(duration) > 0 ? Number(duration) : Number(turn.audio_duration_ms || 0) / 1000;
  const progress = safeDuration > 0 ? Math.min(0.999, Math.max(0, Number(currentTime || 0) / safeDuration)) : 0;
  const activeIndex = Math.min(blocks.length - 1, Math.floor(progress * blocks.length));
  blocks.forEach((block, index) => {
    block.classList.toggle("spoken", index < activeIndex);
    block.classList.toggle("speaking-now", index === activeIndex);
  });
}

function clearSpeechHighlight(turn) {
  const id = turnId(turn);
  if (!id) return;
  const item = document.querySelector(`[data-turn-id="${CSS.escape(id)}"]`);
  if (!item) return;
  item.querySelectorAll("[data-speech-block]").forEach((block) => {
    block.classList.remove("speaking-now");
    block.classList.add("spoken");
  });
}

function openCharacterModal(character, duplicate = false) {
  const editing = Boolean(character && (character.custom || character.is_custom) && !duplicate);
  const tts = character?.tts || {};
  const modal = el("div", { className: "modal-backdrop", role: "presentation" });
  const dialog = el("section", { className: "modal modal-large", role: "dialog", "aria-modal": "true", "aria-labelledby": "character-modal-title" });
  const name = el("input", { maxlength: "80", required: "true", value: duplicate ? `${character.name} — variação` : character?.name || "" }); name.value = duplicate ? `${character.name} — variação` : character?.name || "";
  const symbol = el("input", { maxlength: "4", required: "true", value: character?.symbol || "◇" }); symbol.value = character?.symbol || "◇";
  const category = el("select", {}, filters.slice(1).map((item) => el("option", { value: item, text: item })));
  category.value = character?.categories?.[0] || character?.category || "Filosofia";
  const description = el("textarea", { maxlength: "400", required: "true" }); description.value = character?.short_description || character?.description || "";
  const prompt = el("textarea", { maxlength: "2000", required: "true" }); prompt.value = character?.agent_prompt || character?.prompt || "";
  const avatarPath = el("input", { maxlength: "300", value: character?.avatar_path || character?.avatar_url || "" }); avatarPath.value = character?.avatar_path || character?.avatar_url || "";
  const visualDescription = el("textarea", { maxlength: "500" }); visualDescription.value = character?.visual_description || "";
  const visualTags = el("input", { maxlength: "400", value: (character?.visual_tags || []).join(", ") }); visualTags.value = (character?.visual_tags || []).join(", ");
  const negativeNotes = el("input", { maxlength: "400", value: (character?.avatar_negative_notes || []).join(", ") }); negativeNotes.value = (character?.avatar_negative_notes || []).join(", ");
  const color = el("input", { type: "color", value: safeColor(character?.color) }); color.value = safeColor(character?.color);
  const colorText = el("input", { pattern: "#[0-9A-Fa-f]{6}", value: safeColor(character?.color) }); colorText.value = safeColor(character?.color);
  color.addEventListener("input", () => (colorText.value = color.value)); colorText.addEventListener("input", () => { if (/^#[0-9a-f]{6}$/i.test(colorText.value)) color.value = colorText.value; });
  const voice = el("input", { maxlength: "40", value: tts.voice || "pt-br+m1" }); voice.value = tts.voice || "pt-br+m1";
  const speed = el("input", { type: "number", min: "80", max: "300", value: tts.speed || 150 });
  const pitch = el("input", { type: "number", min: "0", max: "99", value: tts.pitch ?? 40 });
  const amplitude = el("input", { type: "number", min: "0", max: "200", value: tts.amplitude ?? 150 });
  const gap = el("input", { type: "number", min: "0", max: "100", value: tts.gap ?? 5 });
  const formError = el("p", { className: "error-text", role: "alert" });
  const close = () => modal.remove();
  const payload = () => ({
    name: name.value.trim(), symbol: symbol.value.trim(), categories: [category.value], tradition: category.value,
    short_description: description.value.trim(), argumentative_style: character?.argumentative_style || "Perspectiva personalizada",
    agent_prompt: prompt.value.trim(), preferred_concepts: character?.preferred_concepts || [], avoid: character?.avoid || [], participation_weight: 1,
    avatar_path: avatarPath.value.trim(),
    avatar_url: avatarPath.value.trim(),
    visual_description: visualDescription.value.trim(),
    visual_tags: visualTags.value.split(",").map((item) => item.trim()).filter(Boolean),
    avatar_negative_notes: negativeNotes.value.split(",").map((item) => item.trim()).filter(Boolean),
    color: colorText.value.toUpperCase(), tts: { voice: voice.value.trim(), speed: Number(speed.value), pitch: Number(pitch.value), amplitude: Number(amplitude.value), gap: Number(gap.value) },
  });
  const validate = (data) => {
    if (data.name.length < 2) return "O nome precisa ter pelo menos 2 caracteres.";
    if (!data.symbol) return "Escolha um símbolo curto.";
    if (data.short_description.length < 10) return "A descrição precisa ter pelo menos 10 caracteres.";
    if (data.agent_prompt.length < 20) return "A essência precisa descrever o raciocínio em pelo menos 20 caracteres.";
    if (!/^#[0-9A-F]{6}$/.test(data.color)) return "A cor deve usar o formato #RRGGBB.";
    if (!/^pt(?:-br)?(?:\+[a-z][0-9]?)?$/i.test(data.tts.voice)) return "Use uma voz como pt-br+m1, pt-br+f2 ou pt.";
    if (data.tts.speed < 80 || data.tts.speed > 300 || data.tts.pitch < 0 || data.tts.pitch > 99 || data.tts.amplitude < 0 || data.tts.amplitude > 200 || data.tts.gap < 0 || data.tts.gap > 100) return "Revise os limites numéricos do perfil de voz.";
    return "";
  };
  const test = async (control) => {
    const data = payload(); const invalid = validate(data); if (invalid) { formError.textContent = invalid; return; }
    control.disabled = true;
    try {
      await player.unlock();
      const url = await api.previewVoice({ character: data, name: data.name, tts: data.tts });
      if (!url) throw new Error("A prévia não retornou voz.");
      await new Audio(url).play();
    } catch (error) { formError.textContent = readableError(error); } finally { control.disabled = false; }
  };
  const save = async (control) => {
    const data = payload(); const invalid = validate(data); if (invalid) { formError.textContent = invalid; return; }
    control.disabled = true;
    try {
      if (editing) await api.updateCustomCharacter(charId(character), data); else await api.createCustomCharacter(data);
      await refreshCharacters(); close(); toast(editing ? "Arquétipo atualizado." : "Arquétipo criado no catálogo local.", "success");
    } catch (error) { formError.textContent = readableError(error); } finally { control.disabled = false; }
  };
  const closeButton = el("button", { type: "button", className: "modal-close", "aria-label": "Fechar", onclick: close }, [icon("close")]);
  const testButton = button("Ouvir a Voz", { className: "button button-secondary" }); testButton.addEventListener("click", () => test(testButton));
  const generateAvatarButton = button("Moldar Semblante", { className: "button button-secondary" });
  generateAvatarButton.addEventListener("click", async () => {
    if (!character?.id) return formError.textContent = "Sele o arquétipo antes de moldar o semblante.";
    if (!confirm("Gerar avatar com IA usa a API paga configurada no backend. Continuar?")) return;
    generateAvatarButton.disabled = true;
    try {
      const result = await api.generateAvatar(charId(character), false);
      const generated = result?.avatar_path || result?.character?.avatar_path;
      if (generated) avatarPath.value = generated;
      await refreshCharacters();
      toast("Semblante moldado e salvo localmente.", "success");
    } catch (error) {
      formError.textContent = readableError(error);
    } finally {
      generateAvatarButton.disabled = false;
    }
  });
  const saveButton = button(editing ? "Selar Alterações" : "Selar Arquétipo"); saveButton.addEventListener("click", () => save(saveButton));
  const actions = [testButton];
  if (editing) actions.push(generateAvatarButton);
  if (editing) actions.push(button("Apagar dos Registros", { className: "button button-danger", onclick: async () => {
    if (!confirm(`Excluir o personagem personalizado “${character.name}”?`)) return;
    try { await api.deleteCustomCharacter(charId(character)); store.setSelected(store.get().selectedIds.filter((id) => id !== charId(character)), { silent: true }); await refreshCharacters(); close(); toast("Arquétipo apagado.", "success"); } catch (error) { formError.textContent = readableError(error); }
  } }));
  actions.push(button("Abandonar Ritual", { className: "button-ghost", onclick: close }), saveButton);
  dialog.append(
    el("div", { className: "modal-header" }, [el("div", {}, [el("p", { className: "eyebrow", text: editing ? "Arquétipo local" : duplicate ? "Duplicar interpretação" : "Nova entidade" }), el("h2", { id: "character-modal-title", text: editing ? `Forjar ${character.name}` : "Forjar Arquétipo" })]), closeButton]),
    el("div", { className: "form-grid" }, [field("Nome pelo qual será chamado", name), field("Símbolo", symbol, "Um caractere Unicode ou símbolo curto."), field("Categoria", category), field("Cor", el("div", { className: "color-input-row" }, [color, colorText])), field("Descrição", description), field("Essência e modo de pensar", prompt, "Defina como a voz raciocina; não escreva uma fala pronta.")]),
    el("h3", { text: "Semblante" }),
    el("p", { className: "muted", text: "A geração por IA é opcional, paga e só usa a chave configurada no backend. Você também pode informar manualmente um caminho local iniciado por /static/." }),
    el("div", { className: "form-grid" }, [field("Caminho/URL do semblante", avatarPath, "Ex.: /static/assets/avatars/128/personagem.png"), field("Semblante", visualDescription, "Traços físicos e roupa, sem prompt de diálogo."), field("Marcas visuais", visualTags, "Separadas por vírgula."), field("Evitar no semblante", negativeNotes, "Separados por vírgula.")]),
    el("h3", { text: "Perfil de voz" }),
    el("div", { className: "form-grid" }, [field("Voz / variante", voice), field("Velocidade", speed), field("Tom", pitch), field("Amplitude", amplitude), field("Pausa", gap)]),
    formError,
    el("div", { className: "modal-actions" }, actions),
  );
  modal.append(dialog); modalRoot.append(modal); name.focus();
  modal.addEventListener("click", (event) => { if (event.target === modal) close(); });
  dialog.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
}

async function openSettingsModal() {
  let settings = {};
  try { settings = (await api.settings()) || {}; } catch (error) { toast(readableError(error), "error"); }
  const modal = el("div", { className: "modal-backdrop" });
  const dialog = el("section", { className: "modal", role: "dialog", "aria-modal": "true", "aria-labelledby": "settings-title" });
  const close = () => modal.remove();
  const ollama = el("input", { value: settings.ollama_base_url || "http://127.0.0.1:11434" }); ollama.value = settings.ollama_base_url || "http://127.0.0.1:11434";
  const model = el("input", { value: settings.ollama_model || "" }); model.value = settings.ollama_model || "";
  const espeak = el("input", { value: settings.espeak_path || "" }); espeak.value = settings.espeak_path || "";
  const detailed = el("input", { type: "checkbox", checked: Boolean(settings.detailed_logs) });
  const error = el("p", { className: "error-text", role: "alert" });
  const saveButton = button("Selar Configurações");
  saveButton.addEventListener("click", async () => {
    const url = ollama.value.trim();
    if (!/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?\/?$/i.test(url)) { error.textContent = "Por segurança, o Ollama deve apontar para 127.0.0.1 ou localhost."; return; }
    saveButton.disabled = true;
    try {
      const result = await api.updateSettings({ ollama_base_url: url.replace(/\/$/, ""), ollama_model: model.value.trim(), espeak_path: espeak.value.trim(), detailed_logs: detailed.checked });
      close();
      toast(result?.restart_required ? "Configurações salvas. Reinicie o servidor para aplicá-las." : "Configurações locais salvas.", "success", 6500);
    } catch (reason) { error.textContent = readableError(reason); } finally { saveButton.disabled = false; }
  });
  dialog.append(el("div", { className: "modal-header" }, [el("div", {}, [el("p", { className: "eyebrow", text: "Preparar o rito" }), el("h2", { id: "settings-title", text: "Configurações locais" })]), el("button", { type: "button", className: "modal-close", "aria-label": "Fechar", onclick: close }, [icon("close")])]), field("Endereço do Oráculo", ollama, "Somente endereços locais são aceitos pela interface."), field("Mente preferida", model, "Deixe vazio para seleção automática."), field("Caminho das vozes", espeak, "Deixe vazio para detecção automática."), el("div", { className: "switch-row" }, [el("div", {}, [el("strong", { text: "Registros detalhados" }), el("br"), el("small", { className: "muted", text: "Desligado por padrão para preservar intervenções privadas." })]), detailed]), error, el("div", { className: "modal-actions" }, [button("Abandonar Ritual", { className: "button-ghost", onclick: close }), saveButton]));
  modal.append(dialog); modalRoot.append(modal); ollama.focus(); modal.addEventListener("click", (event) => { if (event.target === modal) close(); }); dialog.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
}

async function refreshCharacters() {
  const result = await api.characters();
  store.set({ characters: normalizeList(result, ["characters", "items", "results"]) });
}

async function refreshStatus() {
  const [healthResult, modelsResult] = await Promise.allSettled([api.health(), api.models()]);
  store.set({ health: healthResult.status === "fulfilled" ? healthResult.value : null, models: modelsResult.status === "fulfilled" ? normalizeList(modelsResult.value, ["models", "items"]) : [] });
}

function revealTurn(turn) {
  const id = turn.id || turn.turn_id;
  if (!id || store.get().transcript.some((item) => (item.id || item.turn_id) === id)) return;
  store.set({ transcript: [...store.get().transcript, turn].sort((a, b) => Number(a.turn_number || 0) - Number(b.turn_number || 0)) });
}

function queueTurn(payload) {
  const turn = payload.turn || payload;
  const id = turn.id || turn.turn_id;
  const sessionId = getSessionId();
  if (!id || !sessionId || store.get().finishedTurnIds.has(id) || store.get().queuedTurnIds.has(id)) return;
  const url = payload.audio_url || turn.audio_url || api.audioUrl(sessionId, id);
  const queued = player.enqueue(turn, url);
  if (!queued) return;
  const ids = new Set(store.get().queuedTurnIds); ids.add(id);
  store.set({ queuedTurnIds: ids }, { silent: true });
  if (!store.get().config.auto_tts) revealTurn(turn);
}

socket.addEventListener("status", (event) => {
  store.set({ wsStatus: event.detail.status }, { silent: store.get().screen === "live" });
  updateTechnicalPanel();
});
socket.addEventListener("preparation_progress", (event) => {
  const payload = event.detail;
  const statusMessage = narrativeStatusMessage(payload.status_message || payload.statusMessage || "");
  const currentCharacterId = payload.current_character_id || payload.current_speaker_id || "";
  const current = store.get();
  const sameReasoning =
    current.recoveryNotice === statusMessage &&
    String(current.recoveryCharacterId || "") === String(currentCharacterId || "");
  const liveWithoutVisibleChange = current.screen === "live" && (!statusMessage || sameReasoning);
  store.set({
    preparation: { ...current.preparation, ...payload },
    metrics: { ...current.metrics, ...(payload.metrics || {}) },
    recoveryNotice: current.screen === "live" && statusMessage ? statusMessage : current.recoveryNotice,
    recoveryCharacterId: current.screen === "live" && statusMessage ? currentCharacterId : current.recoveryCharacterId,
    recoveryStartedAt: current.screen === "live" && statusMessage ? (sameReasoning && current.recoveryStartedAt ? current.recoveryStartedAt : Date.now()) : current.recoveryStartedAt,
  }, { silent: liveWithoutVisibleChange });
  if (liveWithoutVisibleChange) updateTechnicalPanel();
});
socket.addEventListener("buffer_metrics", (event) => {
  const metrics = event.detail.metrics || event.detail;
  const recovery = Boolean(valueOf(metrics, "recovery_mode", "is_recovering"));
  const current = store.get();
  const previousNotice = current.recoveryNotice;
  const recoveryNotice = recovery ? "As próximas palavras ainda estão tomando forma." : previousNotice === "As próximas palavras ainda estão tomando forma." ? "" : previousNotice;
  const preparing = current.screen === "preparing";
  const liveWithoutVisibleChange = current.screen === "live" && recoveryNotice === previousNotice;
  store.set({
    metrics: { ...current.metrics, ...metrics },
    preparation: preparing ? { ...current.preparation, ...metrics } : current.preparation,
    recoveryNotice,
    recoveryStartedAt: recoveryNotice && !current.recoveryStartedAt ? Date.now() : current.recoveryStartedAt,
  }, { silent: liveWithoutVisibleChange });
  updateTechnicalPanel();
});
socket.addEventListener("turn_ready", (event) => {
  queueTurn(event.detail);
  const notice = store.get().recoveryNotice || "";
  if (notice.includes("está raciocinando") || notice.includes("está formulando") || notice.includes("As próximas palavras")) {
    store.set({ recoveryNotice: "", recoveryCharacterId: "", recoveryStartedAt: 0 });
  }
});
socket.addEventListener("turn_updated", (event) => {
  const updated = event.detail.turn || event.detail;
  const id = updated.id || updated.turn_id;
  store.set({ transcript: store.get().transcript.map((turn) => (turn.id || turn.turn_id) === id ? { ...turn, ...updated } : turn) }, { silent: true });
});
socket.addEventListener("session_state", async (event) => {
  const payload = event.detail;
  const before = store.get();
  const incoming = sessionObject(payload.session || payload);
  const status = valueOf(incoming, "status", "state") || payload.status || payload.state;
  const turns = turnsFrom(payload);
  if (turns.length) {
    const finished = turns.filter((turn) => ["finished", "played", "completed"].includes(turn.status) || turn.finished_at);
    const currentId = player.current?.id;
    const playing = turns.filter((turn) => (turn.id || turn.turn_id) === currentId || turn.status === "playing");
    const visible = [...finished, ...playing.filter((turn) => !finished.some((item) => (item.id || item.turn_id) === (turn.id || turn.turn_id)))];
    const finishedIds = new Set([...store.get().finishedTurnIds, ...finished.map((turn) => turn.id || turn.turn_id)]);
    store.set({ transcript: visible, finishedTurnIds: finishedIds }, { silent: true });
    turns.filter((turn) => ["ready", "generated", "playing"].includes(turn.status)).forEach((turn) => queueTurn(turn));
  }
  const current = store.get();
  const nextSession = { ...current.activeSession, ...incoming, ...(status ? { status } : {}) };
  const nextMetrics = { ...current.metrics, ...(incoming.buffer || payload.buffer || {}) };
  const liveWithoutVisibleChange =
    before.screen === "live" &&
    getSessionState(current.activeSession) === (status || getSessionState(current.activeSession)) &&
    !turns.length;
  store.set({
    activeSession: nextSession,
    metrics: nextMetrics,
    paused: status === "paused",
  }, { silent: liveWithoutVisibleChange });
  if (liveWithoutVisibleChange) updateTechnicalPanel();
  if ((status === "ready" || status === "running") && store.get().screen === "preparing") {
    if (!startIssued && status === "ready") {
      startIssued = true;
      try { await api.startSession(getSessionId()); } catch (error) { startIssued = false; toast(readableError(error), "error"); return; }
    }
    navigate("live", `sessao-${getSessionId()}`);
  }
  if (status === "running") {
    const autoPlay = Boolean(store.get().activeSession?.auto_tts ?? store.get().config.auto_tts) && player.unlocked;
    player.configure({ autoPlay });
    if (autoPlay) player.resume();
    else store.set({ paused: true });
  }
});
socket.addEventListener("playback_command", (event) => {
  const command = event.detail.command || event.detail.action;
  if (command === "pause") player.pause();
  if (command === "wait") {
    store.set({ recoveryNotice: event.detail.message || "As próximas palavras ainda estão tomando forma.", recoveryStartedAt: store.get().recoveryStartedAt || Date.now() });
  }
  if (command === "start" && player.unlocked && (store.get().activeSession?.auto_tts ?? store.get().config.auto_tts)) player.resume();
  if (command === "resume" || command === "play") {
    player.resume();
    if (["buffer_recovered", "raciocinio_recuperado"].includes(event.detail.reason)) store.set({ recoveryNotice: "", recoveryCharacterId: "", recoveryStartedAt: 0 });
  }
  if (command === "stop") player.stop();
  if (command === "discard_pending") {
    player.discardPending();
    const currentId = player.current?.id;
    store.set({ queuedTurnIds: new Set(currentId ? [currentId] : []) });
  }
});
socket.addEventListener("intervention_applied", (event) => {
  const intervention = event.detail.intervention;
  const current = normalizeList(store.get().activeSession?.interventions, ["items"]);
  const interventions = intervention?.id && !current.some((item) => item.id === intervention.id) ? [...current, intervention] : current;
  store.set({ activeSession: { ...store.get().activeSession, interventions }, interventionNotice: "O conselho recebeu sua intervenção." });
});
socket.addEventListener("summary_updated", (event) => store.set({ metrics: { ...store.get().metrics, last_summary_at: event.detail.updated_at || new Date().toISOString() } }));
socket.addEventListener("session_completed", (event) => {
  player.stop({ clearQueue: false });
  store.set({ activeSession: { ...store.get().activeSession, ...(event.detail.session || {}), final_synthesis: event.detail.synthesis || store.get().activeSession?.final_synthesis, status: "completed" }, recoveryNotice: "A síntese final foi salva no arquivo local.", recoveryCharacterId: "", recoveryStartedAt: 0 });
  toast("A crônica foi selada.", "success");
});
socket.addEventListener("warning", (event) => {
  const message = narrativeStatusMessage(event.detail.message || "O círculo encontrou uma condição incomum.");
  const currentId = store.get().preparation?.current_character_id || store.get().metrics?.next_agent || "";
  if (event.detail.code === "BUFFER_STARVATION") store.set({ recoveryNotice: "As próximas palavras ainda estão tomando forma.", recoveryCharacterId: currentId, recoveryStartedAt: store.get().recoveryStartedAt || Date.now() });
  else store.set({ recoveryNotice: message, recoveryCharacterId: currentId, recoveryStartedAt: Date.now() });
});
socket.addEventListener("error", (event) => toast(event.detail.message || "Falha na sessão local.", "error", 6500));

player.addEventListener("turnstarted", (event) => {
  const turn = event.detail.turn;
  revealTurn(turn);
  const id = turnId(turn);
  if (id) store.set({ playbackFocusTurnId: id });
  updateSpeechHighlight(turn, 0, Number(turn.audio_duration_ms || 0) / 1000);
  socket.send("turn_started", { turn_id: turn.id || turn.turn_id, turn_number: turn.turn_number });
});
player.addEventListener("turnfinished", (event) => {
  const turn = event.detail.turn; const id = turn.id || turn.turn_id;
  clearSpeechHighlight(turn);
  const finished = new Set(store.get().finishedTurnIds); finished.add(id);
  store.set({ finishedTurnIds: finished, queuedTurnIds: new Set([...store.get().queuedTurnIds].filter((item) => item !== id)) });
  socket.send("turn_finished", { turn_id: id, turn_number: turn.turn_number });
});
player.addEventListener("progress", (event) => {
  updateSpeechHighlight(event.detail.turn, event.detail.currentTime, event.detail.duration);
});
player.addEventListener("blocked", () => {
  store.set({ recoveryNotice: "O navegador bloqueou o áudio. Use Continuar para autorizar a reprodução.", paused: true });
  toast("O navegador bloqueou as vozes automáticas. Pressione Retomar.", "error");
});
player.addEventListener("audioerror", (event) => {
  const turn = event.detail.turn || {};
  const id = turn.id || turn.turn_id;
  revealTurn(turn);
  const finished = new Set(store.get().finishedTurnIds); finished.add(id);
  store.set({ finishedTurnIds: finished, queuedTurnIds: new Set([...store.get().queuedTurnIds].filter((item) => item !== id)), playbackFocusTurnId: "" });
  socket.send("turn_started", { turn_id: id, audio_error: true });
  socket.send("turn_finished", { turn_id: id, audio_error: true });
  toast("Uma voz não pôde ser reproduzida; a fala foi preservada em texto e o debate continuou.", "error");
});

document.getElementById("brand-home").addEventListener("click", async () => {
  if (store.get().screen === "preparing") {
    toast("A preparação está em curso. Cancele-a antes de voltar ao início.", "info");
    return;
  }
  if (store.get().screen === "live" && getSessionState() === "running") await pauseCurrentSession();
  if (store.get().screen === "live") {
    player.stop();
    socket.disconnect();
  }
  navigate("home", "inicio");
});
document.getElementById("nav-sessions").addEventListener("click", openArchive);
document.getElementById("nav-settings").addEventListener("click", openSettingsModal);
window.addEventListener("popstate", async () => {
  const hash = location.hash;
  const sessionMatch = hash.match(/^#sessao-([0-9a-f-]{36})$/i);
  const preparationMatch = hash.match(/^#preparacao-([0-9a-f-]{36})$/i);
  if (sessionMatch || preparationMatch) {
    await restoreSession((sessionMatch || preparationMatch)[1]);
    return;
  }
  if (store.get().screen === "live" && getSessionState() === "running") await pauseCurrentSession();
  if (store.get().screen === "live") {
    player.stop();
    socket.disconnect();
  }
  if (hash === "#arquivo") await openArchive();
  else if (hash === "#participantes") store.set({ screen: "participants" });
  else if (hash === "#configuracao") store.set({ screen: "config" });
  else store.set({ screen: "home" });
});

async function initialize() {
  render();
  const [healthResult, modelsResult, charactersResult] = await Promise.allSettled([api.health(), api.models(), api.characters()]);
  const models = modelsResult.status === "fulfilled" ? normalizeList(modelsResult.value, ["models", "items", "results"]) : [];
  const characters = charactersResult.status === "fulfilled" ? normalizeList(charactersResult.value, ["characters", "items", "results"]) : [];
  const configModel = store.get().config.model;
  const modelNames = models.map((model) => typeof model === "string" ? model : model.name || model.model);
  const shouldUpgradeLegacySmallModel = !store.get().config.model_user_selected
    && configModel === "qwen3:0.6b"
    && modelNames.includes("qwen3:1.7b")
    && modelNames[0] === "qwen3:1.7b";
  if ((!configModel || shouldUpgradeLegacySmallModel) && modelNames[0]) {
    store.updateConfig({ model: modelNames[0] }, { silent: true });
  }
  const characterIds = new Set(characters.map(charId));
  store.set({
    health: healthResult.status === "fulfilled" ? healthResult.value : null,
    models,
    characters,
    selectedIds: store.get().selectedIds.filter((id) => characterIds.has(id)),
  }, { persist: true });
  if (healthResult.status === "rejected") toast("Não foi possível consultar os serviços locais.", "error");
  if (charactersResult.status === "rejected") toast("O catálogo de personagens não pôde ser carregado.", "error");
  const sessionMatch = location.hash.match(/^#sessao-([0-9a-f-]{36})$/i);
  const preparationMatch = location.hash.match(/^#preparacao-([0-9a-f-]{36})$/i);
  if (sessionMatch) await restoreSession(sessionMatch[1]);
  else if (preparationMatch) await restoreSession(preparationMatch[1]);
  else if (location.hash === "#arquivo") await openArchive();
  else if (location.hash === "#participantes") store.set({ screen: "participants" });
  else if (location.hash === "#configuracao") store.set({ screen: "config" });
}

initialize();
