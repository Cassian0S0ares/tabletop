// Condições e efeitos de status dos tokens. O catálogo vem do servidor (snapshot.config.conditions);
// aqui ficam só as funções de leitura, usadas pelo painel e pelo desenho.

export const EXHAUSTION = "exhaustion";

/** "exhaustion:3" -> { base: "exhaustion", level: 3 }; "rage" -> { base: "rage", level: null }. */
export function parseCondition(raw) {
  const [base, level] = String(raw).split(":");
  return { base, level: level ? Number(level) : null };
}

export function catalogOf(store) {
  return store.conditionCatalog || { items: [], groups: [], byKey: new Map() };
}

/** Indexa o catálogo recebido (chamado ao carregar o snapshot). */
export function indexCatalog(raw) {
  const items = raw?.items || [];
  return { items, groups: raw?.groups || [], byKey: new Map(items.map((c) => [c.key, c])) };
}

/** Entradas ativas do item, já ligadas ao catálogo e na ordem em que foram marcadas. */
export function activeConditions(store, item) {
  const { byKey } = catalogOf(store);
  const out = [];
  for (const raw of item.conditions || []) {
    const { base, level } = parseCondition(raw);
    const def = byKey.get(base);
    if (def) out.push({ ...def, raw, level });
  }
  return out;
}

export function conditionName(entry) {
  return entry.level ? `${entry.name} ${entry.level}` : entry.name;
}

/** Efeitos visuais somados de todas as condições ativas (vários efeitos convivem). */
export function visualEffects(entries) {
  const fx = new Set(entries.map((e) => e.fx).filter(Boolean));
  return {
    ghost: fx.has("ghost"),
    gray: fx.has("gray"),
    dim: fx.has("dim"),
    tilt: fx.has("tilt"),
    glow: entries.filter((e) => e.fx === "glow" || e.fx === "pulse"),
    pulse: fx.has("pulse"),
  };
}
