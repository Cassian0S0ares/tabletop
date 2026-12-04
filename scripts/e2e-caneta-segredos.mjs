// Teste ponta a ponta da caneta e dos segredos do mestre: Chrome headless, mestre e jogador.
//
//   1. caneta: o jogador vê o traço do mestre crescer enquanto ele desenha e o traço final;
//   2. segredo (imagem): escondido o jogador não recebe nem o item nem o arquivo; revelado,
//      tocar no pergaminho abre a imagem;
//   3. segredo (PDF): tocar abre o PDF no visualizador.
//
// Uso (servidor rodando em modo de desenvolvimento):
//   python manage.py preparar_carga --mesas 1 --jogadores 1 --base http://127.0.0.1:8000 > e2e.json
//   node scripts/e2e-caneta-segredos.mjs e2e.json

import { readFileSync } from "node:fs";

import { launch, runner, SCREEN_OF, sleep } from "./lib/cdp.mjs";

const plan = JSON.parse(readFileSync(process.argv[2] || "e2e.json", "utf8"));
const table = plan.tables[0];
const [dmInfo, playerInfo] = table.clients;
const url = `${plan.base}/mesas/${table.id}/mapa/`;
const online = "!!window.__tabletop && !window.__tabletop.store.readOnly";

const mouse = (page, type, [x, y], buttons) =>
  page.send("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons, clickCount: 1 });
const screenOf = (page, wx, wy) => page.eval(`(${SCREEN_OF})(${wx}, ${wy})`);

/** Chamada à API do tabuleiro de dentro da página (mesma sessão e CSRF). */
const api = (page, method, path, body) =>
  page.eval(`(async () => {
    const b = document.body;
    const base = b.dataset.api.replace(/estado\\/$/, "");
    const body = ${JSON.stringify(body ?? null)};
    const r = await fetch(base + ${JSON.stringify(path)}, {
      method: ${JSON.stringify(method)},
      headers: { "X-CSRFToken": b.dataset.csrf, "Content-Type": "application/json" },
      body: body && JSON.stringify(body),
    });
    return { status: r.status, data: await r.json().catch(() => null) };
  })()`);

/** Envia um arquivo secreto (PNG desenhado num canvas, ou um PDF mínimo). */
const uploadSecret = (page, kind) =>
  page.eval(`(async () => {
    let blob, name;
    if (${JSON.stringify(kind)} === "pdf") {
      blob = new Blob(["%PDF-1.4\\n1 0 obj\\n<< /Type /Catalog >>\\nendobj\\ntrailer\\n<< /Root 1 0 R >>\\n%%EOF\\n"], { type: "application/pdf" });
      name = "carta.pdf";
    } else {
      const c = document.createElement("canvas");
      c.width = 120; c.height = 80;
      const g = c.getContext("2d");
      g.fillStyle = "#b3261e"; g.fillRect(0, 0, 120, 80);
      blob = await new Promise((r) => c.toBlob(r, "image/png"));
      name = "mapa-do-tesouro.png";
    }
    const form = new FormData();
    form.append("file", blob, name);
    form.append("secret", "1");
    const b = document.body;
    const r = await fetch(b.dataset.api.replace(/estado\\/$/, "") + "imagens/", {
      method: "POST", headers: { "X-CSRFToken": b.dataset.csrf }, body: form,
    });
    return { status: r.status, data: await r.json() };
  })()`);

const mediaStatus = (page, path) =>
  page.eval(`fetch(${JSON.stringify(path)}).then((r) => [r.status, r.headers.get("content-type")])`);

async function tap(page, item) {
  const at = await screenOf(page, item.x + item.w / 2, item.y + item.h / 2);
  await mouse(page, "mouseMoved", at, 0);
  await mouse(page, "mousePressed", at, 1);
  await mouse(page, "mouseReleased", at, 0);
}

const browser = await launch();
const run = runner();
const { step } = run;
try {
  const dm = await browser.openPage({ base: plan.base, session: dmInfo.session, url });
  const player = await browser.openPage({ base: plan.base, session: playerInfo.session, url });
  const dmId = await dm.eval("window.__tabletop.store.me.member_id");

  await step("mestre e jogador conectados", async () => {
    await dm.waitFor(online, 10000, "mestre online");
    await player.waitFor(online, 10000, "jogador online");
  });

  // --- Caneta ---------------------------------------------------------------------------------
  await step("caneta: jogador vê o traço enquanto o mestre desenha", async () => {
    await dm.eval(`document.getElementById("btn-pen").click()`);
    await dm.waitFor(`window.__tabletop.store.tool === "pen"`, 2000, "caneta aberta");
    const from = await screenOf(dm, 3, 3);
    await mouse(dm, "mouseMoved", from, 0);
    await mouse(dm, "mousePressed", from, 1);
    for (let i = 1; i <= 12; i++) {
      await mouse(dm, "mouseMoved", [from[0] + i * 12, from[1] + i * 6], 1);
      await sleep(30);
    }
    await player.waitFor(
      `(window.__tabletop.store.liveStrokes.get(${JSON.stringify(dmId)})?.points.length || 0) > 3`,
      3000, "prévia do traço no jogador");
    if (await player.eval("window.__tabletop.store.strokes.length") !== 0) {
      throw new Error("o traço não deveria estar gravado antes de soltar");
    }
    await mouse(dm, "mouseReleased", [from[0] + 144, from[1] + 72], 0);
  });

  await step("caneta: ao soltar, todos têm o traço final e a prévia some", async () => {
    await dm.waitFor("window.__tabletop.store.strokes.length === 1 && !window.__tabletop.store.strokes[0].pending", 3000, "traço confirmado no mestre");
    await player.waitFor("window.__tabletop.store.strokes.length === 1", 3000, "traço no jogador");
    await player.waitFor("window.__tabletop.store.liveStrokes.size === 0", 3000, "prévia removida");
  });

  await step("caneta: traço continua depois de recarregar a página", async () => {
    await player.goto(url);
    await player.waitFor(online, 10000, "jogador online de novo");
    await player.waitFor("window.__tabletop.store.strokes.length === 1", 3000, "traço no snapshot");
  });

  await step("caneta: mestre apaga tudo", async () => {
    await dm.eval(`[...document.querySelectorAll(".pen-tool button")].find((b) => b.textContent === "Apagar tudo").click()`);
    await player.waitFor("window.__tabletop.store.strokes.length === 0", 3000, "traços apagados no jogador");
    await dm.eval(`document.getElementById("btn-pen").click()`);
  });

  // --- Segredos ---------------------------------------------------------------------------------
  let image;
  let secret;
  await step("segredo escondido: jogador não recebe item nem arquivo", async () => {
    const up = await uploadSecret(dm, "png");
    if (up.status !== 200 || !up.data.asset.secret) throw new Error(`upload: ${JSON.stringify(up)}`);
    image = up.data.asset;
    const created = await api(dm, "POST", "itens/", {
      kind: "secret", name: "Mapa do tesouro", x: 6, y: 5, w: 1, h: 1,
      asset_id: image.id, visible_to_players: false, controller_ids: [],
    });
    if (created.status !== 200) throw new Error(`criar: ${JSON.stringify(created)}`);
    secret = created.data.item;
    await dm.waitFor(`window.__tabletop.store.items.has(${JSON.stringify(secret.id)})`, 3000, "item no mestre");
    await sleep(500);
    if (await player.eval(`window.__tabletop.store.items.has(${JSON.stringify(secret.id)})`)) {
      throw new Error("jogador recebeu o segredo escondido");
    }
    const [status] = await mediaStatus(player, image.url);
    if (status !== 404) throw new Error(`arquivo secreto entregue ao jogador (HTTP ${status})`);
    if (await player.eval(`window.__tabletop.store.assets.some((a) => a.id === ${JSON.stringify(image.id)})`)) {
      throw new Error("imagem secreta na biblioteca do jogador");
    }
  });

  await step("segredo revelado: jogador toca no pergaminho e vê a imagem", async () => {
    const r = await api(dm, "PATCH", `itens/${secret.id}/`, { base_version: secret.version, changes: { visible_to_players: true } });
    if (r.status !== 200) throw new Error(`revelar: ${JSON.stringify(r)}`);
    await player.waitFor(`window.__tabletop.store.items.has(${JSON.stringify(secret.id)})`, 3000, "segredo chegar ao jogador");
    const item = await player.eval(`window.__tabletop.store.items.get(${JSON.stringify(secret.id)})`);
    await tap(player, item);
    await player.waitFor(`(() => { const i = document.querySelector(".secret-viewer img"); return i && i.complete && i.naturalWidth === 120; })()`,
      3000, "imagem aberta no visualizador");
    await player.eval(`document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }))`);
    await player.waitFor(`!document.querySelector(".secret-viewer")`, 2000, "visualizador fechado com Esc");
  });

  await step("segredo escondido de novo: some do jogador", async () => {
    const cur = await dm.eval(`window.__tabletop.store.items.get(${JSON.stringify(secret.id)})`);
    const r = await api(dm, "PATCH", `itens/${secret.id}/`, { base_version: cur.version, changes: { visible_to_players: false } });
    if (r.status !== 200) throw new Error(`esconder: ${JSON.stringify(r)}`);
    await player.waitFor(`!window.__tabletop.store.items.has(${JSON.stringify(secret.id)})`, 3000, "segredo sumir");
  });

  await step("segredo em PDF: jogador toca e o PDF abre no visualizador", async () => {
    const up = await uploadSecret(dm, "pdf");
    if (up.status !== 200) throw new Error(`upload: ${JSON.stringify(up)}`);
    const created = await api(dm, "POST", "itens/", {
      kind: "secret", name: "Carta lacrada", x: 9, y: 5, w: 1, h: 1,
      asset_id: up.data.asset.id, visible_to_players: true, controller_ids: [],
    });
    if (created.status !== 200) throw new Error(`criar: ${JSON.stringify(created)}`);
    const id = JSON.stringify(created.data.item.id);
    await player.waitFor(`window.__tabletop.store.items.has(${id})`, 3000, "PDF chegar ao jogador");
    await tap(player, await player.eval(`window.__tabletop.store.items.get(${id})`));
    await player.waitFor(`!!document.querySelector(".secret-viewer iframe.secret-pdf")`, 3000, "visualizador de PDF");
    const [status, type] = await mediaStatus(player, up.data.asset.url);
    if (status !== 200 || type !== "application/pdf") throw new Error(`PDF: HTTP ${status} ${type}`);
    // Iframe bloqueado (X-Frame-Options/CSP) vira página de erro do Chrome
    const pdfUrl = new URL(up.data.asset.url, plan.base).href;
    const loaded = async () => {
      const { frameTree } = await player.send("Page.getFrameTree");
      return (frameTree.childFrames || []).some((f) => f.frame.url === pdfUrl);
    };
    const end = Date.now() + 3000;
    while (!(await loaded())) {
      if (Date.now() > end) throw new Error("o navegador bloqueou o PDF dentro do visualizador");
      await sleep(100);
    }
  });
} finally {
  await browser.close();
}

console.log(run.ok ? "OK: caneta e segredos passaram" : "FALHOU");
process.exit(run.ok ? 0 : 1);
