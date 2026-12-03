// Teste ponta a ponta (RNF-Q07): Chrome headless, mestre e jogador em perfis isolados.
//
//   1. mestre arrasta um token → o jogador vê a nova posição;
//   2. reconexão: o jogador fica sem rede (somente leitura), o mestre move de novo, a rede volta
//      → o jogador se reconecta sozinho e vê a posição atual.
//
// Uso (servidor rodando em modo de desenvolvimento):
//   python manage.py preparar_carga --mesas 1 --jogadores 1 --base http://127.0.0.1:8000 > e2e.json
//   node scripts/e2e.mjs e2e.json

import { readFileSync } from "node:fs";

import { launch, runner, SCREEN_OF, sleep } from "./lib/cdp.mjs";

const plan = JSON.parse(readFileSync(process.argv[2] || "e2e.json", "utf8"));
const table = plan.tables[0];
const [dmInfo, playerInfo] = table.clients;
const tokenId = playerInfo.token;
const url = `${plan.base}/mesas/${table.id}/mapa/`;

const tokenAt = (x, y) =>
  `(() => { const i = window.__tabletop?.store.items.get(${JSON.stringify(tokenId)}); return !!i && i.x === ${x} && i.y === ${y}; })()`;
const online = "!!window.__tabletop && !window.__tabletop.store.readOnly";
const OFFLINE = { offline: true, latency: 0, downloadThroughput: -1, uploadThroughput: -1 };
const ONLINE = { ...OFFLINE, offline: false };

/** Arrasta o token (mouse) do centro atual até o centro do quadrado (x, y). */
async function dragToken(page, x, y) {
  const [from, to] = await page.eval(`(() => {
    const at = ${SCREEN_OF};
    const item = window.__tabletop.store.items.get(${JSON.stringify(tokenId)});
    return [at(item.x + item.w / 2, item.y + item.h / 2), at(${x} + 0.5, ${y} + 0.5)];
  })()`);
  const mouse = (type, [mx, my], buttons) =>
    page.send("Input.dispatchMouseEvent", { type, x: mx, y: my, button: "left", buttons, clickCount: 1 });
  await mouse("mouseMoved", from, 0);
  await mouse("mousePressed", from, 1);
  for (let i = 1; i <= 10; i++) {
    await mouse("mouseMoved", [from[0] + ((to[0] - from[0]) * i) / 10, from[1] + ((to[1] - from[1]) * i) / 10], 1);
    await sleep(20);
  }
  await mouse("mouseReleased", to, 0);
}

const browser = await launch();
const run = runner();
const { step } = run;
try {
  const dm = await browser.openPage({ base: plan.base, session: dmInfo.session, url });
  const player = await browser.openPage({ base: plan.base, session: playerInfo.session, url });

  await step("mestre e jogador conectados", async () => {
    await dm.waitFor(online, 10000, "mestre online");
    await player.waitFor(online, 10000, "jogador online");
  });

  await step("mestre move → jogador vê", async () => {
    await dragToken(dm, 5, 4);
    await dm.waitFor(tokenAt(5, 4), 3000, "movimento confirmado no mestre");
    await player.waitFor(tokenAt(5, 4), 3000, "jogador ver a nova posição");
  });

  await step("reconexão: jogador sem rede fica somente leitura", async () => {
    await player.send("Network.emulateNetworkConditions", OFFLINE);
    // A queda é percebida pelo próprio WebSocket ou pelo ping sem resposta (até ~35 s)
    await player.waitFor("window.__tabletop.store.readOnly", 40000, "modo somente leitura");
  });

  await step("reconexão: mestre move enquanto o jogador está fora", async () => {
    await dragToken(dm, 8, 6);
    await dm.waitFor(tokenAt(8, 6), 3000, "movimento confirmado no mestre");
    await sleep(500);
    if (!(await player.eval(tokenAt(5, 4)))) {
      throw new Error("o jogador sem rede não deveria ter recebido o movimento");
    }
  });

  await step("reconexão: rede volta e o jogador vê a posição atual", async () => {
    await player.send("Network.emulateNetworkConditions", ONLINE);
    await player.waitFor(online, 25000, "reconectar sozinho");
    await player.waitFor(tokenAt(8, 6), 5000, "posição atual após reconectar");
  });
} finally {
  await browser.close();
}

console.log(run.ok ? "OK: ponta a ponta passou" : "FALHOU");
process.exit(run.ok ? 0 : 1);
