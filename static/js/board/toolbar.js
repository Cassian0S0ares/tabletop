// Barra de ações que flutua sobre o item selecionado: travar, camadas, girar (0-359°) e fundo.

import { boardIcon, h } from "./dom.js";
import { visualRect } from "./state.js";

export function createToolbar(host, canvas, store, actions) {
  const bar = h("div", { class: "item-bar", role: "toolbar", "aria-label": "Ações do item", hidden: true });
  host.append(bar);
  let showRotation = false;
  let lastId = null;

  const button = (icon, title, onclick, { disabled = false, pressed = false } = {}) =>
    h("button", { class: "item-bar-btn", type: "button", title, "aria-label": title, disabled, "aria-pressed": pressed ? "true" : null, onclick }, icon);

  function rotationPanel(item) {
    const normalize = (v) => ((Math.round(Number(v) || 0) % 360) + 360) % 360;
    const number = h("input", { type: "number", min: 0, max: 359, step: 1, value: item.rotation, "aria-label": "Graus" });
    const slider = h("input", { type: "range", min: 0, max: 359, step: 1, value: item.rotation, "aria-label": "Rotação em graus" });
    const preview = (v) => {
      number.value = v;
      slider.value = v;
      store.resize = { id: item.id, rect: { rotation: normalize(v) } };
      store.changed("view");
    };
    const commit = (v) => {
      store.resize = null;
      actions.commitRotate(item, normalize(v));
    };
    slider.addEventListener("input", () => preview(slider.value));
    slider.addEventListener("change", () => commit(slider.value));
    number.addEventListener("change", () => commit(number.value));
    const quick = [0, 90, 180, 270].map((deg) =>
      h("button", { class: "item-bar-chip", type: "button", onclick: () => commit(deg) }, `${deg}°`),
    );
    return h("div", { class: "item-bar-pop" }, h("div", { class: "item-bar-row" }, slider, number, "°"), h("div", { class: "item-bar-row" }, quick));
  }

  function build(item) {
    const blocked = item.locked && !store.isDm; // travado: só dá para destravar
    const { index, last } = actions.layerInfo(item);
    bar.replaceChildren(
      h(
        "div",
        { class: "item-bar-row" },
        button(boardIcon(item.locked ? "unlock" : "lock"), item.locked ? "Destravar" : "Travar", () => actions.toggleLock(item), { pressed: item.locked }),
        button("⬆", "Subir camada", () => actions.moveLayer(item, 1), { disabled: blocked || index >= last }),
        button("⬇", "Descer camada", () => actions.moveLayer(item, -1), { disabled: blocked || index <= 0 }),
        store.isDm && item.kind !== "map_image" && button("⧉", "Duplicar", () => actions.duplicateItem(item.id)),
        button("↻", "Girar", () => { showRotation = !showRotation; build(item); place(item); }, { disabled: blocked, pressed: showRotation }),
        item.kind === "map_image" &&
          button(boardIcon("move"), store.editBackground ? "Parar de editar o fundo" : "Editar o fundo (mover e redimensionar)", () => {
            store.editBackground = !store.editBackground;
            store.changed("data");
          }, { pressed: store.editBackground }),
      ),
      // replaceChildren escreveria "false" como texto: usa string vazia quando não há painel
      (showRotation && !blocked && rotationPanel(item)) || "",
      ...(store.isDm && item.asset_id && item.kind !== "map_image" && item.kind !== "secret" ? [
        h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => actions.convertToMap(item) }, "Usar como fundo do mapa"),
      ] : []),
    );
  }

  function place(item) {
    const preview = store.resize?.id === item.id ? store.resize.rect : {};
    const box = visualRect({ ...item, ...preview });
    const v = store.view;
    bar.hidden = false;
    const width = bar.offsetWidth;
    const height = bar.offsetHeight;
    let x = box.x * v.scale + v.ox + (box.w * v.scale) / 2 - width / 2;
    let y = box.y * v.scale + v.oy - height - 12;
    if (y < 4) y = (box.y + box.h) * v.scale + v.oy + 12; // sem espaço em cima: vai para baixo
    x = Math.min(Math.max(x, 4), Math.max(4, canvas.clientWidth - width - 4));
    y = Math.min(Math.max(y, 4), Math.max(4, canvas.clientHeight - height - 4));
    bar.style.left = `${canvas.offsetLeft + x}px`;
    bar.style.top = `${canvas.offsetTop + y}px`;
  }

  store.subscribe((kind) => {
    const item = store.selected();
    if (!item || !item.can_adjust || !store.map || store.drag) {
      bar.hidden = true;
      return;
    }
    if (item.id !== lastId) {
      lastId = item.id;
      showRotation = false;
      build(item);
    } else if (kind === "data") {
      build(item);
    }
    place(item);
  });
}
