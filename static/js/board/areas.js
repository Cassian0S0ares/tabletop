// Áreas de efeito no cliente: a mesma geometria do servidor (apps/board/geometry.py), usada só
// para desenhar na hora. Quem decide os tokens atingidos é o servidor (RF-068).

export const SHAPES = [
  ["sphere", "Esfera", "◯"],
  ["cylinder", "Cilindro", "◎"],
  ["cube", "Cubo", "▢"],
  ["cone", "Cone", "◁"],
  ["line", "Linha", "━"],
];
export const SHAPE_LABEL = Object.fromEntries(SHAPES.map(([key, label]) => [key, label]));
export const SIZE_LABEL = { sphere: "Raio", cylinder: "Raio", cube: "Lado", cone: "Comprimento", line: "Comprimento" };

// Paleta fixa (a mesma do servidor, services/areas.py)
export const PALETTE = ["#e5484d", "#f76b15", "#ffc53d", "#46a758", "#12a594", "#0090ff", "#8e4ec6", "#d6409f"];
export const DEFAULT_COLOR = "#f76b15";

// Atalhos (§3.7.4). Valores do SRD 5.1, escritos de memória: confira na edição de 2024.
export const SPELLS = [
  { name: "Bola de Fogo", shape: "sphere", size: 4 },
  { name: "Cone de Frio", shape: "cone", size: 12 },
  { name: "Mãos Flamejantes", shape: "cone", size: 3 },
  { name: "Relâmpago", shape: "line", size: 20, width: 1 },
  { name: "Onda Trovejante", shape: "cube", size: 3 },
  { name: "Coluna de Chamas", shape: "cylinder", size: 2, height: 8 },
];

export const DURATIONS = [
  [30, "30 s"],
  [120, "2 min"],
  [600, "10 min"],
  [null, "Até remover"],
];

const EPS = 1e-9;

/** Ponto dentro da área? (fronteira incluída) */
export function contains(area, px, py) {
  const { x: ox, y: oy } = area.origin;
  const dx = px - ox;
  const dy = py - oy;
  if (area.shape === "sphere" || area.shape === "cylinder") return dx * dx + dy * dy <= area.size ** 2 + EPS;
  const rad = (area.direction_deg * Math.PI) / 180;
  const t = dx * Math.cos(rad) + dy * Math.sin(rad);
  const s = -dx * Math.sin(rad) + dy * Math.cos(rad);
  if (t < -EPS || t > area.size + EPS) return false;
  const half = area.shape === "cone" ? t / 2 : area.shape === "line" ? (area.width || 1) / 2 : area.size / 2;
  return Math.abs(s) <= half + EPS;
}

/** Quadrados cujo centro está dentro (para sombrear a grade). */
export function coveredSquares(area, cols, rows) {
  const reach = area.size + (area.width || 0) + 1;
  const { x: ox, y: oy } = area.origin;
  const out = [];
  for (let c = Math.max(0, Math.floor(ox - reach)); c < Math.min(cols, Math.ceil(ox + reach)); c++) {
    for (let r = Math.max(0, Math.floor(oy - reach)); r < Math.min(rows, Math.ceil(oy + reach)); r++) {
      if (contains(area, c + 0.5, r + 0.5)) out.push([c, r]);
    }
  }
  return out;
}

/** Traça o contorno da forma no contexto (coordenadas do mundo). */
export function tracePath(ctx, area) {
  const { x: ox, y: oy } = area.origin;
  ctx.beginPath();
  if (area.shape === "sphere" || area.shape === "cylinder") {
    ctx.arc(ox, oy, area.size, 0, Math.PI * 2);
    return;
  }
  const rad = (area.direction_deg * Math.PI) / 180;
  const cos = Math.cos(rad);
  const sin = Math.sin(rad);
  const at = (t, s) => [ox + t * cos - s * sin, oy + t * sin + s * cos];
  const half = area.shape === "line" ? (area.width || 1) / 2 : area.size / 2;
  const points =
    area.shape === "cone"
      ? [at(0, 0), at(area.size, -half), at(area.size, half)]
      : [at(0, -half), at(area.size, -half), at(area.size, half), at(0, half)];
  ctx.moveTo(...points[0]);
  for (const p of points.slice(1)) ctx.lineTo(...p);
  ctx.closePath();
}

/** Origem encaixada no vértice (inteiro) ou no centro do quadrado (x,5). */
export function snapOrigin(wx, wy, mode, cols, rows) {
  const snap = (v, max) => {
    const n = mode === "center" ? Math.floor(v) + 0.5 : Math.round(v);
    return Math.min(Math.max(n, 0), max);
  };
  return { x: snap(wx, cols), y: snap(wy, rows) };
}

/** Segundos que faltam (null = até remover). `offset` = relógio do servidor − local, em ms. */
export function remaining(area, offset = 0) {
  if (area.status !== "active" || !area.expires_at) return null;
  return Math.max(0, (Date.parse(area.expires_at) - (Date.now() + offset)) / 1000);
}

export function formatRemaining(seconds) {
  const s = Math.ceil(seconds);
  return s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : `${s} s`;
}

export function describeSize(area) {
  const meters = (n) => `${String(n * 1.5).replace(".", ",")} m`;
  let text = `${SIZE_LABEL[area.shape]} ${area.size} q (${meters(area.size)})`;
  if (area.shape === "line") text += ` × ${area.width || 1} q`;
  if (area.shape === "cylinder" && area.height) text += ` · altura ${area.height} q (${meters(area.height)})`;
  return text;
}
