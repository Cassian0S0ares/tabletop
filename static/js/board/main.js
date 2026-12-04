// Ponto de entrada do tabuleiro: liga estado, API, canvas, entrada e painel.
// O movimento de itens vai pelo WebSocket (live.js, com lease e confirmação); as demais
// edições vão por HTTP. Em ambos os casos as mudanças chegam a todos pelo WebSocket.

import { ApiError, createApi } from "./api.js";
import { h, toast } from "./dom.js";
import { createAreaTool } from "./areatool.js";
import { attachInput } from "./input.js";
import { createLive, LiveError } from "./live.js";
import { createPanel } from "./panel.js";
import { createPen } from "./pen.js";
import { createToolbar } from "./toolbar.js";
import { createRenderer } from "./render.js";
import { createStore } from "./state.js";

const body = document.body;
const snapshot = JSON.parse(document.getElementById("snapshot-data").textContent);
const store = createStore(snapshot);
const api = createApi(body.dataset.api.replace(/estado\/$/, ""), body.dataset.csrf);
const canvas = document.getElementById("board");
const renderer = createRenderer(canvas, store);
// Gancho de leitura para o teste ponta a ponta (scripts/e2e.mjs). Não dá acesso a nada que o
// navegador já não tenha: é o mesmo estado que a página desenha.
window.__tabletop = { store, renderer, canvas };
const panelEl = document.getElementById("panel");

function describe(error) {
  if (error instanceof ApiError || error instanceof LiveError) return error.message;
  console.error(error);
  return "Algo deu errado. Tente novamente.";
}

/** Executa uma chamada de API mostrando o erro como aviso. Devolve o resultado ou null. */
async function attempt(fn) {
  try {
    return await fn();
  } catch (error) {
    toast(describe(error), true);
    if (error instanceof ApiError && error.status === 401) location.reload();
    return null;
  }
}

// --- Tempo real (WebSocket) -------------------------------------------------------------------
// O servidor manda um snapshot ao conectar e depois os eventos com `seq` (live.js cuida da ordem,
// das lacunas e da reconexão). Sem conexão, o tabuleiro fica em somente leitura (RF-057).
const tableId = location.pathname.match(/mesas\/([0-9a-f-]{36})/)?.[1];
const wsUrl = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/mesas/${tableId}/`;
let inputCtl = null; // preenchido por attachInput, mais abaixo
let areaTool = null; // ferramenta de área, criada mais abaixo
let pen = null; // caneta, criada mais abaixo

function applyRemoteItem(item, map) {
  if (store.drag?.id === item.id || store.resize?.id === item.id) return; // eu mesmo estou mexendo
  store.remote.delete(item.id); // chegou a posição gravada: some o movimento provisório
  if (map && store.map && map.id !== store.map.id) return void live.sync();
  const current = store.items.get(item.id);
  if (current && item.version < current.version) return; // evento atrasado
  if (map && store.map && (map.cols !== store.map.cols || map.rows !== store.map.rows)) syncMap(map);
  const strip = ({ x, y, version, ...rest }) => JSON.stringify(rest);
  const structural = !current || strip(current) !== strip(item);
  store.items.set(item.id, item);
  store.changed(structural ? "data" : "view"); // só mudou a posição: não refaz o painel
}

/** Interrompe o arrasto local (o item volta à posição do servidor). */
function abortDrag(id, message) {
  if (store.drag?.id !== id) return;
  inputCtl?.abort();
  if (message) toast(message, true);
}

const live = createLive(wsUrl, {
  onSnapshot(snap) {
    const mapChanged = store.map?.id !== snap.map?.id;
    if (store.drag) inputCtl?.abort();
    store.load(snap);
    if (areaTool?.isOpen() && mapChanged) areaTool.close(false);
    if (mapChanged) pen?.close();
    if (mapChanged) renderer.fit();
    store.changed("data");
  },
  onEvent(msg) {
    const p = msg.payload || {};
    if (msg.type === "item.updated") {
      applyRemoteItem(p.item, p.map);
    } else if (msg.type === "item.deleted") {
      abortDrag(p.item_id, "O item foi removido.");
      store.remote.delete(p.item_id);
      if (store.items.has(p.item_id)) {
        store.removeItem(p.item_id);
        store.changed("data");
      }
    } else if (msg.type === "area.updated") {
      store.areas.set(p.area.id, p.area);
      store.changed("data");
    } else if (msg.type === "area.removed") {
      store.areas.delete(p.area_id);
      areaTool?.removed(p.area_id);
      store.changed("data");
    } else if (msg.type === "members.updated") {
      store.members = p.members;
      store.online = new Set(p.members.filter((m) => m.online).map((m) => m.id));
      store.changed("data");
    }
  },
  onEphemeral(msg) {
    const p = msg.payload || {};
    if (msg.type === "item.dragging") {
      const item = store.items.get(p.item_id);
      if (!item || store.drag?.id === p.item_id) return;
      const e = store.remote.get(p.item_id);
      if (e) Object.assign(e, { tx: p.x, ty: p.y });
      else store.remote.set(p.item_id, { x: item.x, y: item.y, tx: p.x, ty: p.y });
      store.changed("view");
    } else if (msg.type === "item.released") {
      if (store.remote.delete(p.item_id)) store.changed("view");
    } else if (msg.type === "item.grabbed") {
      // O mestre tomou o item que eu arrastava (C2): o arrasto é cancelado
      if (p.by !== store.me.member_id) abortDrag(p.item_id, `${store.memberName(p.by)} pegou este item.`);
    } else if (msg.type === "area.updated" && msg.transient) {
      // Alguém posicionando uma área (efêmero, sem seq): redesenha sem refazer o painel
      const isNew = !store.areas.has(p.area.id);
      store.areas.set(p.area.id, p.area);
      store.changed(isNew ? "data" : "view");
    } else if (msg.type.startsWith("draw.")) {
      pen.remote(msg);
    } else if (msg.type === "presence.update") {
      store.online = new Set(p.online);
      // Quem caiu no meio de um traço não manda o fim: some a prévia
      for (const id of store.liveStrokes.keys()) if (!store.online.has(id)) store.liveStrokes.delete(id);
      store.changed("data");
    }
  },
  onStatus(status, info) {
    store.readOnly = status !== "online";
    if (store.readOnly && store.drag) inputCtl?.abort(); // arrasto em andamento é cancelado
    // Sem conexão o servidor já descartou o preview (§3.7.6): fecha a ferramenta
    if (store.readOnly && status !== "connecting" && areaTool?.isOpen()) areaTool.close(false);
    if (store.readOnly) pen?.close();
    showConnection(status, info);
    store.changed("data");
  },
});

const STATUS_TEXT = {
  connecting: ["Conectando…", "Conectando ao servidor…"],
  online: ["Conectado", ""],
  reconnecting: ["Reconectando…", "Conexão perdida. Reconectando… (somente leitura)"],
  offline: ["Offline", "Sem internet. O mapa volta a atualizar quando a conexão voltar (somente leitura)."],
  closed: ["Desconectado", ""],
};

function showConnection(status, info) {
  const [label, banner] = STATUS_TEXT[status];
  const dot = document.getElementById("conn");
  dot.dataset.state = status;
  dot.title = label;
  dot.setAttribute("aria-label", `Conexão: ${label}`);
  const bar = document.getElementById("conn-banner");
  const text = info || banner;
  bar.hidden = !text || status === "connecting";
  bar.dataset.state = status;
  bar.querySelector("span").textContent = text;
  bar.querySelector("a").hidden = status !== "closed";
}

function renderPresence() {
  const el = document.getElementById("presence");
  const online = store.members.filter((m) => store.online.has(m.id));
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("aria-hidden", "true");
  const head = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  head.setAttribute("cx", "12");
  head.setAttribute("cy", "8");
  head.setAttribute("r", "3.25");
  const shoulders = document.createElementNS("http://www.w3.org/2000/svg", "path");
  shoulders.setAttribute("d", "M5.5 20v-1.7a6.5 6.5 0 0 1 13 0V20z");
  icon.append(head, shoulders);
  const count = document.createElement("span");
  count.textContent = String(online.length);
  el.replaceChildren(icon, count);
  el.title = online.length ? `Online: ${online.map((m) => m.display_name).join(", ")}` : "Ninguém online";
}
store.subscribe((kind) => kind === "data" && renderPresence());

// Arrasto: o caminho vai como mensagem efêmera (até 15 por segundo, sem banco); só a posição
// final é gravada, por item.move, quando a pessoa solta o item.
const DRAG_INTERVAL = 66; // ms
let dragTimer = null;
let dragPending = null;
let dragSentAt = 0;

function flushDrag() {
  dragTimer = null;
  if (!dragPending) return;
  live.send({ type: "item.drag", payload: dragPending });
  dragPending = null;
  dragSentAt = Date.now();
}

function stopDragStream() {
  clearTimeout(dragTimer);
  dragTimer = null;
  dragPending = null;
}

function syncMap(map) {
  store.map = map;
  store.maps = store.maps.map((m) => (m.id === map.id ? map : m));
}

/** Estado completo do servidor: pelo WebSocket se conectado (coerente com o `seq`), senão HTTP. */
async function reloadState() {
  if (live.online()) return live.sync();
  const snap = await attempt(() => api.state());
  if (snap) {
    store.load(snap);
    store.changed("data");
  }
  return !!snap;
}

const FIELDS = ["name", "x", "y", "w", "h", "rotation", "z", "color", "asset_id", "locked", "visible_to_players"];

const actions = {
  select(id, center = false) {
    store.selectedId = id;
    const item = store.selected();
    if (center && item) renderer.centerOn(item.x + item.w / 2, item.y + item.h / 2);
    store.changed("data");
  },

  /** Começou a arrastar: pede o *lease* (C1: se outra pessoa já arrasta, o arrasto é cancelado). */
  beginDrag(item) {
    live.command("item.grab", { item_id: item.id }).catch((error) => abortDrag(item.id, describe(error)));
  },

  /** Envia a posição durante o arrasto (no máximo 15 vezes por segundo) para os outros verem. */
  streamMove(item, x, y) {
    dragPending = { item_id: item.id, x, y };
    if (dragTimer) return;
    dragTimer = setTimeout(flushDrag, Math.max(0, DRAG_INTERVAL - (Date.now() - dragSentAt)));
  },

  /** Arrasto cancelado (Esc, queda de conexão, item tomado): solta o *lease*, nada é gravado. */
  cancelDrag(item) {
    stopDragStream();
    live.send({ type: "item.release", payload: { item_id: item.id } });
    store.changed("view");
  },

  async commitMove(item, x, y) {
    stopDragStream();
    if (Number(item.x) === x && Number(item.y) === y) return actions.cancelDrag(item);
    const previous = { x: item.x, y: item.y };
    store.pending.add(item.id); // um comando pendente por item (§7.4, item 6)
    item.x = x; // otimista; o servidor confirma ou corrige abaixo
    item.y = y;
    store.changed("view");
    try {
      const result = await live.command("item.move", { item_id: item.id, x, y, base_version: item.version });
      store.upsertItem(result.item);
    } catch (error) {
      if (error.code === "stale_version" && error.detail.current) {
        store.upsertItem(error.detail.current); // alguém mexeu antes: fica o estado do servidor
      } else if (error.code === "item_not_found") {
        store.removeItem(item.id);
      } else {
        item.x = previous.x;
        item.y = previous.y;
      }
      toast(describe(error), true);
    } finally {
      store.pending.delete(item.id);
      store.changed("data");
    }
  },

  /** Ajuste aberto a todos (tamanho, giro, camada, trava). Em falha, traz o estado do servidor. */
  async adjust(item, changes) {
    if (item.kind === "map_image") changes = { ...changes, expand_map: true }; // o mapa cresce se precisar
    store.pending.add(item.id);
    try {
      const result = await api.adjustItem(item.id, item.version, changes);
      store.upsertItem(result.item);
      if (result.map) syncMap(result.map);
    } catch (error) {
      toast(describe(error), true);
      await reloadState();
    } finally {
      store.pending.delete(item.id);
      store.changed("data");
    }
  },

  async commitResize(item, rect) {
    const before = [item.x, item.y, item.w, item.h].map(Number);
    if ([rect.x, rect.y, rect.w, rect.h].every((v, i) => v === before[i])) return;
    await actions.adjust(item, { ...rect });
  },

  commitRotate: (item, rotation) => actions.adjust(item, { rotation }),

  /** Arquivo solto no tabuleiro (ou enviado pelo botão). Sem (wx, wy), nunca cai sobre um item. */
  async dropFile(file, wx = null, wy = null) {
    if (!file || !file.type.startsWith("image/")) return toast("Solte um arquivo de imagem (PNG, JPEG ou WebP).", true);
    const target = store.isDm || wx === null ? null : renderer.hitTest(wx, wy);
    if (!target && !store.isDm) return toast("Solte a imagem sobre um token seu para usá-la nele.", true);
    if (target && !target.can_set_image) return toast("Você não pode trocar a imagem desse item.", true);

    const uploaded = await attempt(() => api.uploadAsset(file));
    if (!uploaded) return;
    const asset = uploaded.asset;
    if (!store.asset(asset.id)) store.assets.unshift(asset);

    if (target) {
      await actions.setImage(target, asset.id);
      return toast("Imagem aplicada.");
    }
    const added = await actions.createItem({
      kind: "token", name: file.name.replace(/\.[^.]+$/, "").slice(0, 60) || "Personagem",
      size: 1, asset_id: asset.id, visible: true, controllers: [],
    }, wx === null ? undefined : [wx, wy]);
    if (added) toast("Personagem adicionado.");
  },

  async convertToMap(item) {
    const result = await attempt(() => api.updateItem(item.id, item.version, { kind: "map_image" }));
    if (!result) return;
    store.upsertItem(result.item);
    syncMap(result.map);
    store.editBackground = true;
    renderer.fit();
    store.changed("data");
    toast("Imagem definida como fundo do mapa.");
  },

  /** Envia para a biblioteca. `secret`: só o mestre vê até um segredo visível usá-la. */
  async uploadAsset(file, secret = false) {
    const result = await attempt(() => api.uploadAsset(file, secret));
    if (!result) return null;
    const known = store.asset(result.asset.id);
    if (known) Object.assign(known, result.asset);
    else store.assets.unshift(result.asset);
    toast("Imagem enviada.");
    store.changed("data");
    return result.asset;
  },

  /** Abre a imagem do segredo em tela cheia (para quem enxerga o item no mapa). */
  openSecret(id) {
    const item = store.items.get(id);
    if (!item?.asset_url) return;
    document.querySelector(".secret-viewer")?.remove();
    const close = () => {
      viewer.remove();
      document.removeEventListener("keydown", onKey);
    };
    const onKey = (e) => e.key === "Escape" && close();
    const viewer = h("div", { class: "secret-viewer", role: "dialog", "aria-modal": "true", "aria-label": item.name, onClick: (e) => e.target === viewer && close() },
      h("figure", {},
        h("div", { class: "secret-viewer-head" },
          h("figcaption", {}, item.name),
          h("button", { class: "btn btn-ghost btn-sm", type: "button", "aria-label": "Fechar", onClick: close }, "✕")),
        item.asset_type === "application/pdf"
          ? [
            h("iframe", { class: "secret-pdf", src: item.asset_url, title: item.name }),
            // Celulares nem sempre mostram PDF embutido: abre no leitor do aparelho
            h("a", { class: "secret-viewer-link", href: item.asset_url, target: "_blank", rel: "noopener" }, "Abrir PDF em outra aba"),
          ]
          : h("img", { src: item.asset_url, alt: item.name })));
    document.addEventListener("keydown", onKey);
    document.body.append(viewer);
    viewer.querySelector("button").focus();
  },

  async deleteAsset(id) {
    if (!(await attempt(() => api.deleteAsset(id)))) return false;
    store.assets = store.assets.filter((a) => a.id !== id);
    store.changed("data");
    return true;
  },

  async createItem(d, [vx, vy] = renderer.viewCenterWorld()) {
    const isToken = d.kind === "token";
    const w = isToken ? d.size : Number(d.w);
    const h = isToken ? d.size : Number(d.h);
    const { cols, rows } = store.map;
    const payload = {
      kind: d.kind,
      name: d.name,
      w,
      h,
      x: d.kind === "map_image" ? 0 : Math.min(Math.max(Math.round(vx - w / 2), 0), Math.max(cols - w, 0)),
      y: d.kind === "map_image" ? 0 : Math.min(Math.max(Math.round(vy - h / 2), 0), Math.max(rows - h, 0)),
      color: d.color || "",
      asset_id: d.asset_id,
      visible_to_players: d.visible,
      controller_ids: d.kind === "map_image" ? [] : d.controllers,
    };
    const result = await attempt(() => api.createItem(payload));
    if (!result) return false;
    store.upsertItem(result.item);
    if (result.map) syncMap(result.map);
    store.selectedId = result.item.id;
    store.changed("data");
    return true;
  },

  async saveItem(item, edit) {
    const changes = {};
    for (const key of FIELDS) {
      if (String(edit[key] ?? "") !== String(item[key] ?? "")) changes[key] = edit[key];
    }
    if (String([...edit.controller_ids].sort()) !== String([...item.controller_ids].sort())) {
      changes.controller_ids = edit.controller_ids;
    }
    if (!Object.keys(changes).length) return toast("Nada para salvar.");
    const result = await attempt(() => api.updateItem(item.id, item.version, changes));
    if (result) {
      store.upsertItem(result.item);
      toast("Item salvo.");
    } else {
      await reloadState(); // provável versão desatualizada: traz o estado atual
    }
    store.changed("data");
  },

  toggleLock: (item) => actions.adjust(item, { locked: !item.locked }),

  /** Posição do item na pilha do seu tipo: { index, last } (0 = mais baixo). */
  layerInfo(item) {
    const same = store.sortedItems().filter((i) => i.kind === item.kind);
    return { same, index: same.indexOf(item), last: same.length - 1 };
  },

  /** Sobe (+1) ou desce (-1) um passo na ordem de desenho entre itens do mesmo tipo. */
  async moveLayer(item, direction) {
    const { same, index } = actions.layerInfo(item);
    const neighbor = same[index + direction];
    if (!neighbor) return;
    const z = direction > 0 ? Math.max(item.z, neighbor.z) + 1 : Math.min(item.z, neighbor.z) - 1;
    await actions.adjust(item, { z });
  },

  /** Cópia sem controladores, 1 quadrado ao lado (RF-049); a cópia fica selecionada. */
  async duplicateItem(id) {
    const result = await attempt(() => api.duplicateItem(id));
    if (!result) return;
    store.upsertItem(result.item);
    actions.select(result.item.id);
    store.changed("data");
    toast(`“${result.item.name}” criado.`);
  },

  async deleteItem(id) {
    if (!(await attempt(() => api.deleteItem(id)))) return;
    store.removeItem(id);
    store.changed("data");
  },

  /** Marca/desmarca condições do token (mestre, ou jogador no token que controla). */
  async setConditions(item, conditions) {
    const result = await attempt(() => api.setConditions(item.id, conditions, item.version));
    if (result) store.upsertItem(result.item);
    else await reloadState();
    store.changed("data");
  },

  async setImage(item, assetId) {
    const result = await attempt(() => api.setImage(item.id, assetId, item.version));
    if (result) store.upsertItem(result.item);
    else await reloadState();
    store.changed("data");
  },

  async createMap(draft) {
    const result = await attempt(() => api.createMap({ name: draft.name, cols: draft.cols, rows: draft.rows }));
    if (!result) return false;
    store.maps.push(result.map);
    toast("Mapa criado. Use “Ativar” para exibi-lo.");
    store.changed("data");
    return true;
  },

  async updateMap(id, edit) {
    const result = await attempt(() => api.updateMap(id, edit));
    if (!result) return;
    store.maps = store.maps.map((m) => (m.id === id ? result.map : m));
    if (store.map?.id === id) store.map = result.map;
    toast("Mapa salvo.");
    store.changed("data");
  },

  async activateMap(id) {
    const result = await attempt(() => api.activateMap(id));
    if (!result) return;
    store.load(result.state);
    store.selectedId = null;
    renderer.fit();
    store.changed("data");
  },

  async deleteMap(id) {
    if (!(await attempt(() => api.deleteMap(id)))) return;
    store.maps = store.maps.filter((m) => m.id !== id);
    store.changed("data");
  },

  // --- Áreas de efeito ---
  openAreaTool: () => (pen.close(), areaTool.open()),
  closeAreaTool: () => areaTool.close(),
  areaPointer: (kind, wx, wy, e) => areaTool.pointer(kind, wx, wy, e),

  // --- Caneta ---
  openPen: () => (areaTool.close(), pen.open()),
  closePen: () => pen.close(),
  penPointer: (kind, wx, wy) => pen.pointer(kind, wx, wy),

  centerArea(area) {
    renderer.centerOn(area.origin.x, area.origin.y);
  },

  async removeArea(id) {
    try {
      await live.command("area.remove", { area_id: id });
    } catch (error) {
      toast(describe(error), true);
    }
  },

  /** Mestre inclui (true), exclui (false) ou devolve à regra (null) um token (RF-064). */
  async overrideArea(id, tokenId, hit) {
    try {
      const result = await live.command("area.override", { area_id: id, token_id: tokenId, hit });
      store.areas.set(id, result.area);
      store.changed("data");
    } catch (error) {
      toast(describe(error), true);
    }
  },

  async recalcArea(id) {
    try {
      const result = await live.command("area.recalculate", { area_id: id });
      store.areas.set(id, result.area);
      store.changed("data");
      toast(`Atingidos recalculados: ${result.area.affected_token_ids.length}.`);
    } catch (error) {
      toast(describe(error), true);
    }
  },

  toggleGrid() {
    store.showGrid = !store.showGrid;
    localStorage.setItem("tt.grid", store.showGrid ? "1" : "0");
    document.getElementById("btn-grid").setAttribute("aria-pressed", String(store.showGrid));
    store.changed("view");
  },
};

// Sem conexão, nada é alterado: o servidor é a fonte da verdade e não há fila offline (§7.4).
const WRITES = ["adjust", "commitResize", "commitRotate", "dropFile", "uploadAsset", "deleteAsset", "createItem",
  "convertToMap", "saveItem", "toggleLock", "moveLayer", "deleteItem", "duplicateItem", "setImage", "setConditions", "createMap", "updateMap", "activateMap", "deleteMap",
  "openAreaTool", "openPen", "removeArea", "recalcArea", "overrideArea"];
for (const name of WRITES) {
  const fn = actions[name];
  actions[name] = (...args) => {
    if (!store.readOnly) return fn(...args);
    toast("Sem conexão: somente leitura até reconectar.", true);
    return Promise.resolve(false);
  };
}

// --- Ligações ---------------------------------------------------------------------------------
inputCtl = attachInput(canvas, store, renderer, actions);
areaTool = createAreaTool(document.querySelector(".board-main"), store, live, describe);
pen = createPen(document.querySelector(".board-main"), store, live, describe);
// Contagem regressiva das áreas e sumiço na hora certa, pelo relógio do servidor
setInterval(() => {
  if ([...store.areas.values()].some((a) => a.status === "active" && a.expires_at)) {
    // Refaz o painel também (contagem), menos quando alguém digita nele
    const typing = document.activeElement?.matches?.("input, select, textarea");
    store.changed(typing ? "view" : "data");
  }
}, 1000);
createPanel(panelEl, store, actions);
createToolbar(panelEl.parentElement, canvas, store, actions);

const rect = () => canvas.getBoundingClientRect();
const on = (id, fn) => document.getElementById(id).addEventListener("click", fn);
const toolToggle = document.getElementById("tools-toggle");
const toolOptions = document.getElementById("map-options");
function closeOptions(returnFocus = false) {
  if (toolToggle.getAttribute("aria-expanded") !== "true") return;
  toolToggle.setAttribute("aria-expanded", "false");
  if (returnFocus) toolToggle.focus();
}
toolToggle.addEventListener("click", () => {
  const open = toolToggle.getAttribute("aria-expanded") === "true";
  toolToggle.setAttribute("aria-expanded", String(!open));
});
toolOptions.addEventListener("click", () => closeOptions(true));
document.addEventListener("pointerdown", (event) => {
  if (!toolToggle.contains(event.target) && !toolOptions.contains(event.target)) closeOptions();
});
document.addEventListener("focusin", (event) => {
  if (event.target !== toolToggle && !toolOptions.contains(event.target)) closeOptions();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeOptions(true);
});
on("btn-zoom-in", () => renderer.zoomAt(1.25, rect().width / 2, rect().height / 2));
on("btn-zoom-out", () => renderer.zoomAt(0.8, rect().width / 2, rect().height / 2));
on("btn-fit", () => renderer.fit());
on("btn-grid", () => actions.toggleGrid());
on("btn-refresh", async () => {
  if (await reloadState()) toast("Estado atualizado.");
});
on("conn", () => toast(document.getElementById("conn").title));
on("btn-area", () => (areaTool.isOpen() ? actions.closeAreaTool() : actions.openAreaTool()));
on("btn-pen", () => (pen.isOpen() ? actions.closePen() : actions.openPen()));
on("btn-center", () => {
  const mine = store.myTokens().find((i) => i.kind === "token") || store.sortedItems().find((i) => i.kind === "token");
  if (!mine) return toast("Você não tem token para centralizar.");
  actions.select(mine.id, true);
});
on("btn-panel", () => {
  const open = panelEl.classList.toggle("open");
  document.getElementById("btn-panel").setAttribute("aria-expanded", String(open));
  // O canvas muda de largura ao abrir/fechar o painel
  requestAnimationFrame(() => renderer.resize());
});

// Soltar uma imagem: o mestre cria um personagem na posição indicada.
canvas.addEventListener("dragover", (e) => {
  if (![...(e.dataTransfer?.types || [])].includes("Files")) return;
  e.preventDefault();
  canvas.classList.add("drop-target");
});
canvas.addEventListener("dragleave", () => canvas.classList.remove("drop-target"));
canvas.addEventListener("drop", (e) => {
  e.preventDefault();
  canvas.classList.remove("drop-target");
  const file = e.dataTransfer?.files?.[0];
  const r = canvas.getBoundingClientRect();
  const [wx, wy] = renderer.toWorld(e.clientX - r.left, e.clientY - r.top);
  actions.dropFile(file, wx, wy);
});
// Botão direito (ou toque longo no celular): seleciona o item, e a barra de ações aparece sobre ele
canvas.addEventListener("contextmenu", (e) => {
  e.preventDefault();
  const r = canvas.getBoundingClientRect();
  const [wx, wy] = renderer.toWorld(e.clientX - r.left, e.clientY - r.top);
  const item = renderer.hitTest(wx, wy, true);
  if (item?.can_adjust) actions.select(item.id);
});

const mapFile = document.getElementById("map-file");
if (store.isDm) document.getElementById("btn-add-map").hidden = false;
on("btn-add-map", () => mapFile.click());
mapFile.addEventListener("change", () => {
  actions.dropFile(mapFile.files[0]);
  mapFile.value = "";
});

document.getElementById("btn-grid").setAttribute("aria-pressed", String(store.showGrid));
// O painel começa fechado para o mapa ocupar a tela toda; o botão "Painel" abre.
renderer.resize();
renderer.fit();
renderPresence();
