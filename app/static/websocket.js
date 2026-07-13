function wsUrl(sessionId) {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${location.host}/ws/sessions/${encodeURIComponent(sessionId)}`;
}

export class SessionSocket extends EventTarget {
  constructor() {
    super();
    this.socket = null;
    this.sessionId = null;
    this.reconnectAttempt = 0;
    this.reconnectTimer = 0;
    this.closedByClient = true;
    this.outbox = [];
  }

  connect(sessionId) {
    if (!sessionId) return;
    if (this.sessionId === sessionId && [WebSocket.OPEN, WebSocket.CONNECTING].includes(this.socket?.readyState)) return;
    this.disconnect();
    this.sessionId = sessionId;
    this.closedByClient = false;
    this.#open();
  }

  #open() {
    if (this.closedByClient || !this.sessionId) return;
    this.#status("conectando");
    const socket = new WebSocket(wsUrl(this.sessionId));
    this.socket = socket;

    socket.addEventListener("open", () => {
      if (this.socket !== socket) return socket.close(1000, "conexão substituída");
      this.reconnectAttempt = 0;
      this.#status("conectado");
      this.send("client_ready", { user_agent: navigator.userAgent.slice(0, 160) });
      this.send("request_state", {});
      while (this.outbox.length) socket.send(this.outbox.shift());
    });
    socket.addEventListener("message", (event) => {
      if (this.socket !== socket) return;
      try {
        const message = JSON.parse(event.data);
        if (!message?.type) return;
        this.dispatchEvent(new CustomEvent("message", { detail: message }));
        this.dispatchEvent(new CustomEvent(message.type, { detail: message.payload || {} }));
      } catch {
        this.dispatchEvent(new CustomEvent("protocol_error", { detail: { message: "Evento inválido recebido do servidor." } }));
      }
    });
    socket.addEventListener("error", () => {
      if (this.socket === socket) this.#status("erro");
    });
    socket.addEventListener("close", () => {
      if (this.socket !== socket) return;
      this.socket = null;
      if (this.closedByClient) return this.#status("desconectado");
      this.#status("reconectando");
      const delay = Math.min(1000 * 2 ** this.reconnectAttempt, 12000);
      this.reconnectAttempt = Math.min(this.reconnectAttempt + 1, 5);
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = window.setTimeout(() => this.#open(), delay);
    });
  }

  #status(status) {
    this.dispatchEvent(new CustomEvent("status", { detail: { status } }));
  }

  send(type, payload = {}) {
    if (!this.sessionId) return false;
    const message = JSON.stringify({
      type,
      session_id: this.sessionId,
      timestamp: new Date().toISOString(),
      payload,
    });
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(message);
    else if (type !== "request_state" && type !== "client_ready") this.outbox.push(message);
    return true;
  }

  disconnect() {
    this.closedByClient = true;
    clearTimeout(this.reconnectTimer);
    this.reconnectTimer = 0;
    this.outbox = [];
    const socket = this.socket;
    this.socket = null;
    this.sessionId = null;
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1000, "navegação local");
    this.#status("desconectado");
  }
}
