// Entrada por mouse e toque (Pointer Events). Regras de interação (§9.3):
//  - 1 dedo/mouse sobre item que posso mover: arrasta (depois de 6 px, para não mover sem querer)
//  - 1 dedo/mouse no fundo: desloca o mapa
//  - 2 dedos: pinça (zoom) e deslocamento
//  - no toque, o token fica ACIMA do dedo para não ser coberto por ele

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
    const free = store.isDm && (store.freeMove || false);
    let nx = free ? Math.round(x * 100) / 100 : Math.round(x);
    let ny = free ? Math.round(y * 100) / 100 : Math.round(y);
    nx = Math.min(Math.max(nx, 0), cols - item.w);
    ny = Math.min(Math.max(ny, 0), rows - item.h);
    return [nx, ny];
  }

  function cancelDrag() {
    if (gesture?.type === "drag" || gesture?.type === "press") {
      store.drag = null;
      canvas.classList.remove("dragging");
      store.changed("view");
    }
    gesture = null;
  }

  canvas.addEventListener("pointerdown", (e) => {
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
    const [wx, wy] = renderer.toWorld(p.x, p.y);
    const hit = renderer.hitTest(wx, wy);
    store.selectedId = hit ? hit.id : null;
    store.changed("data");
    const movable = hit && hit.can_move && !store.pending.has(hit.id) && (hit.kind !== "map_image" || store.isDm);
    if (movable) {
      gesture = { type: "press", id: hit.id, sx: p.x, sy: p.y, ox: hit.x, oy: hit.y, touch: e.pointerType === "touch" };
    } else {
      gesture = { type: "pan", lx: p.x, ly: p.y };
      canvas.classList.add("dragging");
    }
  });

  canvas.addEventListener("pointermove", (e) => {
    if (!pointers.has(e.pointerId)) return;
    const p = local(e);
    pointers.set(e.pointerId, p);
    if (!gesture) return;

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
        gesture.type = "drag";
        canvas.classList.add("dragging");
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
    }
  });

  function end(e) {
    if (!pointers.has(e.pointerId)) return;
    pointers.delete(e.pointerId);
    if (gesture?.type === "drag") {
      const item = store.items.get(gesture.id);
      const target = store.drag;
      store.drag = null;
      canvas.classList.remove("dragging");
      gesture = null;
      store.changed("view");
      if (item && target && e.type === "pointerup") actions.commitMove(item, target.tx, target.ty);
      return;
    }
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
    if (e.key === "Escape") cancelDrag();
    if (e.key === "g" || e.key === "G") actions.toggleGrid();
  });
}
