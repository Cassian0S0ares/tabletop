// Ferramenta de área (§9.5): forma → tamanho → toque no mapa para a origem → arrastar para
// apontar → Confirmar. O preview vai ao servidor até 15 vezes por segundo; ele devolve os tokens
// atingidos (a forma é desenhada aqui na hora, mas a lista de atingidos é sempre a do servidor).

import { COVER_MODES, DEFAULT_COLOR, DURATIONS, PALETTE, SHAPES, SIZE_LABEL, SPELLS, snapOrigin } from "./areas.js";
import { h, toast } from "./dom.js";

const SEND_INTERVAL = 66; // ms (15/s)
const AIM_MIN = 0.3; // quadrados: abaixo disso o arrasto não muda a direção

function metersOk(value) {
  const n = Number(String(value).replace(",", "."));
  return Number.isFinite(n) && n > 0 && Math.abs(n / 1.5 - Math.round(n / 1.5)) < 1e-9 ? Math.round(n / 1.5) : null;
}

export function createAreaTool(host, store, live, describe) {
  const panel = h("div", { class: "area-tool", hidden: true, role: "dialog", "aria-label": "Área de efeito" });
  host.append(panel);

  let draft = null; // parâmetros locais { shape, size, width, height, label, color, origin, direction_deg }
  let opts = null; // { unit, snap, ttl, caster }
  let areaId = null;
  let creating = null; // promessa do area.create em andamento
  let aiming = false;
  let sendTimer = null;
  let sentAt = 0;
  let pending = null; // alterações ainda não enviadas
  let error = "";

  const casters = () =>
    store.sortedItems().filter((i) => i.kind === "token" && (store.isDm || i.controller_ids.includes(store.me.member_id)));

  function open() {
    if (store.readOnly) return toast("Sem conexão: somente leitura até reconectar.", true);
    if (draft) return;
    const mine = casters();
    if (!store.isDm && !mine.length) return toast("O mestre precisa liberar um token seu para você lançar áreas.", true);
    draft = { shape: "sphere", size: 4, width: 1, height: null, label: "", color: DEFAULT_COLOR, origin: null, direction_deg: 0, cover_mode: "center" };
    opts = { unit: "q", snap: "vertex", ttl: 120, caster: store.isDm ? "" : mine[0].id };
    areaId = null;
    error = "";
    store.tool = "area";
    publish();
    render();
  }

  /** Fecha a ferramenta. `cancel`: remove o preview no servidor. */
  function close(cancel = true) {
    if (!draft) return;
    clearTimeout(sendTimer);
    if (cancel && areaId) live.command("area.remove", { area_id: areaId }).catch(() => {});
    draft = opts = pending = null;
    areaId = creating = null;
    aiming = false;
    store.tool = null;
    store.draftArea = null;
    panel.hidden = true;
    store.changed("data");
  }

  /** Atualiza o desenho local (o que a pessoa vê enquanto mexe). */
  function publish() {
    const server = areaId ? store.areas.get(areaId) : null;
    store.draftArea = draft.origin
      ? {
          ...draft,
          id: areaId || "draft",
          status: "preview",
          affected_token_ids: server?.affected_token_ids || [],
          created_by: store.me.member_id,
        }
      : null;
    store.changed("view");
  }

  function change(fields, { rerender = false } = {}) {
    Object.assign(draft, fields);
    pending = { ...(pending || {}), ...fields };
    publish();
    if (rerender) render();
    schedule();
  }

  function schedule() {
    if (!draft.origin || sendTimer) return;
    sendTimer = setTimeout(flush, Math.max(0, SEND_INTERVAL - (Date.now() - sentAt)));
  }

  async function flush() {
    sendTimer = null;
    if (!draft?.origin || !pending) return;
    if (!areaId) {
      if (creating) return; // aguarda o ack; o que mudar até lá vai depois
      const payload = { ...draft, map_id: store.map.id, caster_token_id: opts.caster || null };
      pending = null;
      creating = live.command("area.create", payload);
      try {
        const result = await creating;
        if (!draft) return void live.command("area.remove", { area_id: result.area.id }).catch(() => {});
        areaId = result.area.id;
        store.areas.set(areaId, result.area);
        publish();
      } catch (e) {
        showError(describe(e));
        draft.origin = null;
        publish();
      } finally {
        creating = null;
      }
      if (pending) schedule();
      return;
    }
    const changes = pending;
    pending = null;
    sentAt = Date.now();
    live.send({ type: "area.update", payload: { area_id: areaId, changes } });
  }

  function showError(message) {
    error = message;
    render();
  }

  // --- Mapa: tocar posiciona, arrastar aponta ------------------------------------------------
  function pointer(kind, wx, wy, e) {
    if (!draft || !store.map) return;
    if (kind === "down") {
      const origin = snapOrigin(wx, wy, opts.snap, store.map.cols, store.map.rows);
      aiming = true;
      change({ origin }, { rerender: !draft.origin }); // a dica muda depois do primeiro toque
    } else if (kind === "move" && aiming && draft.origin) {
      if (draft.shape === "sphere" || draft.shape === "cylinder") return;
      const dx = wx - draft.origin.x;
      const dy = wy - draft.origin.y;
      if (Math.hypot(dx, dy) < AIM_MIN) return;
      const raw = (Math.atan2(dy, dx) * 180) / Math.PI;
      const step = e?.shiftKey ? 1 : 45; // Shift = ângulo livre
      const direction_deg = (((Math.round(raw / step) * step) % 360) + 360) % 360;
      if (direction_deg !== draft.direction_deg) change({ direction_deg });
    } else if (kind === "up") {
      aiming = false;
    }
  }

  async function confirm() {
    if (!areaId) return showError("Toque no mapa para posicionar a área.");
    clearTimeout(sendTimer);
    await flush();
    try {
      await live.command("area.confirm", { area_id: areaId, ttl_seconds: opts.ttl });
      const label = draft.label || "Área";
      close(false);
      toast(`${label} confirmada.`);
    } catch (e) {
      showError(describe(e));
    }
  }

  /** O servidor removeu meu preview (o mestre apagou, expirou, trocou o mapa). */
  function removed(id) {
    if (draft && id === areaId) {
      close(false);
      toast("A área foi removida.", true);
    }
  }

  // --- Formulário --------------------------------------------------------------------------
  function sizeField(label, key, { optional = false } = {}) {
    const value = draft[key];
    const shown = value == null ? "" : opts.unit === "m" ? String(value * 1.5).replace(".", ",") : String(value);
    const hint = h("small", { class: "muted" }, value ? `${value} q = ${String(value * 1.5).replace(".", ",")} m (${value * 5} pés)` : "");
    const input = h("input", {
      type: "text",
      inputMode: "decimal",
      value: shown,
      "aria-label": label,
      onChange: (e) => {
        const raw = e.target.value.trim();
        if (optional && raw === "") return change({ [key]: null }, { rerender: true });
        const squares = opts.unit === "m" ? metersOk(raw) : Number(raw);
        if (opts.unit === "m" && squares === null) return showError("Use múltiplos de 1,5 m (1 quadrado).");
        if (!Number.isInteger(squares) || squares < 1 || squares > 60) return showError("Tamanho de 1 a 60 quadrados.");
        error = "";
        change({ [key]: squares }, { rerender: true });
      },
    });
    const head = key === "size"
      ? h("div", { class: "field-head" }, h("label", {}, label),
          segmented([["q", "quadrados"], ["m", "metros"]], opts.unit, (unit) => ((opts.unit = unit), render()), "Unidade"))
      : h("label", {}, `${label} (${opts.unit === "m" ? "metros" : "quadrados"})`);
    return h("div", { class: "field" }, head, input, hint);
  }

  function segmented(options, value, onPick, labelText) {
    return h(
      "div",
      { class: "seg", role: "group", "aria-label": labelText },
      options.map(([v, text, title]) =>
        h("button", { type: "button", "aria-pressed": String(v === value), title: title || text, onClick: () => onPick(v) }, text),
      ),
    );
  }

  function render() {
    if (!draft) return;
    panel.hidden = false;
    const mine = casters();
    // replaceChildren escreveria "false" como texto: filtra os itens condicionais vazios
    const body = [
      h("div", { class: "area-tool-head" },
        h("strong", {}, "Área de efeito"),
        h("button", { type: "button", class: "item-bar-btn", "aria-label": "Fechar", onClick: () => close() }, "✕")),
      h("div", { class: "shape-grid", role: "group", "aria-label": "Forma" },
        SHAPES.map(([k, label, icon]) =>
          h("button", { type: "button", "aria-pressed": String(k === draft.shape), onClick: () => change({ shape: k }, { rerender: true }) },
            h("span", { class: "shape-icon", "aria-hidden": "true" }, icon), h("span", {}, label)))),
      h("div", { class: "field" },
        h("label", {}, "Atalho de magia"),
        h("select", {
          title: "Valores do SRD 5.1 (confira na edição de 2024)",
          onChange: (e) => {
            const spell = SPELLS[Number(e.target.value)];
            if (!spell) return;
            error = "";
            change({ shape: spell.shape, size: spell.size, width: spell.width || 1, height: spell.height || null, label: spell.name }, { rerender: true });
          },
        }, h("option", { value: "" }, "—"), SPELLS.map((s, i) => h("option", { value: String(i) }, s.name)))),
      sizeField(SIZE_LABEL[draft.shape], "size"),
      draft.shape === "line" && sizeField("Largura", "width"),
      draft.shape === "cylinder" && sizeField("Altura (informativa)", "height", { optional: true }),
      h("div", { class: "field" },
        h("label", {}, store.isDm ? "Lançador (opcional)" : "Lançador"),
        h("select", {
          disabled: !!areaId,
          onChange: (e) => (opts.caster = e.target.value),
        }, store.isDm && h("option", { value: "" }, "Nenhum"), mine.map((t) => {
          const o = h("option", { value: t.id }, t.name);
          o.selected = t.id === opts.caster;
          return o;
        }))),
      h("div", { class: "field" },
        h("label", {}, "Rótulo"),
        h("input", { type: "text", maxLength: 40, value: draft.label, placeholder: "Ex.: Bola de Fogo", onChange: (e) => change({ label: e.target.value }) })),
      h("div", { class: "swatches", role: "group", "aria-label": "Cor" },
        PALETTE.map((c) => h("button", { type: "button", class: "swatch", style: `background:${c}`, "aria-pressed": String(c === draft.color), "aria-label": `Cor ${c}`, onClick: () => change({ color: c }, { rerender: true }) }))),
      h("div", { class: "field" },
        h("label", { title: "Centro: o centro de um quadrado do token precisa estar na área. Qualquer parte: basta a área cobrir um pedaço do token." }, "Atingido se a área cobre"),
        segmented(COVER_MODES, draft.cover_mode, (cover_mode) => change({ cover_mode }, { rerender: true }), "Regra de atingido")),
      h("div", { class: "area-tool-row" },
        h("span", { class: "muted small" }, "Origem:"),
        segmented([["vertex", "Vértice"], ["center", "Centro"]], opts.snap, (snap) => ((opts.snap = snap), render()), "Encaixe da origem")),
      h("p", { class: `area-tool-hint${draft.origin ? "" : " is-waiting"}` }, draft.origin
        ? draft.shape === "sphere" || draft.shape === "cylinder" ? "Toque em outro ponto para mover." : "Arraste a partir da origem para apontar (Shift = ângulo livre)."
        : "Toque no mapa para posicionar a origem."),
    ];
    // Rodapé sempre visível: duração e Confirmar não somem atrás da rolagem
    const footer = [
      error && h("p", { class: "area-tool-error", role: "alert" }, error),
      h("div", { class: "area-tool-row" },
        h("span", { class: "muted small" }, "Duração"),
        segmented(DURATIONS.map(([v, text]) => [v, text]), opts.ttl, (ttl) => ((opts.ttl = ttl), render()), "Duração")),
      h("div", { class: "area-tool-actions" },
        h("button", { type: "button", class: "btn btn-ghost btn-sm", onClick: () => close() }, "Cancelar"),
        h("button", { type: "button", class: "btn btn-sm", disabled: !areaId, onClick: confirm }, "Confirmar")),
    ];
    const scroller = panel.querySelector(".area-tool-body");
    const keep = scroller ? scroller.scrollTop : 0; // re-render não volta a rolagem ao topo
    const bodyEl = h("div", { class: "area-tool-body" }, ...body.filter(Boolean));
    panel.replaceChildren(bodyEl, h("div", { class: "area-tool-foot" }, ...footer.filter(Boolean)));
    bodyEl.scrollTop = keep;
  }

  // Chegou a lista de atingidos do servidor para o meu preview: redesenha
  store.subscribe(() => {
    if (draft && areaId && store.draftArea) {
      const server = store.areas.get(areaId);
      if (server && server.affected_token_ids !== store.draftArea.affected_token_ids) {
        store.draftArea.affected_token_ids = server.affected_token_ids;
      }
      const confirmBtn = panel.querySelector(".area-tool-actions .btn:not(.btn-ghost)");
      if (confirmBtn) confirmBtn.disabled = false;
    }
  });

  return { open, close, pointer, removed, isOpen: () => !!draft, isMine: (id) => !!draft && id === areaId };
}
