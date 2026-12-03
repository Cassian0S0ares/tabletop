// Roteiro de aceite móvel (§9.4), emulado: tela de celular (390×844) com toque, no Chrome headless.
// Não substitui o teste em Android e iPhone de verdade (ver o checklist no README), mas pega
// regressões nos mesmos 6 passos:
//
//   1. entrar por link de convite;            4. pinça para ampliar e deslocar;
//   2. arrastar o próprio token 5 quadrados;  5. criar um cone de 3 quadrados e confirmar;
//   3. tentar arrastar token travado (não     6. modo avião por 15 s e reconectar.
//      move, aviso aparece);
// Todos sem recarregar a página.
//
// Uso (servidor em modo de desenvolvimento):
//   python manage.py preparar_carga --mesas 1 --jogadores 1 --base http://127.0.0.1:8000 > e2e.json
//   node scripts/aceite-movel.mjs e2e.json

import { readFileSync } from "node:fs";

import { launch, runner, SCREEN_OF, sleep } from "./lib/cdp.mjs";

const plan = JSON.parse(readFileSync(process.argv[2] || "e2e.json", "utf8"));
const table = plan.tables[0];
const player = table.clients[1];
const boardUrl = `${plan.base}/mesas/${table.id}/mapa/`;
const OFFLINE = { offline: true, latency: 0, downloadThroughput: -1, uploadThroughput: -1 };
const ONLINE = { ...OFFLINE, offline: false };
const online = "!!window.__tabletop && !window.__tabletop.store.readOnly";
const itemOf = (id) => `window.__tabletop.store.items.get(${JSON.stringify(id)})`;

/** Gesto de toque: `tracks` = um caminho [[x, y], ...] por dedo, todos com o mesmo número de pontos. */
async function touch(page, tracks) {
  const points = (i) => tracks.map((t, id) => ({ x: t[i][0], y: t[i][1], id }));
  await page.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: points(0) });
  for (let i = 1; i < tracks[0].length; i++) {
    await page.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: points(i) });
    await sleep(16);
  }
  await page.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
}
const line = ([x0, y0], [x1, y1], n = 12) =>
  Array.from({ length: n + 1 }, (_, i) => [x0 + ((x1 - x0) * i) / n, y0 + ((y1 - y0) * i) / n]);
// Toque curto. A pausa antes imita uma pessoa: um toque logo após um gesto de dois dedos só
// "segura" o embalo do gesto e o navegador não gera clique.
const tap = async (page, at) => {
  await sleep(400);
  await touch(page, [[at, at]]);
};
const screen = (page, wx, wy) => page.eval(`(${SCREEN_OF})(${wx}, ${wy})`);
const centerOf = (page, selector) =>
  page.eval(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);

/** Arrasta um token com o dedo, do centro dele até `dx, dy` quadrados adiante. */
async function dragBy(page, id, dx, dy) {
  const item = await page.eval(itemOf(id));
  const from = await screen(page, item.x + item.w / 2, item.y + item.h / 2);
  const to = await screen(page, item.x + item.w / 2 + dx, item.y + item.h / 2 + dy);
  await touch(page, [line(from, to)]);
}

const browser = await launch();
const run = runner();
const { step } = run;
try {
  // 1 --------------------------------------------------------------------------------------------
  await step("1. entrar por link de convite", async () => {
    const guest = await browser.openPage({
      base: plan.base, session: table.guest, url: plan.base + table.join_path, mobile: true,
    });
    const button = 'form.card button[type="submit"]'; // não o "Sair" do cabeçalho
    await guest.waitFor(`!!document.querySelector('${button}')`, 5000, "botão de entrar na mesa");
    await tap(guest, await centerOf(guest, button));
    await guest.waitFor(`location.pathname === "/mesas/${table.id}/"`, 5000, "página da mesa");
    await guest.goto(boardUrl);
    await guest.waitFor(online, 10000, "tabuleiro conectado");
  });

  const page = await browser.openPage({ base: plan.base, session: player.session, url: boardUrl, mobile: true });
  await page.waitFor(online, 10000, "jogador conectado");
  await page.eval("window.__semRecarregar = true");

  await step("girar a tela preserva o centro e o zoom relativo do mapa", async () => {
    const camera = `(() => {
      const { renderer, canvas, store } = window.__tabletop;
      const x = canvas.clientWidth / 2, y = canvas.clientHeight / 2;
      const fit = Math.min(x * 2 / store.map.cols, y * 2 / store.map.rows) * .95;
      return [...renderer.toWorld(x, y), store.view.scale / fit];
    })()`;
    await page.eval("window.__tabletop.renderer.zoomAt(1.5, 80, 100)");
    const expected = await page.eval(camera);
    for (const [width, height] of [[844, 390], [390, 844]]) {
      await page.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 3, mobile: true });
      await page.waitFor(`innerWidth === ${width} && ${camera}.every((n, i) => Math.abs(n - ${JSON.stringify(expected)}[i]) < .02)`,
        3000, "câmera após girar a tela");
    }
    await page.eval("window.__tabletop.renderer.fit()");
  });

  // 2 --------------------------------------------------------------------------------------------
  await step("2. arrastar o próprio token 5 quadrados", async () => {
    const before = await page.eval(itemOf(player.token));
    await dragBy(page, player.token, 5, 0);
    const want = `(() => { const i = ${itemOf(player.token)}; return i.x === ${before.x + 5} && !window.__tabletop.store.pending.size; })()`;
    await page.waitFor(want, 4000, `token em x=${before.x + 5}`);
  });

  // 3 --------------------------------------------------------------------------------------------
  await step("3. token travado não move e mostra aviso", async () => {
    const before = await page.eval(itemOf(table.locked_token));
    await dragBy(page, table.locked_token, 3, 0);
    await page.waitFor("document.getElementById('toast').classList.contains('show')", 2000, "aviso");
    const text = await page.eval("document.getElementById('toast').textContent");
    if (!text.includes("travado")) throw new Error(`aviso inesperado: ${text}`);
    const after = await page.eval(itemOf(table.locked_token));
    if (after.x !== before.x || after.y !== before.y) throw new Error("o token travado se moveu");
  });

  // 4 --------------------------------------------------------------------------------------------
  await step("4. pinça para ampliar e deslocar", async () => {
    const scale = `(() => { const s = (${SCREEN_OF}); return s(1, 0)[0] - s(0, 0)[0]; })()`;
    const s0 = await page.eval(scale);
    const [cx, cy] = await page.eval("(() => { const r = window.__tabletop.canvas.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 3]; })()");
    await touch(page, [line([cx - 20, cy], [cx - 90, cy]), line([cx + 20, cy], [cx + 90, cy])]);
    const s1 = await page.eval(scale);
    if (!(s1 > s0 * 1.5)) throw new Error(`zoom não aumentou o bastante (${s0.toFixed(1)} → ${s1.toFixed(1)} px/quadrado)`);
    const o0 = await screen(page, 0, 0);
    await touch(page, [line([cx - 40, cy], [cx - 40, cy + 120]), line([cx + 40, cy], [cx + 40, cy + 120])]);
    const o1 = await screen(page, 0, 0);
    if (!(o1[1] - o0[1] > 60)) throw new Error("dois dedos não deslocaram o mapa");
  });

  // 5 --------------------------------------------------------------------------------------------
  await step("5. criar um cone de 3 quadrados e confirmar", async () => {
    await page.eval("window.__tabletop.renderer.fit()"); // como o botão "ajustar à tela"
    await tap(page, await centerOf(page, "#btn-area"));
    await page.waitFor("!document.querySelector('.area-tool').hidden", 2000, "ferramenta aberta");
    const cone = await page.eval(`(() => { const b = [...document.querySelectorAll('.shape-grid button')].find((x) => x.textContent.includes('Cone')); const r = b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
    await tap(page, cone);
    await page.eval(`(() => { const i = document.querySelector('.area-tool input[aria-label="Comprimento"]'); i.value = "3"; i.dispatchEvent(new Event("change")); })()`);
    // Origem num ponto do mapa acima da gaveta da ferramenta; arrasta para a direita para apontar
    const sheetTop = await page.eval("document.querySelector('.area-tool').getBoundingClientRect().top");
    const origin = await screen(page, 10, 2);
    if (origin[1] >= sheetTop) throw new Error("o mapa ficou escondido atrás da ferramenta");
    const aim = await screen(page, 13, 2);
    await touch(page, [line(origin, aim)]);
    await page.waitFor("[...window.__tabletop.store.areas.values()].some((a) => a.shape === 'cone')", 3000, "preview do cone");
    await page.waitFor("!document.querySelector('.area-tool-actions .btn:not(.btn-ghost)').disabled", 2000, "Confirmar habilitado");
    await tap(page, await centerOf(page, ".area-tool-actions .btn:not(.btn-ghost)"));
    await page.waitFor(
      "[...window.__tabletop.store.areas.values()].some((a) => a.shape === 'cone' && a.size === 3 && a.status === 'active')",
      3000,
      "cone confirmado",
    );
  });

  // 6 --------------------------------------------------------------------------------------------
  await step("6. modo avião por 15 s e reconectar", async () => {
    await page.send("Network.emulateNetworkConditions", OFFLINE);
    await page.waitFor("window.__tabletop.store.readOnly", 40000, "somente leitura");
    await sleep(15000);
    await page.send("Network.emulateNetworkConditions", ONLINE);
    await page.waitFor(online, 25000, "reconectar sozinho");
  });

  await step("nenhum passo recarregou a página", async () => {
    if (!(await page.eval("window.__semRecarregar === true"))) throw new Error("a página recarregou");
  });
} finally {
  await browser.close();
}

console.log(run.ok ? "OK: roteiro móvel (emulado) passou" : "FALHOU");
process.exit(run.ok ? 0 : 1);
