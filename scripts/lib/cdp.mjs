// Chrome headless pelo DevTools Protocol, sem dependências (Node 22+). Usado por scripts/e2e.mjs
// e scripts/aceite-movel.mjs. Cada página fica num perfil isolado (cookies próprios).

import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const CANDIDATES = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
];

/** Abre o Chrome headless e devolve { openPage, close }. Caminho do Chrome: variável CHROME. */
export async function launch() {
  const binary = process.env.CHROME || CANDIDATES.find(existsSync);
  if (!binary) throw new Error("Chrome não encontrado: defina a variável CHROME.");
  const port = 9300 + Math.floor(Math.random() * 500);
  const profile = mkdtempSync(join(tmpdir(), "cdp-"));
  const chrome = spawn(binary, [
    "--headless=new",
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profile}`,
    "about:blank",
  ]);

  let info;
  for (let i = 0; i < 50 && !info; i++) {
    await sleep(200);
    try {
      info = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
    } catch {}
  }
  if (!info) throw new Error("O Chrome não respondeu.");
  const ws = new WebSocket(info.webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r));
  let n = 0;
  const waiting = new Map();
  ws.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.id && waiting.has(m.id)) {
      const { resolve, reject } = waiting.get(m.id);
      waiting.delete(m.id);
      m.error ? reject(new Error(m.error.message)) : resolve(m.result);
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

  /**
   * Página logada com a sessão dada. `mobile`: tela de celular (390×844) com toque.
   * Devolve { send, eval, goto, waitFor }.
   */
  async function openPage({ base, session, url, mobile = false }) {
    const { browserContextId } = await send("Target.createBrowserContext");
    const { targetId } = await send("Target.createTarget", { url: "about:blank", browserContextId });
    const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
    const page = {
      send: (method, params) => send(method, params, sessionId),
      async eval(expression) {
        const r = await send(
          "Runtime.evaluate",
          { expression, awaitPromise: true, returnByValue: true },
          sessionId,
        );
        if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description);
        return r.result.value;
      },
      async goto(target) {
        await page.send("Page.navigate", { url: target });
        await sleep(300);
        await page.waitFor("document.readyState === 'complete'", 10000, "carregar a página");
      },
      async waitFor(expression, timeoutMs, what) {
        const end = Date.now() + timeoutMs;
        while (Date.now() < end) {
          try {
            if (await page.eval(expression)) return;
          } catch {}
          await sleep(100);
        }
        throw new Error(`tempo esgotado esperando: ${what}`);
      },
    };
    await page.send("Page.enable");
    await page.send("Runtime.enable");
    await page.send("Network.enable");
    if (mobile) {
      await page.send("Emulation.setDeviceMetricsOverride", {
        width: 390, height: 844, deviceScaleFactor: 3, mobile: true,
      });
      await page.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
    } else {
      await page.send("Emulation.setDeviceMetricsOverride", {
        width: 1280, height: 800, deviceScaleFactor: 1, mobile: false,
      });
    }
    await page.send("Network.setCookie", { name: "sessionid", value: session, url: base });
    if (url) await page.goto(url);
    return page;
  }

  async function close() {
    ws.close();
    chrome.kill();
    await sleep(300);
    try {
      rmSync(profile, { recursive: true, force: true });
    } catch {}
  }

  return { openPage, close };
}

/** Executa os passos em ordem, mostra ✔/✘ e devolve se todos passaram. */
export function runner() {
  let failed = false;
  return {
    async step(name, fn) {
      const t0 = performance.now();
      try {
        await fn();
        console.log(`✔ ${name} (${Math.round(performance.now() - t0)} ms)`);
      } catch (error) {
        failed = true;
        console.log(`✘ ${name}: ${error.message}`);
      }
    },
    get ok() {
      return !failed;
    },
  };
}

/** Converte o centro de um quadrado (mundo) em coordenadas da página, pelo gancho do tabuleiro. */
export const SCREEN_OF = `(wx, wy) => {
  const { renderer, canvas } = window.__tabletop;
  const r = canvas.getBoundingClientRect();
  const [sx, sy] = renderer.toScreen(wx, wy);
  return [r.left + sx, r.top + sy];
}`;
