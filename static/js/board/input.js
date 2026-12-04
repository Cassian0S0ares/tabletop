// Entrada por mouse e toque (Pointer Events). Regras de interação (§9.3):
//  - 1 dedo/mouse sobre item que posso mover: arrasta (depois de 6 px, para não mover sem querer)
//  - 1 dedo/mouse no fundo: desloca o mapa
//  - 2 dedos: pinça (zoom) e deslocamento
//  - no toque, o token fica ACIMA do dedo para não ser coberto por ele

import { toast } from "./dom.js";
import { visualRect } from "./state.js";

const DRAG_THRESHOLD = 6; // px
const TOUCH_LIFT = 1.0; // quadrados acima do dedo

export function attachInput(canvas, store, renderer, actions) {
  const pointers = new Map(); // id -> {x, y} em px relativos ao canvas
  let gesture = null; // {type: "pan"|"press"|"drag"|"pinch", ...}

  const local = (e) => {
    const r = canvas.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };

  function snapped(item, x, y) {
    const { cols, rows } = store.map;
    // Movimento livre para todos: fica exatamente onde foi solto (precisão de 0,01 quadrado)
    let nx = Math.round(x * 100) / 100;
    let ny = Math.round(y * 100) / 100;
    // Limites pela caixa visual (itens girados em 90°/270° ocupam largura e altura trocadas)
    const vis = visualRect({ ...item, x: 0, y: 0 });
    const offX = -vis.x; // quanto a caixa visual recua em relação ao canto (x, y) do item
    const offY = -vis.y;
    nx = Math.min(Math.max(nx, offX), cols - vis.w + offX);
    ny = Math.min(Math.max(ny, offY), rows - vis.h + offY);
    return [nx, ny];
  }

  /** Novo retângulo ao arrastar uma alça. Trabalha no referencial do item (já girado): o canto
   *  oposto fica fixo no mundo. Devolve x, y, w, h do item. */
  function resizedRect(item, corner, wx, wy, shift) {
    const { cols, rows } = store.map;
    const o = gesture.orig;
    const rad = (o.rot * Math.PI) / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    const dx = wx - o.cx;
    const dy = wy - o.cy;
    const lx = dx * cos + dy * sin; // ponteiro no referencial do item
    const ly = -dx * sin + dy * cos;
    const left = corner.includes("w");
    const top = corner.includes("n");
    const ax = left ? o.w / 2 : -o.w / 2; // âncora = canto oposto
    const ay = top ? o.h / 2 : -o.h / 2;
    const step = item.kind === "map_image" ? (store.freeMove ? 0.01 : 0.25) : 1;
    const snap = (v) => Math.max(step, Math.round(v / step) * step);
    const aspect = o.w / o.h;
    let w = snap(Math.abs(lx - ax));
    let h = snap(Math.abs(ly - ay));

    if (item.kind === "token") {
      w = h = Math.min(4, Math.max(1, Math.round(Math.max(Math.abs(lx - ax), Math.abs(ly - ay)))));
    } else if (item.kind === "map_image" && !shift) {
      if (Math.abs(lx - ax) / o.w >= Math.abs(ly - ay) / o.h) h = w / aspect;
      else w = h * aspect;
    }
    w = Math.max(w, 0.25);
    h = Math.max(h, 0.25);
    const ncx = left ? ax - w / 2 : ax + w / 2; // novo centro, ainda no referencial do item
    const ncy = top ? ay - h / 2 : ay + h / 2;
    const cx = o.cx + ncx * cos - ncy * sin;
    const cy = o.cy + ncx * sin + ncy * cos;
    const r2 = (v) => Math.round(v * 100) / 100;
    const rect = { x: r2(cx - w / 2), y: r2(cy - h / 2), w: r2(w), h: r2(h) };
    if (item.kind !== "map_image") {
      // Fora do mapa não pode: mantém o último tamanho válido
      const box = visualRect({ ...rect, rotation: o.rot });
      const eps = 0.005;
      if (box.x < -eps || box.y < -eps || box.x + box.w > cols + eps || box.y + box.h > rows + eps) {
        return gesture.last;
      }
    }
    gesture.last = rect;
    return rect;
  }

  function cancelDrag() {
    if (gesture?.type === "resize" || gesture?.type === "rotate") {
      store.resize = null;
      store.changed("view");
    }
    if (gesture?.type === "drag") {
      const item = store.items.get(gesture.id);
      if (item) actions.cancelDrag(item); // Esc: volta ao início, nada é gravado
    }
    if (gesture?.type === "pen") {
      actions.penPointer("cancel", 0, 0);
    }
    if (gesture?.type === "drag" || gesture?.type === "press") {
      store.drag = null;
      canvas.classList.remove("dragging");
      store.changed("view");
    }
    gesture = null;
  }

  canvas.addEventListener("pointerdown", (e) => {
    const touch = e.pointerType === "touch";
    if (store.touchMode !== touch) {
      store.touchMode = touch;
      store.changed("view");
    }
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, local(e));
    if (pointers.size === 2) {
      cancelDrag();
      const [a, b] = [...pointers.values()];
      gesture = { type: "pinch", dist: Math.hypot(a.x - b.x, a.y - b.y), mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
      return;
    }
    if (pointers.size > 2) return;

    const p = local(e);
    if (store.tool === "area") {
      // Ferramenta de área: tocar posiciona a origem, arrastar aponta
      const [wx, wy] = renderer.toWorld(p.x, p.y);
      gesture = { type: "area" };
      actions.areaPointer("down", wx, wy, e);
      return;
    }
    if (store.tool === "pen" && !store.readOnly) {
      const [wx, wy] = renderer.toWorld(p.x, p.y);
      gesture = { type: "pen" };
      actions.penPointer("down", wx, wy);
      return;
    }
    const corner = store.readOnly ? null : renderer.handleAt(p.x, p.y);
    if (corner) {
      const it = store.selected();
      gesture = {
        type: "resize",
        corner,
        id: it.id,
        orig: { cx: it.x + it.w / 2, cy: it.y + it.h / 2, w: it.w, h: it.h, rot: it.rotation },
        last: { x: it.x, y: it.y, w: it.w, h: it.h },
      };
      return;
    }
    if (!store.readOnly && renderer.rotateAt(p.x, p.y)) {
      const it = store.selected();
      const [wx0, wy0] = renderer.toWorld(p.x, p.y);
      const cx = it.x + it.w / 2;
      const cy = it.y + it.h / 2;
      gesture = { type: "rotate", id: it.id, sx: p.x, sy: p.y, a0: Math.atan2(wy0 - cy, wx0 - cx), cx, cy, from: it.rotation, moved: false };
      return;
    }
    const [wx, wy] = renderer.toWorld(p.x, p.y);
    const hit = renderer.hitTest(wx, wy);
    store.selectedId = hit ? hit.id : null;
    store.changed("data");
    // Sem conexão (somente leitura) ou com um movimento ainda sem resposta: só desloca o mapa
    const movable = hit && hit.can_move && !store.pending.has(hit.id) && !store.readOnly;
    const tap = hit?.kind === "secret" ? hit.id : null; // tocar (sem arrastar) abre o segredo
    if (movable) {
      gesture = { type: "press", id: hit.id, sx: p.x, sy: p.y, ox: hit.x, oy: hit.y, touch: e.pointerType === "touch", tap };
    } else {
      // Tentou arrastar um item que não pode mover (travado): avisa no primeiro movimento (§9.4)
      const blocked = hit && !hit.can_move && hit.kind !== "map_image" && hit.kind !== "secret" && !store.readOnly ? hit : null;
      gesture = { type: "pan", lx: p.x, ly: p.y, sx: p.x, sy: p.y, blocked, tap };
      canvas.classList.add("dragging");
    }
  });

  canvas.addEventListener("pointermove", (e) => {
    if (!pointers.has(e.pointerId)) {
      if (e.pointerType === "mouse") {
        if (store.touchMode) store.touchMode = false;
        const q = local(e);
        const c = renderer.handleAt(q.x, q.y);
        const rot = c ? null : renderer.rotateAt(q.x, q.y);
        canvas.style.cursor = c ? (c === "nw" || c === "se" ? "nwse-resize" : "nesw-resize") : rot ? "grab" : "";
        if (store.hoverRotate !== rot) {
          store.hoverRotate = rot;
          store.changed("view");
        }
      }
      return;
    }
    const p = local(e);
    pointers.set(e.pointerId, p);
    if (!gesture) return;

    if (gesture.type === "area") {
      const [wx, wy] = renderer.toWorld(p.x, p.y);
      actions.areaPointer("move", wx, wy, e);
      return;
    }
    if (gesture.type === "pen") {
      const [wx, wy] = renderer.toWorld(p.x, p.y);
      actions.penPointer("move", wx, wy);
      return;
    }
    if (gesture.type === "rotate") {
      const item = store.items.get(gesture.id);
      if (!item) return cancelDrag();
      if (Math.hypot(p.x - gesture.sx, p.y - gesture.sy) >= DRAG_THRESHOLD) gesture.moved = true;
      if (!gesture.moved) return;
      const [wx, wy] = renderer.toWorld(p.x, p.y);
      const delta = ((Math.atan2(wy - gesture.cy, wx - gesture.cx) - gesture.a0) * 180) / Math.PI;
      const raw = gesture.from + delta; // giro livre; Shift encaixa em passos de 15°
      const rotation = (((e.shiftKey ? Math.round(raw / 15) * 15 : Math.round(raw)) % 360) + 360) % 360;
      store.resize = { id: item.id, rect: { rotation } };
      store.changed("view");
      return;
    }
    if (gesture.type === "resize") {
      const item = store.items.get(gesture.id);
      if (!item) return cancelDrag();
      const [wx, wy] = renderer.toWorld(p.x, p.y);
      store.resize = { id: item.id, rect: resizedRect(item, gesture.corner, wx, wy, e.shiftKey) };
      store.changed("view");
      return;
    }

    if (gesture.type === "pinch" && pointers.size >= 2) {
      const [a, b] = [...pointers.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      const mx = (a.x + b.x) / 2;
      const my = (a.y + b.y) / 2;
      store.view.ox += mx - gesture.mx;
      store.view.oy += my - gesture.my;
      if (gesture.dist > 0) renderer.zoomAt(dist / gesture.dist, mx, my);
      gesture = { ...gesture, dist, mx, my };
      store.changed("view");
      return;
    }
    if (gesture.type === "pan") {
      if (gesture.blocked && Math.hypot(p.x - gesture.sx, p.y - gesture.sy) > DRAG_THRESHOLD) {
        const item = gesture.blocked;
        gesture.blocked = null;
        toast(item.locked ? `“${item.name}” está travado: só o mestre move.` : `Você não pode mover “${item.name}”.`, true);
      }
      store.view.ox += p.x - gesture.lx;
      store.view.oy += p.y - gesture.ly;
      gesture.lx = p.x;
      gesture.ly = p.y;
      store.changed("view");
      return;
    }
    if (gesture.type === "press" || gesture.type === "drag") {
      const dx = p.x - gesture.sx;
      const dy = p.y - gesture.sy;
      if (gesture.type === "press") {
        if (Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
        const grabbed = store.items.get(gesture.id);
        if (!grabbed || store.readOnly) return cancelDrag();
        gesture.type = "drag";
        canvas.classList.add("dragging");
        actions.beginDrag(grabbed); // pede o lease; se outra pessoa já arrasta, abort() cancela
      }
      const item = store.items.get(gesture.id);
      if (!item) return cancelDrag();
      const scale = store.view.scale;
      const lift = gesture.touch ? TOUCH_LIFT : 0;
      const x = gesture.ox + dx / scale;
      const y = gesture.oy + dy / scale - lift;
      const [tx, ty] = snapped(item, x, y);
      store.drag = { id: item.id, x, y, tx, ty };
      store.changed("view");
      actions.streamMove(item, tx, ty); // os outros veem o caminho inteiro, não só o destino
    }
  });

  function end(e) {
    if (!pointers.has(e.pointerId)) return;
    pointers.delete(e.pointerId);
    if (gesture?.type === "area") {
      actions.areaPointer("up", 0, 0, e);
      gesture = null;
      return;
    }
    if (gesture?.type === "pen") {
      if (e.type === "pointerup") actions.penPointer("up", 0, 0);
      else actions.penPointer("cancel", 0, 0);
      gesture = null;
      return;
    }
    if (gesture?.type === "rotate") {
      const item = store.items.get(gesture.id);
      const preview = store.resize;
      const { moved, from } = gesture;
      store.resize = null;
      gesture = null;
      store.changed("view");
      if (item && e.type === "pointerup") {
        // Toque/clique sem arrastar: gira 90° no sentido horário
        const rotation = moved ? preview?.rect.rotation : (from + 90) % 360;
        if (rotation !== undefined && rotation !== from) actions.commitRotate(item, rotation);
      }
      return;
    }
    if (gesture?.type === "resize") {
      const item = store.items.get(gesture.id);
      const target = store.resize;
      store.resize = null;
      gesture = null;
      store.changed("view");
      if (item && target && e.type === "pointerup") actions.commitResize(item, target.rect);
      return;
    }
    if (gesture?.type === "drag") {
      const item = store.items.get(gesture.id);
      const target = store.drag;
      const origin = { x: gesture.ox, y: gesture.oy };
      store.drag = null;
      canvas.classList.remove("dragging");
      gesture = null;
      store.changed("view");
      if (item && target && e.type === "pointerup") actions.commitMove(item, target.tx, target.ty);
      else if (item) actions.cancelDrag(item); // cancelado: volta ao início
      return;
    }
    const tapped = gesture?.tap && e.type === "pointerup" &&
      (gesture.type === "press" || Math.hypot(gesture.lx - gesture.sx, gesture.ly - gesture.sy) < DRAG_THRESHOLD);
    if (tapped) actions.openSecret(gesture.tap);
    if (pointers.size === 0) {
      gesture = null;
      canvas.classList.remove("dragging");
    } else if (pointers.size === 1) {
      // Terminou a pinça: o dedo que ficou passa a deslocar o mapa
      const [only] = [...pointers.values()];
      gesture = { type: "pan", lx: only.x, ly: only.y };
    }
  }
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);

  canvas.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const p = local(e);
      renderer.zoomAt(Math.exp(-e.deltaY * 0.0015), p.x, p.y);
    },
    { passive: false },
  );

  window.addEventListener("keydown", (e) => {
    if (e.target.matches?.("input, select, textarea")) return;
    if (e.key === "Escape") {
      if (store.tool === "area") actions.closeAreaTool();
      else if (store.tool === "pen" && !gesture) actions.closePen();
      else cancelDrag();
    }
    if (e.key === "g" || e.key === "G") actions.toggleGrid();
  });

  return {
    /** Cancela o gesto em andamento (conexão caiu, item tomado ou removido, novo snapshot). */
    abort: cancelDrag,
  };
}
