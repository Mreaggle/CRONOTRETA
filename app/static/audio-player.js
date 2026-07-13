const SILENT_WAV =
  "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";

export class CouncilAudioPlayer extends EventTarget {
  constructor() {
    super();
    this.audio = new Audio();
    this.audio.preload = "auto";
    this.queue = [];
    this.current = null;
    this.unlocked = false;
    this.pausedByUser = false;
    this.autoPlay = true;
    this.audio.volume = 0.85;

    this.audio.addEventListener("ended", () => this.#finishCurrent());
    this.audio.addEventListener("error", () => {
      if (!this.current) return;
      const turn = this.current;
      this.current = null;
      this.dispatchEvent(new CustomEvent("audioerror", { detail: { turn } }));
      this.#playNext();
    });
    this.audio.addEventListener("timeupdate", () => {
      if (!this.current) return;
      this.dispatchEvent(
        new CustomEvent("progress", {
          detail: { turn: this.current, currentTime: this.audio.currentTime, duration: this.audio.duration || 0 },
        }),
      );
    });
  }

  async unlock() {
    if (this.unlocked) return true;
    const oldVolume = this.audio.volume;
    this.audio.volume = 0;
    this.audio.src = SILENT_WAV;
    try {
      await this.audio.play();
      this.audio.pause();
      this.audio.currentTime = 0;
      this.unlocked = true;
    } catch {
      this.unlocked = false;
    } finally {
      this.audio.volume = oldVolume;
      this.audio.removeAttribute("src");
      this.audio.load();
    }
    return this.unlocked;
  }

  configure({ volume, rate, muted, autoPlay } = {}) {
    if (Number.isFinite(Number(volume))) this.audio.volume = Math.max(0, Math.min(1, Number(volume)));
    if (Number.isFinite(Number(rate))) this.audio.playbackRate = Math.max(0.7, Math.min(1.5, Number(rate)));
    if (typeof muted === "boolean") this.audio.muted = muted;
    if (typeof autoPlay === "boolean") this.autoPlay = autoPlay;
  }

  enqueue(turn, url) {
    const id = turn?.id || turn?.turn_id;
    if (!id || !url || this.current?.id === id || this.queue.some((item) => item.turn.id === id)) return false;
    this.queue.push({ turn: { ...turn, id }, url });
    this.queue.sort((a, b) => (a.turn.turn_number || 0) - (b.turn.turn_number || 0));
    if (this.autoPlay && !this.pausedByUser) this.#playNext();
    return true;
  }

  async #playNext() {
    if (this.current || this.pausedByUser || !this.autoPlay || !this.queue.length) return;
    const item = this.queue.shift();
    this.current = item.turn;
    this.audio.src = item.url;
    this.audio.load();
    try {
      await this.audio.play();
      this.dispatchEvent(new CustomEvent("turnstarted", { detail: { turn: item.turn } }));
    } catch (error) {
      this.current = null;
      this.queue.unshift(item);
      this.dispatchEvent(new CustomEvent("blocked", { detail: { error } }));
    }
  }

  #finishCurrent() {
    if (!this.current) return;
    const turn = this.current;
    this.current = null;
    this.audio.removeAttribute("src");
    this.dispatchEvent(new CustomEvent("turnfinished", { detail: { turn } }));
    this.#playNext();
  }

  pause() {
    this.pausedByUser = true;
    if (!this.audio.paused) this.audio.pause();
  }

  resume() {
    this.pausedByUser = false;
    if (this.current && this.audio.src) {
      this.audio.play().catch((error) => this.dispatchEvent(new CustomEvent("blocked", { detail: { error } })));
    } else this.#playNext();
  }

  stop({ clearQueue = true } = {}) {
    this.audio.pause();
    this.current = null;
    this.audio.removeAttribute("src");
    this.audio.load();
    this.pausedByUser = false;
    if (clearQueue) this.queue = [];
  }

  discardPending() {
    this.queue = [];
  }

  get pendingCount() {
    return this.queue.length;
  }
}
