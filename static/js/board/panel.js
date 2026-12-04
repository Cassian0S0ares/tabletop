// Painel lateral (desktop) / folha inferior (celular). Mestre: itens, imagens e mapas.
// Jogador: seus tokens, troca de imagem do próprio token e upload.
// Esta interface só esconde o que o usuário não pode fazer: quem decide é o servidor.

import { describeSize, formatRemaining, remaining, SHAPE_LABEL } from "./areas.js";
import { activeConditions, catalogOf, conditionName, EXHAUSTION, parseCondition } from "./conditions.js";
import { boardIcon, h } from "./dom.js";
import { canEditArea } from "./state.js";

const KIND_ICON = { map_image: "map", object: "object", secret: "hidden", token: "token" };
const KIND_LABEL = { map_image: "Fundo", object: "Objeto", secret: "Segredo", token: "Personagem" };
const TOKEN_SIZES = [
  [1, "Médio (1×1)"],
  [2, "Grande (2×2)"],
  [3, "Enorme (3×3)"],
  [4, "Imenso (4×4)"],
];
const MAX_UPLOAD = { dm: 10, player: 5 };

// --- Componentes pequenos -----------------------------------------------------------------

function field(label, control) {
  return h("div", { class: "field" }, h("label", {}, label), control);
}

function textInput(value, onInput, attrs = {}) {
  return h("input", { type: "text", value: value ?? "", maxLength: 60, onInput: (e) => onInput(e.target.value), ...attrs });
}

function numberInput(value, onInput, attrs = {}) {
  return h("input", { type: "number", value: value ?? "", onInput: (e) => onInput(e.target.value), ...attrs });
}

function check(label, checked, onChange) {
  return h("label", { class: "check" }, h("input", { type: "checkbox", checked: !!checked, onChange: (e) => onChange(e.target.checked) }), label);
}

function select(options, value, onChange) {
  const el = h("select", { onChange: (e) => onChange(e.target.value) }, options.map(([v, text]) => h("option", { value: v }, text)));
  el.value = String(value);
  return el;
}

/** Seletor de imagem da biblioteca. `value` é o id do asset (ou null). Atualiza o destaque sozinho. */
/** Miniatura do arquivo: a imagem, ou um selo "PDF". */
const preview = (a) => (a.content_type === "application/pdf" ? h("span", { class: "thumb-pdf" }, "PDF") : h("img", { src: a.url, alt: "", loading: "lazy" }));

function imagePicker(store, value, onPick, { allowNone = true, secret = false } = {}) {
  // PDF só serve para segredos
  const entries = store.assets.filter((a) => (secret ? a.secret : a.content_type !== "application/pdf")).map((a) => [a.id, preview(a)]);
  if (allowNone) entries.unshift([null, "Nenhuma"]);
  const buttons = entries.map(([id, content]) =>
    h("button", {
      type: "button",
      class: "thumb",
      "aria-pressed": String(id === value),
      title: id ? "Usar esta imagem" : "Sem imagem",
      onClick: () => {
        buttons.forEach((b) => b.setAttribute("aria-pressed", String(b === button(id))));
        onPick(id);
      },
    }, content),
  );
  const byId = new Map(entries.map(([id], i) => [id, buttons[i]]));
  const button = (id) => byId.get(id);
  return h("div", { class: "thumbs" }, buttons);
}

export function createPanel(root, store, actions) {
  const ui = {
    tab: "items",
    condOpen: {}, // grupos de condições abertos/fechados pelo usuário
    draft: { kind: "token", name: "", size: 1, w: 1, h: 1, color: "", asset_id: null, visible: true, controllers: [] },
  };

  const tabs = (entries) =>
    h("div", { class: "tabs", role: "tablist" }, entries.map(([id, label]) =>
      h("button", { class: "tab", role: "tab", "aria-selected": String(ui.tab === id), onClick: () => { ui.tab = id; render(); } }, label),
    ));

  function uploader() {
    const input = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp", hidden: true, onChange: async (e) => {
      const file = e.target.files[0];
      e.target.value = "";
      if (file) await actions.uploadAsset(file);
    } });
    const limit = MAX_UPLOAD[store.isDm ? "dm" : "player"];
    return h("div", { class: "field" }, input,
      h("button", { class: "btn btn-sm", type: "button", onClick: () => input.click() }, "Enviar imagem"),
      h("p", { class: "muted small" }, `PNG, JPEG ou WebP, até ${limit} MB.`));
  }

  function library() {
    return h("div", { class: "thumbs" }, store.assets.map((a) =>
      h("div", { class: "thumb", title: a.mine ? "Enviada por você" : `Enviada por ${store.memberName(a.uploaded_by)}` },
        preview(a),
        a.secret && h("span", { class: "thumb-tag", title: "Imagem secreta" }, boardIcon("hidden")),
        a.can_delete && h("button", { class: "del", type: "button", "aria-label": "Excluir imagem", onClick: () => actions.deleteAsset(a.id) }, "✕"),
      ),
    ));
  }

  // --- Condições e efeitos de status ---------------------------------------------------------

  /** Selos das condições ativas, com a regra resumida (visível a quem enxerga o token). */
  function activeList(item) {
    const active = activeConditions(store, item);
    if (!active.length) return h("p", { class: "muted small" }, "Nenhuma condição ativa.");
    return h("ul", { class: "cond-active" }, active.map((c) =>
      h("li", { style: `--cond:${c.color}` },
        h("span", { class: "cond-icon", "aria-hidden": "true" }, boardIcon(c.icon)),
        h("div", {}, h("strong", {}, conditionName(c)), h("p", { class: "muted small" }, c.rule)))));
  }

  /** Alternadores por grupo. Cada clique grava na hora (o servidor confere a permissão). */
  function conditionPicker(item) {
    const { items, groups } = catalogOf(store);
    const current = new Map((item.conditions || []).map((raw) => [parseCondition(raw).base, raw]));
    const save = (map) => actions.setConditions(item, [...map.values()]);
    const toggle = (key) => {
      const next = new Map(current);
      if (next.has(key)) next.delete(key);
      else next.set(key, key === EXHAUSTION ? `${EXHAUSTION}:1` : key);
      save(next);
    };
    const level = h("select", { class: "cond-level", "aria-label": "Nível de exaustão",
      onChange: (e) => save(new Map(current).set(EXHAUSTION, `${EXHAUSTION}:${e.target.value}`)) },
      [1, 2, 3, 4, 5, 6].map((n) => h("option", { value: n }, `Nível ${n}`)));
    if (current.has(EXHAUSTION)) level.value = String(parseCondition(current.get(EXHAUSTION)).level);
    return h("div", { class: "cond-picker" }, groups.map((g) =>
      h("details", {
        open: ui.condOpen[g.id] ?? (g.id === "condition" || items.some((c) => c.group === g.id && current.has(c.key))),
        onToggle: (e) => { ui.condOpen[g.id] = e.currentTarget.open; },
      },
        h("summary", {}, g.name, " ", h("small", { class: "muted" }, `(${items.filter((c) => c.group === g.id && current.has(c.key)).length} ativas)`)),
        h("div", { class: "cond-grid" }, items.filter((c) => c.group === g.id).map((c) =>
          h("button", { type: "button", class: "cond-chip", style: `--cond:${c.color}`, title: c.rule,
            "aria-pressed": String(current.has(c.key)), onClick: () => toggle(c.key) },
            h("span", { class: "cond-icon", "aria-hidden": "true" }, boardIcon(c.icon)), c.name))),
        g.id === "condition" && current.has(EXHAUSTION) && level)));
  }

  /** Bloco completo: ativas + (se puder) o seletor. */
  function conditionsBlock(item) {
    if (item.kind !== "token") return null;
    return h("div", { class: "cond-block" },
      h("h4", {}, "Condições e efeitos"),
      activeList(item),
      item.can_set_conditions && conditionPicker(item));
  }

  // --- Mestre: itens -----------------------------------------------------------------------

  function itemList() {
    const items = store.sortedItems();
    if (!items.length) return h("p", { class: "muted" }, "Nenhum item neste mapa. Crie o primeiro abaixo.");
    return h("div", {}, items.map((i) =>
      h("button", { class: "item-row", type: "button", "aria-current": String(i.id === store.selectedId), onClick: () => actions.select(i.id, true) },
        boardIcon(KIND_ICON[i.kind]),
        h("span", { class: "grow" }, i.name),
        i.locked && h("span", { title: "Travado" }, boardIcon("lock")),
        i.visible_to_players === false && h("span", { title: "Oculto dos jogadores" }, boardIcon("blinded")),
      ),
    ));
  }

  function controllersBox(initial, onChange) {
    const players = store.members.filter((m) => m.role === "player");
    if (!players.length) return h("p", { class: "muted small" }, "Nenhum jogador na mesa ainda.");
    const chosen = new Set(initial);
    return h("div", {}, players.map((m) =>
      check(m.display_name, chosen.has(m.id), (on) => {
        if (on) chosen.add(m.id); else chosen.delete(m.id);
        onChange([...chosen]);
      }),
    ));
  }

  function itemEditor(item) {
    const edit = { ...item, controller_ids: [...item.controller_ids] };
    const size = item.kind === "token"
      ? field("Tamanho", select(TOKEN_SIZES, item.w, (v) => { edit.w = edit.h = Number(v); }))
      : h("div", { class: "grid2" }, field("Largura", numberInput(item.w, (v) => { edit.w = v; }, { step: "0.25", min: "0.25" })), field("Altura", numberInput(item.h, (v) => { edit.h = v; }, { step: "0.25", min: "0.25" })));
    return h("div", { class: "card-inner" },
      h("h3", {}, `${KIND_LABEL[item.kind]}: ${item.name}`),
      conditionsBlock(item),
      field("Nome", textInput(item.name, (v) => { edit.name = v; })),
      size,
      h("div", { class: "grid2" },
        field("Posição x", numberInput(item.x, (v) => { edit.x = v; }, { step: "0.25" })),
        field("Posição y", numberInput(item.y, (v) => { edit.y = v; }, { step: "0.25" }))),
      item.kind !== "token" && h("div", { class: "grid2" },
        field("Rotação", select([[0, "0°"], [90, "90°"], [180, "180°"], [270, "270°"]], item.rotation, (v) => { edit.rotation = Number(v); })),
        field("Camada (z)", numberInput(item.z, (v) => { edit.z = v; }, { step: "1" }))),
      field("Cor (sem imagem)", h("input", { type: "color", value: item.color || "#7c5cff", onInput: (e) => { edit.color = e.target.value; } })),
      field("Imagem", imagePicker(store, item.asset_id, (id) => { edit.asset_id = id; }, { allowNone: item.kind !== "map_image" && item.kind !== "secret", secret: item.kind === "secret" })),
      item.kind === "secret" && h("button", { class: "btn btn-ghost btn-sm", type: "button", onClick: () => actions.openSecret(item.id) }, "Abrir segredo"),
      check("Travado (só o mestre move)", item.locked, (v) => { edit.locked = v; }),
      check("Visível para os jogadores", item.visible_to_players, (v) => { edit.visible_to_players = v; }),
      item.kind !== "map_image" && field("Quem controla", controllersBox(edit.controller_ids, (ids) => { edit.controller_ids = ids; })),
      h("div", { class: "row" },
        h("button", { class: "btn btn-sm", type: "button", onClick: () => actions.saveItem(item, edit) }, "Salvar"),
        item.kind !== "map_image" && h("button", { class: "btn btn-ghost btn-sm", type: "button", onClick: () => actions.duplicateItem(item.id) }, "Duplicar"),
        h("button", { class: "btn btn-danger btn-sm", type: "button", onClick: () => confirm(`Excluir “${item.name}”?`) && actions.deleteItem(item.id) }, "Excluir")),
      item.asset_id && item.kind !== "map_image" && h("button", { class: "btn btn-ghost btn-sm", type: "button", onClick: () => actions.convertToMap(item) }, "Usar como fundo do mapa"),
    );
  }

  function newItemForm() {
    const d = ui.draft;
    const sizeControl = d.kind === "token"
      ? field("Tamanho", select(TOKEN_SIZES, d.size, (v) => { d.size = Number(v); }))
      : h("div", { class: "grid2" }, field("Largura", numberInput(d.w, (v) => { d.w = v; }, { step: "0.25", min: "0.25" })), field("Altura", numberInput(d.h, (v) => { d.h = v; }, { step: "0.25", min: "0.25" })));
    return h("details", { class: "card-inner", open: !store.items.size },
      h("summary", {}, "Novo item"),
      field("Tipo", select([["token", "Token (personagem/monstro)"], ["object", "Objeto"], ["secret", "Segredo do mestre (imagem/documento)"]], d.kind, (v) => {
        d.kind = v;
        d.asset_id = null;
        d.w = d.h = 1;
        d.visible = v !== "secret"; // segredo começa escondido; o mestre revela quando quiser
        render();
      })),
      field("Nome", textInput(d.name, (v) => { d.name = v; }, { placeholder: "Ex.: Goblin 1" })),
      sizeControl,
      field("Cor (sem imagem)", h("input", { type: "color", value: d.color || "#7c5cff", onInput: (e) => { d.color = e.target.value; } })),
      d.kind === "token" && field("Imagem", imagePicker(store, d.asset_id, (id) => { d.asset_id = id; }, { allowNone: true })),
      d.kind === "secret" && secretPicker(d),
      d.kind === "secret" && h("p", { class: "muted small" }, "No mapa aparece um pergaminho; quem o vê toca nele para abrir a imagem."),
      check("Visível para os jogadores", d.visible, (v) => { d.visible = v; }),
      d.kind !== "map_image" && field("Quem controla", controllersBox(d.controllers, (ids) => { d.controllers = ids; })),
      h("button", { class: "btn btn-sm", type: "button", onClick: async () => {
        if (await actions.createItem(d)) { d.name = ""; render(); }
      } }, "Adicionar ao mapa"),
    );
  }

  /** Imagens secretas: não aparecem na biblioteca dos jogadores. */
  function secretPicker(d) {
    const input = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp,application/pdf", hidden: true, onChange: async (e) => {
      const file = e.target.files[0];
      e.target.value = "";
      const asset = file && await actions.uploadAsset(file, true);
      if (asset) { d.asset_id = asset.id; render(); }
    } });
    const hasSecrets = store.assets.some((a) => a.secret);
    return field("Imagem do segredo", h("div", {},
      hasSecrets ? imagePicker(store, d.asset_id, (id) => { d.asset_id = id; }, { allowNone: false, secret: true }) : h("p", { class: "muted small" }, "Nenhum arquivo secreto ainda."),
      input,
      h("button", { class: "btn btn-ghost btn-sm", type: "button", onClick: () => input.click() }, "Enviar imagem ou PDF secreto"),
      h("p", { class: "muted small" }, "PNG, JPEG, WebP ou PDF, até 10 MB.")));
  }

  function dmItemsTab() {
    const sel = store.selected();
    return h("div", {},
      check("Permitir mover imagens de fundo", store.editBackground, (v) => { store.editBackground = v; store.changed("view"); }),
      check("Ajuste fino ao redimensionar imagens de mapa (0,01)", store.freeMove, (v) => { store.freeMove = v; }),
      h("h3", {}, "Itens do mapa"), itemList(),
      sel && itemEditor(sel),
      newItemForm());
  }

  function dmImagesTab() {
    return h("div", {}, uploader(), store.assets.length ? library() : h("p", { class: "muted" }, "Nenhuma imagem enviada ainda."));
  }

  function dmMapsTab() {
    const draft = ui.mapDraft ||= { name: "", cols: 20, rows: 15 };
    return h("div", {},
      store.maps.map((m) => {
        const edit = { name: m.name, cols: m.cols, rows: m.rows };
        return h("div", { class: "card-inner" },
          h("strong", {}, m.name, m.is_active && " ✓ ativo"),
          field("Nome", textInput(m.name, (v) => { edit.name = v; })),
          h("div", { class: "grid2" }, field("Colunas", numberInput(m.cols, (v) => { edit.cols = v; }, { min: 1, max: 100 })), field("Linhas", numberInput(m.rows, (v) => { edit.rows = v; }, { min: 1, max: 100 }))),
          h("div", { class: "row" },
            h("button", { class: "btn btn-sm", type: "button", onClick: () => actions.updateMap(m.id, edit) }, "Salvar"),
            !m.is_active && h("button", { class: "btn btn-ghost btn-sm", type: "button", onClick: () => actions.activateMap(m.id) }, "Ativar"),
            !m.is_active && h("button", { class: "btn btn-danger btn-sm", type: "button", onClick: () => confirm(`Excluir o mapa “${m.name}” e seus itens?`) && actions.deleteMap(m.id) }, "Excluir")));
      }),
      h("details", { class: "card-inner" }, h("summary", {}, "Novo mapa"),
        field("Nome", textInput(draft.name, (v) => { draft.name = v; })),
        h("div", { class: "grid2" }, field("Colunas", numberInput(draft.cols, (v) => { draft.cols = v; }, { min: 1, max: 100 })), field("Linhas", numberInput(draft.rows, (v) => { draft.rows = v; }, { min: 1, max: 100 }))),
        h("p", { class: "muted small" }, "1 quadrado = 1,5 m."),
        h("button", { class: "btn btn-sm", type: "button", onClick: async () => { if (await actions.createMap(draft)) { draft.name = ""; } } }, "Criar mapa")));
  }

  // --- Áreas e atingidos (RF-065) ----------------------------------------------------------

  /** Atingidos; o mestre exclui/inclui à mão e o que foi ajustado aparece como "manual". */
  function affectedList(a, count) {
    const manual = a.manual || { add: [], remove: [] };
    const name = (id) => store.items.get(id)?.name;
    const canAdjust = store.isDm && a.status === "active";
    const chips = (a.affected_token_ids || []).filter(name).map((id) =>
      h("span", { class: `hit-chip${manual.add.includes(id) ? " is-manual" : ""}` },
        name(id),
        manual.add.includes(id) && h("small", {}, " manual"),
        canAdjust && h("button", { type: "button", "aria-label": `Tirar ${name(id)} dos atingidos`, title: "Tirar dos atingidos", onClick: () => actions.overrideArea(a.id, id, manual.add.includes(id) ? null : false) }, "✕")));
    const removed = manual.remove.filter(name).map((id) =>
      h("span", { class: "hit-chip is-removed" },
        h("s", {}, name(id)), h("small", {}, " manual"),
        canAdjust && h("button", { type: "button", "aria-label": `Devolver ${name(id)} à regra`, title: "Devolver à regra", onClick: () => actions.overrideArea(a.id, id, null) }, "↺")));
    const others = canAdjust
      ? store.sortedItems().filter((i) => i.kind === "token" && !a.affected_token_ids.includes(i.id) && !manual.remove.includes(i.id))
      : [];
    return h("div", { class: "hits" },
      h("strong", { class: "small" }, `Atingidos (${count})`),
      h("div", { class: "hit-chips" }, chips.length || removed.length ? [...chips, ...removed] : h("span", { class: "muted small" }, "nenhum")),
      others.length > 0 && h("select", {
        class: "hit-add",
        "aria-label": "Incluir token nos atingidos",
        onChange: (e) => e.target.value && actions.overrideArea(a.id, e.target.value, true),
      }, h("option", { value: "" }, "+ Incluir token…"), others.map((t) => h("option", { value: t.id }, t.name))));
  }

  function areasSection() {
    const list = [...store.areas.values()].filter((a) => remaining(a, store.clockOffset) !== 0);
    const tokenName = (id) => store.items.get(id)?.name;
    return h("div", {},
      h("button", { class: "btn btn-sm", type: "button", onClick: () => actions.openAreaTool() }, "◎ Nova área"),
      list.length === 0 && h("p", { class: "muted" }, "Nenhuma área no mapa. Use “◎ Área” para lançar uma."),
      list.map((a) => {
        const left = remaining(a, store.clockOffset);
        const names = (a.affected_token_ids || []).map(tokenName).filter(Boolean);
        const status = a.status === "preview" ? "posicionando" : left === null ? "até remover" : `expira em ${formatRemaining(left)}`;
        return h("div", { class: "card-inner area-card" },
          h("div", { class: "row" },
            h("span", { class: "swatch-dot", style: `background:${a.color}` }),
            h("strong", { class: "grow" }, a.label || SHAPE_LABEL[a.shape]),
            h("span", { class: "muted small" }, status)),
          h("p", { class: "muted small" }, `${SHAPE_LABEL[a.shape]} · ${describeSize(a)}${a.cover_mode === "any_part" ? " · qualquer parte" : ""} · por ${store.memberName(a.created_by)}`),
          affectedList(a, names.length),
          h("div", { class: "row" },
            h("button", { class: "btn btn-ghost btn-sm", type: "button", onClick: () => actions.centerArea(a) }, "Ver"),
            canEditArea(store, a) && a.status === "active" && h("button", { class: "btn btn-ghost btn-sm", type: "button", onClick: () => actions.recalcArea(a.id) }, "Recalcular"),
            canEditArea(store, a) && h("button", { class: "btn btn-danger btn-sm", type: "button", onClick: () => actions.removeArea(a.id) }, "Remover")));
      }));
  }

  // --- Jogador -----------------------------------------------------------------------------

  function playerView() {
    const mine = store.myTokens();
    const sel = store.selected();
    return h("div", {},
      h("h3", {}, "Meus tokens"),
      mine.length
        ? mine.map((i) => h("button", { class: "item-row", type: "button", "aria-current": String(i.id === store.selectedId), onClick: () => actions.select(i.id, true) }, boardIcon(KIND_ICON[i.kind]), h("span", { class: "grow" }, i.name)))
        : h("p", { class: "muted" }, "O mestre ainda não liberou nenhum token para você."),
      sel && h("div", { class: "card-inner" },
        h("strong", {}, sel.name),
        h("p", { class: "muted small" }, `${sel.w}×${sel.h} quadrados · ${sel.can_move ? "você pode mover" : "somente o mestre move"}`),
        sel.can_set_image && h("div", {}, h("label", {}, "Imagem do token"), imagePicker(store, sel.asset_id, (id) => id && actions.setImage(sel, id), { allowNone: false })),
        conditionsBlock(sel)),
      h("h3", {}, "Áreas e atingidos"), areasSection(),
      h("h3", {}, "Minhas imagens"), uploader(), library(),
      h("h3", {}, "Participantes"),
      h("ul", { class: "list" }, store.members.map((m) => h("li", {}, h("span", { class: "online-dot", "data-on": String(store.online.has(m.id)), title: store.online.has(m.id) ? "Online" : "Offline" }), m.display_name, h("span", { class: "badge" }, m.role === "dm" ? "Mestre" : "Jogador")))));
  }

  function render() {
    root.replaceChildren();
    if (store.isDm) {
      root.append(
        tabs([["items", "Itens"], ["areas", "Áreas"], ["images", "Imagens"], ["maps", "Mapas"]]),
        ui.tab === "images" ? dmImagesTab() : ui.tab === "maps" ? dmMapsTab() : ui.tab === "areas" ? areasSection() : dmItemsTab(),
      );
    } else {
      root.append(playerView());
    }
  }

  store.subscribe((kind) => kind === "data" && render());
  render();
  return { render };
}
