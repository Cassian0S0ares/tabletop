// Caneta: desenho à mão livre sobre o mapa. Enquanto desenha, os pontos novos vão como
// mensagem efêmera (draw.live, até 15/s) para os outros verem o traço crescer; ao soltar, o
// traço inteiro vai ao servidor (draw.add) e fica guardado com o mapa até alguém apagar.

import { PALETTE } from "./areas.js";
import { h, toast } from "./dom.js";

const WIDTHS = [[0.05, "Fina"], [0.1, "Média"], [0.2, "Grossa"]]; // em quadrados (igual ao servidor)
const MAX_POINTS = 400; // limite do servidor por traço
const MIN_STEP = 0.05; // quadrados: pontos mais próximos que isso são descartados
const LIVE_INTERVAL = 66; // ms (15/s)

export function createPen(host, store, live, describe) {
  const panel = h("div", { class: "area-tool pen-tool", hidden: true, role: "dialog", "aria-label": "Caneta" });
  host.append(panel);
  const opts = { color: PALETTE[5], width: 0.1 };
  let liveBuf = null; // pontos ainda não transmitidos do traço em andamento
  let liveTimer = null;
  let liveSentAt = 0;

  const round2 = (v) => Math.round(v * 100) / 100;

  function flushLive() {
    liveTimer = null;
    if (!liveBuf?.points.length) return;
    live.send({ type: "draw.live", payload: { ...liveBuf, points: liveBuf.points.map(([x, y]) => [round2(x), round2(y)]) } });
    liveBuf = { ...liveBuf, start: false, points: [] };
    liveSentAt = Date.now();
  }

  function streamLive(point, start = false) {
    if (start) liveBuf = { start: true, color: opts.color, width: opts.width, points: [] };
    liveBuf.points.push(point);
    if (!liveTimer) liveTimer = setTimeout(flushLive, Math.max(0, LIVE_INTERVAL - (Date.now() - liveSentAt)));
  }

  function stopLive(cancel) {
    clearTimeout(liveTimer);
    liveTimer = null;
    if (cancel && liveBuf) live.send({ type: "draw.live", payload: { cancel: true } });
    liveBuf = null;
  }

  function open() {
    if (store.readOnly) return toast("Sem conexão: somente leitura até reconectar.", true);
    store.tool = "pen";
    render();
    store.changed("view");
  }

  function close() {
    if (store.tool !== "pen") return;
    store.tool = null;
    if (store.penDraft) stopLive(true);
    store.penDraft = null;
    panel.hidden = true;
    store.changed("view");
  }

  function pointer(kind, wx, wy) {
    if (kind === "down") {
      store.penDraft = { ...opts, points: [[wx, wy]] };
      streamLive([wx, wy], true);
    } else if (kind === "move" && store.penDraft) {
      const pts = store.penDraft.points;
      const [lx, ly] = pts[pts.length - 1];
      if (Math.hypot(wx - lx, wy - ly) < MIN_STEP) return;
      pts.push([wx, wy]);
      if (pts.length >= MAX_POINTS) {
        // Traço longo: envia este pedaço e continua num novo, a partir do último ponto
        stopLive(false); // o draw.add do pedaço já leva os pontos que faltavam
        send(store.penDraft);
        store.penDraft = { ...opts, points: [[wx, wy]] };
        streamLive([wx, wy], true);
      } else {
        streamLive([wx, wy]);
      }
    } else if (kind === "up" && store.penDraft) {
      stopLive(false);
      send(store.penDraft);
      store.penDraft = null;
    } else if (kind === "cancel" && store.penDraft) {
      stopLive(true); // segundo dedo (pinça) ou Esc: descarta o traço pela metade
      store.penDraft = null;
    }
    store.changed("view");
  }

  /** Traço local fica na tela (pendente) até o servidor confirmar. */
  async function send(draft) {
    const pending = { ...draft, id: `local-${Math.random()}`, pending: true };
    store.strokes.push(pending);
    try {
      const points = draft.points.map(([x, y]) => [Math.round(x * 100) / 100, Math.round(y * 100) / 100]);
      const { stroke } = await live.command("draw.add", { color: draft.color, width: draft.width, points });
      const i = store.strokes.indexOf(pending); // -1: um snapshot novo já trouxe o traço
      if (i >= 0) store.strokes.splice(i, 1, stroke);
    } catch (e) {
      store.strokes = store.strokes.filter((s) => s !== pending);
      toast(describe(e), true);
    }
    store.changed("view");
  }

  async function clear(all) {
    try {
      await live.command("draw.clear", { all });
    } catch (e) {
      toast(describe(e), true);
    }
  }

  function render() {
    panel.hidden = false;
    panel.replaceChildren(
      h("div", { class: "area-tool-body" },
        h("div", { class: "area-tool-head" },
          h("strong", {}, "Caneta"),
          h("button", { type: "button", class: "item-bar-btn", "aria-label": "Fechar", onClick: close }, "✕")),
        h("div", { class: "swatches", role: "group", "aria-label": "Cor" },
          [...PALETTE, "#ffffff", "#111111"].map((c) => h("button", { type: "button", class: "swatch", style: `background:${c}`, "aria-pressed": String(c === opts.color), "aria-label": `Cor ${c}`, onClick: () => ((opts.color = c), render()) }))),
        h("div", { class: "seg", role: "group", "aria-label": "Espessura" },
          WIDTHS.map(([w, text]) => h("button", { type: "button", "aria-pressed": String(w === opts.width), onClick: () => ((opts.width = w), render()) }, text))),
        h("p", { class: "area-tool-hint" }, "Arraste no mapa para desenhar. Dois dedos movem e dão zoom.")),
      h("div", { class: "area-tool-foot" },
        h("div", { class: "area-tool-actions" },
          h("button", { type: "button", class: "btn btn-ghost btn-sm", onClick: () => clear(false) }, "Apagar meus"),
          store.isDm && h("button", { type: "button", class: "btn btn-ghost btn-sm", onClick: () => clear(true) }, "Apagar tudo"))),
    );
  }

  /** Eventos de outras pessoas (e o "apagar" de todos, inclusive o meu). */
  function remote(msg) {
    const p = msg.payload || {};
    if (msg.type === "draw.live") {
      const cur = store.liveStrokes.get(p.by);
      if (p.cancel) store.liveStrokes.delete(p.by);
      else if (p.start || !cur) store.liveStrokes.set(p.by, { color: p.color, width: p.width, points: p.points });
      else cur.points.push(...p.points);
    } else if (msg.type === "draw.added") {
      store.liveStrokes.delete(p.stroke.by); // chegou o traço final: some a prévia
      store.strokes.push(p.stroke);
    } else if (msg.type === "draw.cleared") store.strokes = p.by ? store.strokes.filter((s) => s.by !== p.by) : [];
    store.changed("view");
  }

  return { open, close, pointer, remote, isOpen: () => store.tool === "pen" };
}
