// Ponto de entrada do tabuleiro: liga estado, API, canvas, entrada e painel.
// Fase 2: as ações vão por HTTP e o estado dos outros participantes aparece ao atualizar (↻).
// Fase 3: o WebSocket passa a empurrar as mudanças em tempo real.

import { ApiError, createApi } from "./api.js";
import { toast } from "./dom.js";
import { attachInput } from "./input.js";
import { createPanel } from "./panel.js";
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

  async commitMove(item, x, y) {
    if (Number(item.x) === x && Number(item.y) === y) return;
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

document.getElementById("btn-grid").setAttribute("aria-pressed", String(store.showGrid));
// Desktop: o painel começa aberto; no celular, fechado (folha inferior).
if (window.matchMedia("(min-width: 768px)").matches) {
  panelEl.classList.add("open");
  document.getElementById("btn-panel").setAttribute("aria-expanded", "true");
}
renderer.resize();
renderer.fit();
