// Estado local do tabuleiro. A fonte da verdade é o servidor: este objeto só guarda o último
// estado recebido (snapshot + respostas) e preferências locais (zoom, grade).

import { indexCatalog } from "./conditions.js";

export const SCALE_MIN = 8; // pixels por quadrado
export const SCALE_MAX = 140;
export const KIND_ORDER = { map_image: 0, object: 1, secret: 1.5, token: 2 };

/** Caixa envolvente que o item ocupa: ele gira em torno do centro, então cresce com o ângulo. */
export function visualRect(item) {
  const rad = ((item.rotation || 0) * Math.PI) / 180;
  const c = Math.abs(Math.cos(rad));
  const s = Math.abs(Math.sin(rad));
  const w = item.w * c + item.h * s;
  const h = item.w * s + item.h * c;
  return { x: item.x + (item.w - w) / 2, y: item.y + (item.h - h) / 2, w, h };
}

export function createStore(snapshot) {
  const listeners = new Set();
  const store = {
    isDm: snapshot.me.role === "dm",
    me: snapshot.me,
    members: [],
    map: null,
    maps: [],
    assets: [],
    items: new Map(),
    selectedId: null,
    view: { scale: 40, ox: 0, oy: 0 },
    showGrid: localStorage.getItem("tt.grid") !== "0",
    editBackground: false, // permite arrastar imagens de fundo (só mestre)
    freeMove: false, // mestre: movimento sem encaixar na grade
    drag: null, // { id, x, y, tx, ty } enquanto arrasta
    resize: null, // { id, rect: {x, y, w, h} ou {rotation} } prévia de redimensionar/girar
    remote: new Map(), // id -> {x, y, tx, ty}: movimento ao vivo de itens arrastados por OUTRAS pessoas
    hoverRotate: null, // canto sob o mouse onde aparece o ícone de girar
    touchMode: false, // último ponteiro foi toque: mostra os ícones de girar sempre
    pxPerSquare: snapshot.config?.px_per_square || 70,
    pending: new Set(), // itens com movimento aguardando o servidor
    readOnly: true, // sem conexão com o servidor: nada pode ser alterado (RF-057)
    online: new Set(), // ids dos participantes com a mesa aberta agora (RF-058)
    areas: new Map(), // id -> área de efeito (como o servidor mandou)
    draftArea: null, // área que EU estou posicionando (desenho local imediato)
    tool: null, // "area" (ferramenta de área) ou "pen" (caneta)
    strokes: [], // traços da caneta no mapa ativo
    penDraft: null, // traço que EU estou desenhando agora
    liveStrokes: new Map(), // member_id -> traço que OUTRA pessoa está desenhando agora
    conditionCatalog: null, // catálogo de condições do servidor, indexado por chave
    clockOffset: 0, // relógio do servidor − relógio local (ms), para a contagem regressiva

    load(snap) {
      this.me = snap.me;
      this.isDm = snap.me.role === "dm";
      this.members = snap.members || [];
      this.online = new Set(this.members.filter((m) => m.online).map((m) => m.id));
      this.map = snap.map;
      this.maps = snap.maps || [];
      this.assets = snap.assets || [];
      this.items = new Map((snap.items || []).map((i) => [i.id, i]));
      this.areas = new Map((snap.areas || []).map((a) => [a.id, a]));
      this.strokes = snap.drawings || [];
      this.liveStrokes.clear();
      if (snap.server_time) this.clockOffset = Date.parse(snap.server_time) - Date.now();
      if (!this.items.has(this.selectedId)) this.selectedId = null;
      this.drag = null;
      this.resize = null;
      this.remote.clear();
      if (snap.config?.conditions) this.conditionCatalog = indexCatalog(snap.config.conditions);
      this.pxPerSquare = snap.config?.px_per_square || this.pxPerSquare;
      this.pending.clear();
    },
    sortedItems() {
      return [...this.items.values()].sort(
        (a, b) => KIND_ORDER[a.kind] - KIND_ORDER[b.kind] || a.z - b.z || a.name.localeCompare(b.name),
      );
    },
    selected() {
      return this.items.get(this.selectedId) || null;
    },
    myTokens() {
      return this.sortedItems().filter((i) => i.can_move && i.kind !== "map_image" && i.kind !== "secret");
    },
    upsertItem(item) {
      this.items.set(item.id, item);
    },
    removeItem(id) {
      this.items.delete(id);
      if (this.selectedId === id) this.selectedId = null;
    },
    asset(id) {
      return this.assets.find((a) => a.id === id) || null;
    },
    memberName(id) {
      return this.members.find((m) => m.id === id)?.display_name || "?";
    },
    // "view": só redesenha o canvas. "data": também refaz o painel.
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    changed(kind = "data") {
      listeners.forEach((fn) => fn(kind));
    },
  };
  store.load(snapshot);
  return store;
}

/** Pode mexer na área? O criador ou o mestre (o servidor confere de novo). */
export function canEditArea(store, area) {
  return store.isDm || area.created_by === store.me.member_id;
}
