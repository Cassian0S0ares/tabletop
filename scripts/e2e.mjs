// Teste ponta a ponta (RNF-Q07), sem dependências: Chrome headless controlado pelo DevTools
// Protocol. Mestre e jogador ficam em perfis isolados do mesmo navegador.
//
//   1. mestre arrasta um token → o jogador vê a nova posição;
//   2. reconexão: o jogador fica sem rede (somente leitura), o mestre move de novo, a rede volta
//      → o jogador se reconecta sozinho e vê a posição atual.
//
// Uso (servidor rodando em modo de desenvolvimento):
//   python manage.py preparar_carga --mesas 1 --jogadores 1 --base http://127.0.0.1:8000 > e2e.json
//   node scripts/e2e.mjs e2e.json
// Chrome: caminho em CHROME, ou o padrão do sistema. Requer Node 22+.

import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const plan = JSON.parse(readFileSync(process.argv[2] || "e2e.json", "utf8"));
const table = plan.tables[0];
const [dmInfo, playerInfo] = table.clients;
const tokenId = playerInfo.token;
const boardUrl = `${plan.base}/mesas/${table.id}/mapa/`;

const CHROME =
  process.env.CHROME ||
  [
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ].find(existsSync);
if (!CHROME) throw new Error("Chrome não encontrado: defina a variável CHROME.");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const port = 9300 + Math.floor(Math.random() * 500);
const profile = mkdtempSync(join(tmpdir(), "e2e-"));
const chrome = spawn(CHROME, [
  "--headless=new",
  `--remote-debugging-port=${port}`,
  `--user-data-dir=${profile}`,
  "--window-size=1280,800",
  "about:blank",
]);

/** Conexão CDP mínima: send(method, params, sessionId) e espera de eventos. */
async function cdp() {
  let info;
  for (let i = 0; i < 50 && !info; i++) {
    await sleep(200);
    try {
      info = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
    } catch {}
  }
  const ws = new WebSocket(info.webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r));
  let n = 0;
  const waiting = new Map();
  ws.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.id && waiting.has(m.id)) {
      const { resolve, reject } = waiting.get(m.id);
      waiting.delete(m.id);
      m.error ? reject(new Error(`${m.error.message}`)) : resolve(m.result);
    }
    if (m.method === "Runtime.exceptionThrown") {
      console.log("  [erro na página]", m.params.exceptionDetails.exception?.description);
    }
  });
  const send = (method, params = {}, sessionId) =>
    new Promise((resolve, reject) => {
      const id = ++n;
      waiting.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params, ...(sessionId && { sessionId }) }));
    });
  return { send, close: () => ws.close() };
}

const { send, close } = await cdp();

/** Página num perfil isolado (cookies próprios), já logada com a sessão dada. */
async function openPage(session) {
  const { browserContextId } = await send("Target.createBrowserContext");
  const { targetId } = await send("Target.createTarget", { url: "about:blank", browserContextId });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const page = {
    send: (method, params) => send(method, params, sessionId),
    async eval(expression) {
      const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId);
      if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description);
      return r.result.value;
    },
  };
  await page.send("Runtime.enable");
  await page.send("Network.enable");
  await page.send("Network.setCookie", { name: "sessionid", value: session, url: plan.base });
  await page.send("Page.navigate", { url: boardUrl });
  return page;
}

async function waitFor(page, expression, timeoutMs, what) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      if (await page.eval(expression)) return;
    } catch {}
    await sleep(100);
  }
  throw new Error(`tempo esgotado esperando: ${what}`);
}

const tokenAt = (x, y) =>
  `(() => { const i = window.__tabletop?.store.items.get(${JSON.stringify(tokenId)}); return i && i.x === ${x} && i.y === ${y}; })()`;
const online = "window.__tabletop && !window.__tabletop.store.readOnly";

/** Arrasta o token no canvas do mestre, do centro atual até o centro do quadrado (x, y). */
async function dragToken(page, x, y) {
  const [from, to] = await page.eval(`(() => {
    const { store, renderer, canvas } = window.__tabletop;
    const item = store.items.get(${JSON.stringify(tokenId)});
    const r = canvas.getBoundingClientRect();
    const at = (wx, wy) => { const [sx, sy] = renderer.toScreen(wx, wy); return [r.left + sx, r.top + sy]; };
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

let failed = false;
async function step(name, fn) {
  const t0 = performance.now();
  try {
    await fn();
    console.log(`✔ ${name} (${Math.round(performance.now() - t0)} ms)`);
  } catch (error) {
    failed = true;
    console.log(`✘ ${name}: ${error.message}`);
  }
}

try {
  const dm = await openPage(dmInfo.session);
  const player = await openPage(playerInfo.session);

  await step("mestre e jogador conectados", async () => {
    await waitFor(dm, online, 10000, "mestre online");
    await waitFor(player, online, 10000, "jogador online");
  });

  await step("mestre move → jogador vê", async () => {
    await dragToken(dm, 5, 4);
    await waitFor(dm, tokenAt(5, 4), 3000, "movimento confirmado no mestre");
    await waitFor(player, tokenAt(5, 4), 3000, "jogador ver a nova posição");
  });

  await step("reconexão: jogador sem rede fica somente leitura", async () => {
    await player.send("Network.emulateNetworkConditions", {
      offline: true, latency: 0, downloadThroughput: -1, uploadThroughput: -1,
    });
    // A queda é percebida pelo próprio WebSocket ou pelo ping sem resposta (até ~35 s)
    await waitFor(player, "window.__tabletop.store.readOnly", 40000, "modo somente leitura");
  });

  await step("reconexão: mestre move enquanto o jogador está fora", async () => {
    await dragToken(dm, 8, 6);
    await waitFor(dm, tokenAt(8, 6), 3000, "movimento confirmado no mestre");
    await sleep(500);
    if (!(await player.eval(tokenAt(5, 4)))) throw new Error("o jogador sem rede não deveria ter recebido o movimento");
  });

  await step("reconexão: rede volta e o jogador vê a posição atual", async () => {
    await player.send("Network.emulateNetworkConditions", {
      offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1,
    });
    await waitFor(player, online, 25000, "reconectar sozinho");
    await waitFor(player, tokenAt(8, 6), 5000, "posição atual após reconectar");
  });
} finally {
  close();
  chrome.kill();
  await sleep(300);
  try {
    rmSync(profile, { recursive: true, force: true });
  } catch {}
}

console.log(failed ? "FALHOU" : "OK: ponta a ponta passou");
process.exit(failed ? 1 : 0);
