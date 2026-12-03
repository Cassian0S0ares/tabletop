// Desenho do mapa em Canvas 2D. Unidade do mundo = 1 quadrado (1,5 m); origem no canto
// superior esquerdo do mapa, x para a direita, y para baixo (como na especificação, §3.7.3).

import { coveredSquares, formatRemaining, remaining, SHAPE_LABEL, tracePath } from "./areas.js";
import { KIND_ORDER, SCALE_MAX, SCALE_MIN, visualRect } from "./state.js";

const PALETTE = ["#c0392b", "#d35400", "#b7950b", "#1e8449", "#117a8b", "#2e5fb7", "#7d3c98", "#a04668"];

function colorFor(item) {
  if (item.color) return item.color;
  let hash = 0;
  for (const ch of item.name) hash = (hash * 31 + ch.codePointAt(0)) >>> 0;
  return PALETTE[hash % PALETTE.length];
}

function initials(name) {
  const parts = name.trim().split(/\s+/);
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2)).toUpperCase();
}

export function createRenderer(canvas, store) {
  const ctx = canvas.getContext("2d");
  const images = new Map();
  let dpr = 1;
  let queued = false;

  function image(url) {
    if (!url) return null;
    let entry = images.get(url);
    if (!entry) {
      entry = new Image();
      entry.onload = request;
      entry.src = url;
      images.set(url, entry);
    }
    return entry.complete && entry.naturalWidth ? entry : null;
  }

  function request() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(draw);
  }

  function resize() {
    dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    canvas.width = Math.max(1, Math.round(rect.width * dpr));
    canvas.height = Math.max(1, Math.round(rect.height * dpr));
    request();
  }
  new ResizeObserver(resize).observe(canvas);

  // --- Coordenadas ---------------------------------------------------------------------------
  const view = () => store.view;
  const toWorld = (px, py) => [(px - view().ox) / view().scale, (py - view().oy) / view().scale];
  const toScreen = (wx, wy) => [view().ox + wx * view().scale, view().oy + wy * view().scale];

  function clampScale(s) {
    return Math.min(SCALE_MAX, Math.max(SCALE_MIN, s));
  }

  function fit() {
    const rect = canvas.getBoundingClientRect();
    if (!store.map || !rect.width) return;
    const scale = clampScale(Math.min(rect.width / store.map.cols, rect.height / store.map.rows) * 0.95);
    view().scale = scale;
    view().ox = (rect.width - store.map.cols * scale) / 2;
    view().oy = (rect.height - store.map.rows * scale) / 2;
    store.changed("view");
  }

  function zoomAt(factor, px, py) {
    const v = view();
    const next = clampScale(v.scale * factor);
    const k = next / v.scale;
    v.ox = px - (px - v.ox) * k;
    v.oy = py - (py - v.oy) * k;
    v.scale = next;
    store.changed("view");
  }

  function centerOn(cx, cy) {
    const rect = canvas.getBoundingClientRect();
    const v = view();
    v.ox = rect.width / 2 - cx * v.scale;
    v.oy = rect.height / 2 - cy * v.scale;
    store.changed("view");
  }

  function viewCenterWorld() {
    const rect = canvas.getBoundingClientRect();
    return toWorld(rect.width / 2, rect.height / 2);
  }

  // --- Acerto de toque/clique ----------------------------------------------------------------
  function hitTest(wx, wy, includeBackground = false) {
    const list = store.sortedItems().reverse(); // de cima para baixo
    for (const item of list) {
      if (item.kind === "map_image" && !includeBackground && !store.editBackground) continue;
      // Leva o ponto para o referencial do item (desfaz a rotação) e testa o retângulo
      const rad = (item.rotation * Math.PI) / 180;
      const dx = wx - (item.x + item.w / 2);
      const dy = wy - (item.y + item.h / 2);
      const lx = dx * Math.cos(rad) + dy * Math.sin(rad);
      const ly = -dx * Math.sin(rad) + dy * Math.cos(rad);
      if (Math.abs(lx) <= item.w / 2 && Math.abs(ly) <= item.h / 2) return item;
    }
    return null;
  }

  // --- Redimensionamento (só mestre) -----------------------------------------------------------
  const HANDLE_PX = 11; // lado visual da alça
  const HANDLE_HIT = 14; // área de acerto (maior, para o toque)

  /** Item com a prévia do redimensionamento aplicada (se for o item sendo redimensionado). */
  function eff(item) {
    const r = store.resize;
    return r && r.id === item.id ? { ...item, ...r.rect } : item;
  }

  /** Alças de tamanho e de giro: qualquer participante, exceto em item travado (só o mestre). */
  function canResize(item) {
    if (!item || !item.can_adjust) return false;
    if (item.locked && !store.isDm) return false;
    return item.kind !== "map_image" || store.editBackground;
  }

  /** Cantos do item no mundo, já girados (nw/ne/sw/se são relativos ao item, não à tela). */
  function corners(item) {
    const cx = item.x + item.w / 2;
    const cy = item.y + item.h / 2;
    const rad = (item.rotation * Math.PI) / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    const at = (sx, sy) => {
      const lx = (sx * item.w) / 2;
      const ly = (sy * item.h) / 2;
      return [cx + lx * cos - ly * sin, cy + lx * sin + ly * cos];
    };
    return { nw: at(-1, -1), ne: at(1, -1), sw: at(-1, 1), se: at(1, 1) };
  }

  const OUTWARD = { nw: [-1, -1], ne: [1, -1], sw: [-1, 1], se: [1, 1] };
  const ROTATE_REACH = 44; // px além do canto, na diagonal, onde o giro fica disponível

  /** Canto cuja diagonal externa está sob o ponto (px de tela): zona de girar. */
  function rotateAt(px, py) {
    const sel = store.selected();
    if (!canResize(sel)) return null;
    const item = eff(sel);
    const rad = (item.rotation * Math.PI) / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    const v = view();
    for (const [name, [cx, cy]] of Object.entries(corners(item))) {
      const ddx = px - (v.ox + cx * v.scale);
      const ddy = py - (v.oy + cy * v.scale);
      const [ox, oy] = OUTWARD[name];
      const dx = (ddx * cos + ddy * sin) * ox; // no referencial do item
      const dy = (-ddx * sin + ddy * cos) * oy;
      if (dx >= 0 && dy >= 0 && dx <= ROTATE_REACH && dy <= ROTATE_REACH) return name;
    }
    return null;
  }

  function drawRotateIcons(item) {
    const names = store.touchMode ? Object.keys(OUTWARD) : store.hoverRotate ? [store.hoverRotate] : [];
    if (!names.length) return;
    const v = view();
    const all = corners(item);
    const rad = (item.rotation * Math.PI) / 180;
    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    for (const name of names) {
      const [cx, cy] = all[name];
      const [ox, oy] = OUTWARD[name];
      const sx = v.ox + cx * v.scale + (ox * 22 * Math.cos(rad) - oy * 22 * Math.sin(rad));
      const sy = v.oy + cy * v.scale + (ox * 22 * Math.sin(rad) + oy * 22 * Math.cos(rad));
      ctx.beginPath();
      ctx.arc(sx, sy, 13, 0, Math.PI * 2);
      ctx.fillStyle = "#7c5cff";
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#fff";
      ctx.stroke();
      ctx.fillStyle = "#fff";
      ctx.font = "600 16px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("↻", sx, sy + 1);
    }
    ctx.restore();
  }

  /** Qual alça do item selecionado está sob o ponto (px de tela), ou null. */
  function handleAt(px, py) {
    const sel = store.selected();
    if (!canResize(sel)) return null;
    const v = view();
    for (const [name, [cx, cy]] of Object.entries(corners(eff(sel)))) {
      if (Math.abs(px - (v.ox + cx * v.scale)) <= HANDLE_HIT && Math.abs(py - (v.oy + cy * v.scale)) <= HANDLE_HIT) return name;
    }
    return null;
  }

  function drawHandles(item) {
    const v = view();
    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    for (const [cx, cy] of Object.values(corners(item))) {
      const sx = v.ox + cx * v.scale;
      const sy = v.oy + cy * v.scale;
      ctx.fillStyle = "#fff";
      ctx.strokeStyle = "#7c5cff";
      ctx.lineWidth = 2;
      ctx.fillRect(sx - HANDLE_PX / 2, sy - HANDLE_PX / 2, HANDLE_PX, HANDLE_PX);
      ctx.strokeRect(sx - HANDLE_PX / 2, sy - HANDLE_PX / 2, HANDLE_PX, HANDLE_PX);
    }
    ctx.restore();
  }

  // --- Desenho -------------------------------------------------------------------------------
  function position(item) {
    const d = store.drag;
    if (d && d.id === item.id) return [d.tx, d.ty]; // segue o ponteiro, preso aos limites
    const remote = store.remote.get(item.id);
    return remote ? [remote.x, remote.y] : [item.x, item.y]; // arrasto de outra pessoa, suavizado
  }

  function drawImageItem(item, img, x, y) {
    ctx.save();
    ctx.translate(x + item.w / 2, y + item.h / 2);
    ctx.rotate((item.rotation * Math.PI) / 180);
    ctx.drawImage(img, -item.w / 2, -item.h / 2, item.w, item.h);
    ctx.restore();
  }

  function drawObject(item, x, y) {
    const img = image(item.asset_url);
    if (img) return drawImageItem(item, img, x, y);
    ctx.save();
    ctx.translate(x + item.w / 2, y + item.h / 2);
    ctx.rotate((item.rotation * Math.PI) / 180);
    ctx.fillStyle = colorFor(item);
    ctx.globalAlpha *= 0.9;
    ctx.fillRect(-item.w / 2 + 0.05, -item.h / 2 + 0.05, item.w - 0.1, item.h - 0.1);
    ctx.restore();
    ctx.globalAlpha = 1;
    label(initials(item.name), x + item.w / 2, y + item.h / 2, Math.min(item.w, item.h) * 0.4);
  }

  // Texto é desenhado em coordenadas de TELA: fontes de fração de pixel (mundo em quadrados)
  // são mal tratadas por alguns navegadores. `size` e a posição vêm em unidades do mundo.
  function label(text, wx, wy, size, color = "#fff") {
    const v = view();
    const px = size * v.scale;
    if (px < 7) return; // pequeno demais para ler
    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.font = `600 ${px}px system-ui, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = color;
    ctx.fillText(text, v.ox + wx * v.scale, v.oy + wy * v.scale);
    ctx.restore();
  }

  /** Rótulo em pílula escura (legível sobre tokens e áreas), com borda na cor da área. */
  function pill(text, wx, wy, size, border) {
    const v = view();
    const px = size * v.scale;
    if (px < 7) return;
    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.font = `600 ${px}px system-ui, sans-serif`;
    const w = ctx.measureText(text).width + px * 1.1;
    const hgt = px * 1.6;
    const sx = v.ox + wx * v.scale;
    const sy = v.oy + wy * v.scale;
    ctx.beginPath();
    ctx.roundRect(sx - w / 2, sy - hgt / 2, w, hgt, hgt / 2);
    ctx.fillStyle = "rgba(15, 17, 23, 0.85)";
    ctx.fill();
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = border;
    ctx.stroke();
    ctx.fillStyle = "#fff";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, sx, sy + px * 0.04);
    ctx.restore();
  }

  function drawToken(item, x, y) {
    const cx = x + item.w / 2;
    const cy = y + item.h / 2;
    const r = (item.w / 2) * 0.92;
    const img = image(item.asset_url);
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.clip();
    if (img) {
      ctx.translate(cx, cy);
      ctx.rotate((item.rotation * Math.PI) / 180);
      ctx.translate(-cx, -cy);
      // "cover": preenche o círculo sem distorcer
      const side = Math.min(img.naturalWidth, img.naturalHeight);
      const sx = (img.naturalWidth - side) / 2;
      const sy = (img.naturalHeight - side) / 2;
      ctx.drawImage(img, sx, sy, side, side, cx - r, cy - r, r * 2, r * 2);
    } else {
      ctx.fillStyle = colorFor(item);
      ctx.fill();
    }
    ctx.restore();
    if (!img) label(initials(item.name), cx, cy, item.w * 0.38);

    const selected = store.selectedId === item.id;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.lineWidth = selected ? 0.1 : 0.07;
    ctx.strokeStyle = selected ? "#ffffff" : item.can_move && !store.isDm ? "#9b86ff" : "rgba(0,0,0,.65)";
    ctx.stroke();
  }

  function drawBadges(item, x, y) {
    if (!store.isDm) return;
    const marks = (item.locked ? "🔒" : "") + (item.visible_to_players === false ? "🚫" : "");
    if (marks) label(marks, x + item.w - 0.2, y + 0.2, 0.3);
  }

  /** Aproxima a posição mostrada da última recebida (suaviza os pulos entre mensagens). */
  function stepRemote() {
    let moving = false;
    for (const e of store.remote.values()) {
      const dx = e.tx - e.x;
      const dy = e.ty - e.y;
      if (Math.abs(dx) > 0.002 || Math.abs(dy) > 0.002) {
        e.x += dx * 0.45;
        e.y += dy * 0.45;
        moving = true;
      } else {
        e.x = e.tx;
        e.y = e.ty;
      }
    }
    return moving;
  }

  // --- Áreas de efeito -------------------------------------------------------------------------
  /** Áreas a desenhar: as do servidor ainda valendo + a que eu estou posicionando (local). */
  function visibleAreas() {
    const draft = store.draftArea;
    const list = [...store.areas.values()].filter((a) => a.id !== draft?.id && remaining(a, store.clockOffset) !== 0);
    if (draft) list.push(draft);
    return list;
  }

  function drawAreas(areas) {
    const { cols, rows } = store.map;
    for (const area of areas) {
      const preview = area.status === "preview";
      // Quadrados cobertos (regra do centro): ajudam a ler a área na grade
      // Quadrados que contam (regra do centro): tom leve, só para ler a grade
      ctx.fillStyle = area.color;
      ctx.globalAlpha = preview ? 0.08 : 0.12;
      for (const [c, r] of coveredSquares(area, cols, rows)) ctx.fillRect(c + 0.04, r + 0.04, 0.92, 0.92);
      // A forma em si, mais forte
      ctx.globalAlpha = preview ? 0.16 : 0.24;
      tracePath(ctx, area);
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.setLineDash(preview ? [0.3, 0.2] : []); // tracejado em preview, contínuo confirmada
      ctx.lineWidth = preview ? 0.07 : 0.1;
      ctx.strokeStyle = area.color;
      tracePath(ctx, area);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.arc(area.origin.x, area.origin.y, 0.12, 0, Math.PI * 2);
      ctx.fillStyle = area.color;
      ctx.fill();
    }
  }

  function drawAreaLabels(areas) {
    for (const area of areas) {
      const left = remaining(area, store.clockOffset);
      let text = area.label || SHAPE_LABEL[area.shape];
      if (area.shape === "cylinder" && area.height) text += ` · alt. ${area.height} q`;
      if (left !== null) text += ` · ${formatRemaining(left)}`;
      if (area.status === "preview") text = `✎ ${text}`;
      pill(text, area.origin.x, area.origin.y - 0.6, 0.32, area.color);
    }
  }

  /** Tokens atingidos: anel na cor da área E um ícone (não depende só da cor, §9.5). */
  function drawAffected(areas) {
    const hit = new Map();
    for (const area of areas) for (const id of area.affected_token_ids || []) if (!hit.has(id)) hit.set(id, area.color);
    for (const [id, color] of hit) {
      const item = store.items.get(id);
      if (!item) continue;
      const [x, y] = position(item);
      const cx = x + item.w / 2;
      const cy = y + item.h / 2;
      ctx.beginPath();
      ctx.arc(cx, cy, item.w / 2 + 0.08, 0, Math.PI * 2);
      ctx.lineWidth = 0.14;
      ctx.strokeStyle = color;
      ctx.stroke();
      // Selo no canto (não depende só da cor): círculo escuro com ✸ na cor da área
      const bx = x + item.w - 0.08;
      const by = y + 0.08;
      ctx.beginPath();
      ctx.arc(bx, by, 0.24, 0, Math.PI * 2);
      ctx.fillStyle = "#0f1117";
      ctx.fill();
      ctx.lineWidth = 0.05;
      ctx.strokeStyle = color;
      ctx.stroke();
      label("✸", bx, by + 0.01, 0.34, color);
    }
  }

  function draw() {
    queued = false;
    const animating = stepRemote();
    const { cols, rows } = store.map || { cols: 0, rows: 0 };
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = "#0d0f14";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    if (!store.map) return;

    const v = view();
    ctx.setTransform(dpr * v.scale, 0, 0, dpr * v.scale, dpr * v.ox, dpr * v.oy);
    ctx.fillStyle = "#1a1d26";
    ctx.fillRect(0, 0, cols, rows);

    const items = store.sortedItems().map(eff);
    const ghost = (item) => (store.isDm && item.visible_to_players === false ? 0.45 : 1);

    for (const item of items.filter((i) => i.kind === "map_image")) {
      const img = image(item.asset_url);
      ctx.globalAlpha = ghost(item);
      if (img) drawImageItem(item, img, ...position(item));
      ctx.globalAlpha = 1;
    }

    if (store.showGrid && v.scale >= 10) {
      ctx.beginPath();
      for (let c = 0; c <= cols; c++) (ctx.moveTo(c, 0), ctx.lineTo(c, rows));
      for (let r = 0; r <= rows; r++) (ctx.moveTo(0, r), ctx.lineTo(cols, r));
      ctx.lineWidth = 1 / v.scale;
      ctx.strokeStyle = "rgba(255,255,255,.2)";
      ctx.stroke();
    }
    ctx.lineWidth = 2 / v.scale;
    ctx.strokeStyle = "rgba(255,255,255,.45)";
    ctx.strokeRect(0, 0, cols, rows);

    const areas = visibleAreas();
    drawAreas(areas);

    for (const kind of ["object", "token"]) {
      for (const item of items.filter((i) => i.kind === kind)) {
        ctx.globalAlpha = ghost(item);
        const [x, y] = position(item);
        if (kind === "object") drawObject(item, x, y);
        else drawToken(item, x, y);
        ctx.globalAlpha = 1;
        drawBadges(item, x, y);
      }
    }

    drawAffected(areas);
    drawAreaLabels(areas);

    const selRaw = store.selected();
    const sel = selRaw && eff(selRaw);
    if (sel && (sel.kind !== "token" || canResize(sel))) {
      const [x, y] = position(sel);
      ctx.save();
      ctx.translate(x + sel.w / 2, y + sel.h / 2);
      ctx.rotate((sel.rotation * Math.PI) / 180);
      ctx.setLineDash([0.2, 0.15]);
      ctx.lineWidth = 0.06;
      ctx.strokeStyle = "#fff";
      ctx.strokeRect(-sel.w / 2, -sel.h / 2, sel.w, sel.h);
      ctx.restore();
    }
    if (sel && canResize(sel)) {
      drawHandles(sel);
      drawRotateIcons(sel);
    }
    if (animating) request();
  }

  store.subscribe(request);
  return { request, resize, fit, zoomAt, centerOn, viewCenterWorld, hitTest, toWorld, clampScale, handleAt, rotateAt, canResize, toScreen };
}

export { KIND_ORDER };
