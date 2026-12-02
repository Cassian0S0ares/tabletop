// Conexão em tempo real com a mesa (§7 da especificação).
//  - Ao conectar, o servidor manda um snapshot; o cliente troca o estado inteiro por ele.
//  - Eventos persistentes trazem `seq`: aplicados em ordem; repetidos são ignorados; lacuna
//    que não se fecha em instantes pede um snapshot novo (sync.request).
//  - Comandos (item.grab, item.move…) levam um id e esperam `ack`/`error` com reply_to.
//  - Reconexão automática: 0,5 s, 1 s, 2 s, 4 s, 8 s, depois 15 s, com ±20% de variação.
//  - Ping a cada 25 s; sem pong em 10 s a conexão é dada como morta.

const BACKOFF = [500, 1000, 2000, 4000, 8000, 15000];
const PING_EVERY = 25000;
const PONG_TIMEOUT = 10000;
const COMMAND_TIMEOUT = 10000;
const GAP_WAIT = 400; // ms esperando um evento atrasado antes de pedir snapshot

export class LiveError extends Error {
  constructor(code, message, detail = {}) {
    super(message || code);
    this.code = code;
    this.detail = detail || {};
  }
}

/** UUID v4. crypto.randomUUID só existe em HTTPS/localhost; no celular pela rede local, não. */
export function uuid() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const hex = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/**
 * handlers:
 *   onSnapshot(snapshot)  estado completo (conexão, reconexão, lacuna, troca de mapa)
 *   onEvent(msg)          evento persistente, já em ordem de seq
 *   onEphemeral(msg)      arrasto, presença, grabbed/released
 *   onStatus(status, info) "connecting" | "online" | "reconnecting" | "offline" | "closed"
 */
export function createLive(url, handlers) {
  let socket = null;
  let attempt = 0;
  let retryTimer = null;
  let pingTimer = null;
  let pongTimer = null;
  let gapTimer = null;
  let stopped = false;
  let seq = null; // null até chegar um snapshot: eventos soltos antes disso não valem
  let status = null;
  const pending = new Map(); // id do comando -> { resolve, reject, timer }
  const early = new Map(); // seq -> evento que chegou antes do anterior

  function setStatus(next, info = "") {
    if (status === next) return;
    status = next;
    handlers.onStatus(next, info);
  }

  function open() {
    clearTimeout(retryTimer);
    retryTimer = null;
    if (stopped || socket) return;
    const ws = new WebSocket(url);
    socket = ws;
    if (status !== "reconnecting" && status !== "offline") setStatus("connecting");
    ws.onopen = () => {
      if (ws !== socket) return;
      attempt = 0;
      clearInterval(pingTimer);
      pingTimer = setInterval(ping, PING_EVERY);
    };
    ws.onmessage = (event) => {
      if (ws !== socket) return;
      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch {
        return;
      }
      receive(msg);
    };
    ws.onclose = (event) => {
      if (ws === socket) lost(event.code);
    };
  }

  function ping() {
    if (socket?.readyState !== 1) return;
    send({ type: "ping" });
    clearTimeout(pongTimer);
    pongTimer = setTimeout(drop, PONG_TIMEOUT);
  }

  /** Abandona a conexão atual na hora (sem esperar o navegador perceber a queda). */
  function drop() {
    const ws = socket;
    if (!ws) return;
    ws.onclose = ws.onmessage = ws.onopen = null;
    try {
      ws.close();
    } catch {
      /* já fechada */
    }
    lost(1006);
  }

  function lost(code) {
    socket = null;
    seq = null;
    early.clear();
    clearInterval(pingTimer);
    clearTimeout(pongTimer);
    clearTimeout(gapTimer);
    gapTimer = null;
    // Comandos sem resposta ficam "desconhecidos": o snapshot da reconexão dirá o que valeu.
    for (const [id, p] of pending) {
      clearTimeout(p.timer);
      p.reject(new LiveError("disconnected", "A conexão caiu. Confira o mapa e tente de novo."));
      pending.delete(id);
    }
    if (code === 4401) {
      stopped = true;
      setStatus("closed", "Sua sessão expirou.");
      location.reload(); // leva ao login
      return;
    }
    if (code === 4403 || code === 4404) {
      stopped = true;
      setStatus("closed", code === 4403 ? "Você não participa mais desta mesa." : "Esta mesa não existe mais.");
      return;
    }
    if (stopped) return;
    const base = code === 4429 ? BACKOFF[BACKOFF.length - 1] : BACKOFF[Math.min(attempt, BACKOFF.length - 1)];
    attempt += 1;
    setStatus(navigator.onLine === false ? "offline" : "reconnecting");
    retryTimer = setTimeout(open, base * (0.8 + Math.random() * 0.4));
  }

  function receive(msg) {
    clearTimeout(pongTimer); // qualquer mensagem prova que a conexão está viva
    switch (msg.type) {
      case "state.snapshot":
        seq = msg.seq;
        early.clear();
        clearTimeout(gapTimer);
        gapTimer = null;
        handlers.onSnapshot(msg.payload);
        setStatus("online");
        return;
      case "ack":
      case "error": {
        const p = pending.get(msg.reply_to);
        if (!p) return;
        pending.delete(msg.reply_to);
        clearTimeout(p.timer);
        if (msg.type === "ack") p.resolve(msg.payload || {});
        else p.reject(new LiveError(msg.payload?.code, msg.payload?.message, msg.payload?.detail));
        return;
      }
      case "pong":
        return;
      case "table.closed":
        stopped = true;
        setStatus("closed", "O mestre encerrou esta mesa.");
        return;
    }
    if (typeof msg.seq === "number") persistent(msg);
    else handlers.onEphemeral(msg);
  }

  function persistent(msg) {
    if (seq === null || msg.seq <= seq) return; // antes do snapshot, ou repetido
    if (msg.seq > seq + 1) {
      early.set(msg.seq, msg); // pode ser só um atraso: espera um pouco antes de ressincronizar
      gapTimer ??= setTimeout(resync, GAP_WAIT);
      return;
    }
    apply(msg);
    while (early.has(seq + 1)) {
      const next = early.get(seq + 1);
      early.delete(seq + 1);
      apply(next);
    }
    for (const s of early.keys()) if (s <= seq) early.delete(s);
    if (!early.size) {
      clearTimeout(gapTimer);
      gapTimer = null;
    }
  }

  function apply(msg) {
    seq = msg.seq;
    handlers.onEvent(msg);
  }

  function resync() {
    gapTimer = null;
    if (!early.size) return;
    early.clear();
    send({ type: "sync.request" }); // lacuna de verdade: troca o estado por um snapshot
  }

  function send(message) {
    if (socket?.readyState !== 1) return false;
    socket.send(JSON.stringify({ v: 1, id: uuid(), payload: {}, ...message }));
    return true;
  }

  function command(type, payload) {
    if (status !== "online" || socket?.readyState !== 1) {
      return Promise.reject(new LiveError("disconnected", "Sem conexão: aguarde a reconexão."));
    }
    const id = uuid();
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new LiveError("timeout", "O servidor não respondeu. Confira o mapa."));
      }, COMMAND_TIMEOUT);
      pending.set(id, { resolve, reject, timer });
      send({ type, id, payload });
    });
  }

  function reconnectNow() {
    if (stopped) return;
    if (socket) return ping(); // parece conectado: confirma com um ping
    attempt = 0;
    open();
  }

  window.addEventListener("online", reconnectNow);
  window.addEventListener("offline", () => {
    if (!stopped) drop(); // modo avião: somente leitura já, sem esperar o ping falhar
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") reconnectNow();
  });

  setTimeout(open, 0); // depois que quem chamou terminar de montar a página

  return {
    command,
    /** Mensagem efêmera (sem resposta). Devolve false se não houver conexão. */
    send,
    online: () => status === "online",
    /** Pede um snapshot novo ao servidor. */
    sync: () => send({ type: "sync.request" }),
  };
}
