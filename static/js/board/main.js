// Ponto de entrada do tabuleiro: liga estado, API, canvas, entrada e painel.
// Fase 2: as ações vão por HTTP e o estado dos outros participantes aparece ao atualizar (↻).
// Fase 3: o WebSocket passa a empurrar as mudanças em tempo real.

import { ApiError, createApi } from "./api.js";
import { h, toast } from "./dom.js";
import { attachInput } from "./input.js";
import { createPanel } from "./panel.js";
import { createToolbar } from "./toolbar.js";
import { createRenderer } from "./render.js";
import { createStore } from "./state.js";

const body = document.body;
const snapshot = JSON.parse(document.getElementById("snapshot-data").textContent);
const store = createStore(snapshot);
const api = createApi(body.dataset.api.replace(/estado\/$/, ""), body.dataset.csrf);
const canvas = document.getElementById("board");
const renderer = createRenderer(canvas, store);
const panelEl = document.getElementById("panel");

function describe(error) {
  if (error instanceof ApiError) return error.message;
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

// --- Arrasto ao vivo ---------------------------------------------------------------------------
// O caminho vai pelo WebSocket (sem banco, ~25 vezes por segundo). Só a posição FINAL é
// gravada, pelo HTTP, quando a pessoa solta o item.
const LIVE_INTERVAL = 40; // ms
let liveSocket = null;
let liveTimer = null;
let livePending = null;
let lastSent = 0;

function sendLive(message) {
  if (liveSocket?.readyState === 1) liveSocket.send(JSON.stringify(message));
}

function flushLive() {
  liveTimer = null;
  if (!livePending) return;
  const move = livePending;
  livePending = null;
  lastSent = Date.now();
  sendLive({ type: "drag", ...move });
}

function stopLive(id) {
  clearTimeout(liveTimer);
  liveTimer = null;
  livePending = null;
  sendLive({ type: "drag_end", id });
}

// --- Tempo real (WebSocket) -------------------------------------------------------------------
function applyRemoteItem(item, map) {
  if (store.drag?.id === item.id || store.resize?.id === item.id) return; // eu mesmo estou mexendo
  store.remote.delete(item.id); // chegou a posição gravada: some o movimento provisório
  if (map && store.map && map.id !== store.map.id) return void reloadState();
  const current = store.items.get(item.id);
  if (current && item.version < current.version) return; // evento atrasado
  if (map && store.map && (map.cols !== store.map.cols || map.rows !== store.map.rows)) syncMap(map);
  const strip = ({ x, y, version, ...rest }) => JSON.stringify(rest);
  const structural = !current || strip(current) !== strip(item);
  store.items.set(item.id, item);
  store.changed(structural ? "data" : "view"); // só mudou a posição: não refaz o painel
}

function connectLive() {
  const match = location.pathname.match(/mesas\/([0-9a-f-]{36})/);
  if (!match || !("WebSocket" in window)) return;
  const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/mesas/${match[1]}/`;
  let socket;
  let attempts = 0;
  let wasConnected = false;
  let lost = false;

  const open = () => {
    socket = new WebSocket(url);
    liveSocket = socket;
    socket.onopen = () => {
      attempts = 0;
      if (wasConnected) reloadState(); // pode ter perdido eventos enquanto estava fora
      if (lost) toast("Conexão restabelecida.");
      lost = false;
      wasConnected = true;
    };
    socket.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === "item") applyRemoteItem(msg.item, msg.map);
      else if (msg.type === "drag") {
        const item = store.items.get(msg.id);
        if (!item || store.drag?.id === msg.id) return;
        const e = store.remote.get(msg.id);
        if (e) Object.assign(e, { tx: msg.x, ty: msg.y });
        else store.remote.set(msg.id, { x: item.x, y: item.y, tx: msg.x, ty: msg.y });
        store.changed("view");
      } else if (msg.type === "drag_end") {
        if (store.remote.delete(msg.id)) store.changed("view");
      }
      else if (msg.type === "removed" && store.items.has(msg.id)) {
        store.removeItem(msg.id);
        store.changed("data");
      } else if (msg.type === "reload") reloadState();
      if (msg.type === "removed") store.remote.delete(msg.id);
    };
    socket.onclose = (event) => {
      if (event.code === 4401 || event.code === 4404) return; // sem acesso: não insiste
      if (!lost && wasConnected) toast("Conexão perdida. Reconectando…", true);
      lost = true;
      setTimeout(open, Math.min(1000 * 2 ** attempts++, 10000));
    };
  };
  open();
  setInterval(() => socket?.readyState === 1 && socket.send(JSON.stringify({ type: "ping" })), 25000);
}

function syncMap(map) {
  store.map = map;
  store.maps = store.maps.map((m) => (m.id === map.id ? map : m));
}

async function reloadState() {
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

  /** Envia a posição durante o arrasto (no máximo a cada ~60 ms) para os outros verem o caminho. */
  streamMove(item, x, y) {
    livePending = { id: item.id, x, y };
    if (liveTimer) return;
    liveTimer = setTimeout(flushLive, Math.max(0, LIVE_INTERVAL - (Date.now() - lastSent)));
  },

  async commitMove(item, x, y) {
    const id = item.id;
    try {
      await actions.persistMove(item, x, y);
    } finally {
      stopLive(id); // os outros param de mostrar o arrasto provisório e usam a posição gravada
    }
  },

  async persistMove(item, x, y) {
    if (Number(item.x) === x && Number(item.y) === y) return store.changed("view");
    const previous = { x: item.x, y: item.y };
    store.pending.add(item.id);
    item.x = x; // otimista; o servidor confirma ou corrige abaixo
    item.y = y;
    store.changed("view");
    try {
      const result = await api.moveItem(item.id, x, y, item.version);
      store.upsertItem(result.item);
      store.seq = result.seq;
    } catch (error) {
      if (error instanceof ApiError && error.code === "stale_version" && error.detail.current) {
        store.upsertItem(error.detail.current); // alguém mexeu antes: fica o estado do servidor
      } else if (error instanceof ApiError && error.code === "not_found") {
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
      store.seq = result.seq;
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
    const target = wx === null ? null : renderer.hitTest(wx, wy);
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
    // Imagem de mapa: entra no tamanho natural (pixels ÷ pixels por quadrado); o mapa cresce.
    const per = store.pxPerSquare;
    const round2 = (v) => Math.round(v * 100) / 100;
    const result = await attempt(() =>
      api.createItem({
        kind: "map_image",
        name: file.name.replace(/\.[^.]+$/, "").slice(0, 60) || "Mapa",
        x: 0,
        y: 0,
        w: round2(asset.width_px / per),
        h: round2(asset.height_px / per),
        asset_id: asset.id,
        visible_to_players: true,
        controller_ids: [],
        expand_map: true,
      }),
    );
    if (!result) return;
    store.upsertItem(result.item);
    if (result.map) syncMap(result.map);
    store.editBackground = true; // já deixa pronto para ajustar o tamanho pelas alças
    store.selectedId = result.item.id;
    renderer.fit();
    store.changed("data");
    toast("Mapa adicionado no tamanho original. Arraste os cantos para ajustar (Shift = livre).");
  },

  async uploadAsset(file) {
    const result = await attempt(() => api.uploadAsset(file));
    if (!result) return false;
    if (!store.asset(result.asset.id)) store.assets.unshift(result.asset);
    toast("Imagem enviada.");
    store.changed("data");
    return true;
  },

  async deleteAsset(id) {
    if (!(await attempt(() => api.deleteAsset(id)))) return false;
    store.assets = store.assets.filter((a) => a.id !== id);
    store.changed("data");
    return true;
  },

  async createItem(d) {
    const [vx, vy] = renderer.viewCenterWorld();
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

  async deleteItem(id) {
    if (!(await attempt(() => api.deleteItem(id)))) return;
    store.removeItem(id);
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

  toggleGrid() {
    store.showGrid = !store.showGrid;
    localStorage.setItem("tt.grid", store.showGrid ? "1" : "0");
    document.getElementById("btn-grid").setAttribute("aria-pressed", String(store.showGrid));
    store.changed("view");
  },
};

// --- Ligações ---------------------------------------------------------------------------------
attachInput(canvas, store, renderer, actions);
createPanel(panelEl, store, actions);
createToolbar(panelEl.parentElement, canvas, store, actions);

const rect = () => canvas.getBoundingClientRect();
const on = (id, fn) => document.getElementById(id).addEventListener("click", fn);
on("btn-zoom-in", () => renderer.zoomAt(1.25, rect().width / 2, rect().height / 2));
on("btn-zoom-out", () => renderer.zoomAt(0.8, rect().width / 2, rect().height / 2));
on("btn-fit", () => renderer.fit());
on("btn-grid", () => actions.toggleGrid());
on("btn-refresh", async () => {
  if (await reloadState()) toast("Estado atualizado.");
});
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

// Soltar uma imagem no tabuleiro: mapa novo (mestre) ou imagem de um token/objeto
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
connectLive();
