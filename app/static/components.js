const SVG_NS = "http://www.w3.org/2000/svg";

export function el(tag, attributes = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (value == null || value === false) continue;
    if (key === "className") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "checked") node.checked = Boolean(value);
    else if (key === "disabled") node.disabled = Boolean(value);
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === "dataset") Object.assign(node.dataset, value);
    else node.setAttribute(key, String(value));
  }
  const values = Array.isArray(children) ? children : [children];
  for (const child of values) {
    if (child == null) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function icon(name, label = "") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", label ? "false" : "true");
  if (label) svg.setAttribute("aria-label", label);
  const paths = {
    play: "M8 5v14l11-7z",
    pause: "M6 5h4v14H6zm8 0h4v14h-4z",
    stop: "M6 6h12v12H6z",
    volume: "M4 10v4h4l5 4V6L8 10H4zm11.5-1.5a5 5 0 0 1 0 7",
    mute: "M4 10v4h4l5 4V6L8 10H4zm12-1 5 6m0-6-5 6",
    archive: "M4 7h16v13H4zM3 4h18v3H3zm6 7h6",
    settings: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zm0-5v3m0 12v3M3 12h3m12 0h3M5.6 5.6l2.1 2.1m8.6 8.6 2.1 2.1m0-12.8-2.1 2.1m-8.6 8.6-2.1 2.1",
    search: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zm5 11 5 5",
    close: "M6 6l12 12M18 6 6 18",
    download: "M12 3v12m-5-5 5 5 5-5M5 20h14",
    trash: "M5 7h14M9 7V4h6v3m-8 0 1 13h8l1-13",
    edit: "M4 20h4L19 9l-4-4L4 16v4zm9-13 4 4",
    refresh: "M20 7v5h-5M4 17v-5h5m9.5-4A8 8 0 0 0 6 6m-.5 10A8 8 0 0 0 18 18",
  };
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", paths[name] || paths.play);
  path.setAttribute("fill", ["play", "pause", "stop"].includes(name) ? "currentColor" : "none");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", "1.8");
  path.setAttribute("stroke-linecap", "round");
  path.setAttribute("stroke-linejoin", "round");
  svg.append(path);
  return svg;
}

export function button(label, { className = "button", iconName, ...attributes } = {}) {
  const children = [];
  if (iconName) children.push(icon(iconName));
  children.push(el("span", { text: label }));
  return el("button", { type: "button", className, ...attributes }, children);
}

export function statusPill(label, state = "unknown") {
  return el("span", { className: `status-pill status-${state}` }, [
    el("span", { className: "status-dot", "aria-hidden": "true" }),
    el("span", { text: label }),
  ]);
}

export function characterAvatar(character, className = "turn-avatar") {
  const symbol = character?.symbol || "◇";
  const url = character?.avatar_path || character?.avatar_url || character?.image_url || character?.portrait_url || character?.avatar || "";
  const avatar = el("div", { className, "aria-hidden": "true" });
  if (!url) {
    avatar.textContent = symbol;
    return avatar;
  }
  const image = el("img", {
    src: url,
    alt: "",
    loading: "lazy",
    decoding: "async",
    onerror: () => {
      avatar.classList.add("avatar-fallback");
      avatar.replaceChildren(document.createTextNode(symbol));
    },
  });
  avatar.append(image);
  return avatar;
}

export function characterCard(character, selected, handlers = {}) {
  const color = /^#[0-9a-f]{6}$/i.test(character.color || "") ? character.color : "#b68a52";
  const card = el("article", {
    className: `character-card${selected ? " selected" : ""}`,
    dataset: { characterId: character.id || character.character_id || "" },
    style: `--character:${color};--character-soft:${color}33`,
  });
  const selector = el("input", {
    type: "checkbox",
    checked: selected,
    "aria-label": `${selected ? "Desconvocar" : "Convocar"} ${character.name}`,
    onchange: () => handlers.onToggle?.(character),
  });
  const symbol = characterAvatar(character, "character-symbol");
  const title = el("h3", { text: character.name });
  const custom = Boolean(character.custom || character.is_custom);
  const actions = el("div", { className: "card-actions" }, [
    button("Ouvir", {
      className: "text-button",
      iconName: "volume",
      "aria-label": `Ouvir prévia da voz de ${character.name}`,
      onclick: (event) => {
        event.stopPropagation();
        handlers.onPreview?.(character, event.currentTarget);
      },
    }),
    button(custom ? "Editar" : "Duplicar", {
      className: "text-button",
      iconName: "edit",
      "aria-label": `${custom ? "Editar" : "Duplicar"} ${character.name}`,
      onclick: (event) => {
        event.stopPropagation();
        handlers.onEdit?.(character, !custom);
      },
    }),
  ]);
  card.append(
    el("div", { className: "card-select" }, [selector]),
    el("div", { className: "character-heading" }, [symbol, el("div", {}, [title, el("p", { className: "eyebrow", text: character.tradition || "Interpretação procedural" })])]),
    el("p", { className: "character-description", text: character.short_description || character.description || "Personagem local personalizado." }),
    el("p", { className: "character-style", text: character.argumentative_style || "Perspectiva autoral" }),
    actions,
  );
  card.addEventListener("click", (event) => {
    if (event.target.closest("button,input")) return;
    handlers.onToggle?.(character);
  });
  return card;
}

export function dialogueTurn(turn, character, active = false, options = {}) {
  const color = /^#[0-9a-f]{6}$/i.test(character?.color || "") ? character.color : "#b68a52";
  const thinkingMs = Math.max(0, Number(turn.generation_ms || 0) + Number(turn.tts_ms || 0));
  const thoughtLabel = thinkingMs ? `Pensou por ${formatThoughtTime(thinkingMs)}` : "";
  const canReplay = typeof options.onReplay === "function";
  const speechBlocks = splitSpeechBlocks(turn.speech || turn.text || "");
  const item = el("article", {
    className: `dialogue-turn${active ? " speaking" : ""}`,
    dataset: { turnId: turn.id || turn.turn_id || "", turnNumber: turn.turn_number || "" },
    style: `--character:${color};--character-soft:${color}25`,
  });
  item.append(
    characterAvatar(character),
    el("div", { className: "turn-body" }, [
      el("div", { className: "turn-meta" }, [
        el("strong", { text: character?.name || turn.speaker_name || turn.speaker_id || "Conselheiro" }),
        el("span", { text: `Eco ${String(turn.turn_number || "—").padStart(3, "0")}` }),
        thoughtLabel ? el("span", { text: thoughtLabel }) : null,
        active ? el("span", { className: "voice-wave", "aria-label": "Falando agora" }, [el("i"), el("i"), el("i"), el("i")]) : null,
        canReplay ? button("Ouvir", {
          className: "turn-replay",
          iconName: "play",
          "aria-label": `Ouvir fala ${String(turn.turn_number || "—").padStart(3, "0")}`,
          onclick: () => options.onReplay(turn),
        }) : null,
      ]),
      el("p", { className: "turn-speech" }, speechBlocks.map((block, index) =>
        el("span", { className: "speech-block", dataset: { speechBlock: String(index) }, text: block }),
      )),
    ]),
  );
  return item;
}

function splitSpeechBlocks(text) {
  const speech = String(text || "").replace(/\s+/g, " ").trim();
  if (!speech) return [""];
  const sentences = speech.match(/[^.!?;:]+[.!?;:]?/g)?.map((item) => item.trim()).filter(Boolean) || [speech];
  const blocks = [];
  for (const sentence of sentences) {
    const words = sentence.split(/\s+/).filter(Boolean);
    if (words.length <= 14) {
      blocks.push(sentence);
      continue;
    }
    for (let index = 0; index < words.length; index += 10) {
      blocks.push(words.slice(index, index + 10).join(" "));
    }
  }
  return blocks.length ? blocks : [speech];
}

function formatThoughtTime(milliseconds) {
  const total = Math.max(1, Math.round(Number(milliseconds || 0) / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return minutes ? `${minutes}m${seconds}s` : `${seconds}s`;
}

export function toast(message, type = "info", duration = 4200) {
  const region = document.getElementById("toast-region");
  if (!region) return;
  const item = el("div", { className: `toast toast-${type}`, role: type === "error" ? "alert" : "status", text: message });
  region.append(item);
  requestAnimationFrame(() => item.classList.add("visible"));
  window.setTimeout(() => {
    item.classList.remove("visible");
    window.setTimeout(() => item.remove(), 220);
  }, duration);
}

export function field(label, control, hint = "") {
  const id = control.id || `field-${crypto.randomUUID()}`;
  control.id = id;
  const children = [el("label", { for: id, text: label }), control];
  if (hint) children.push(el("small", { text: hint }));
  return el("div", { className: "field" }, children);
}

export function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? String(value)
    : new Intl.DateTimeFormat("pt-BR", { dateStyle: "medium", timeStyle: "short" }).format(date);
}

export function formatSeconds(value) {
  const total = Math.max(0, Math.round(Number(value) || 0));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}
