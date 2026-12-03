// Teste de carga leve (RNF-P01): latência de propagação de um movimento confirmado.
//
// Abre todas as conexões de cada mesa (mestre + jogadores), e cada jogador move o próprio token
// em rodízio. Mede, em cada um dos OUTROS clientes da mesa, o tempo entre o envio do item.move e a
// chegada do item.updated correspondente (mesmo processo, mesmo relógio). Meta: p95 ≤ 300 ms.
//
// Uso: python manage.py preparar_carga --base http://127.0.0.1:8000 > carga.json
//      node scripts/carga.mjs carga.json [segundos=20] [movimentos_por_segundo_por_mesa=4]
// Requer Node 22+ (WebSocket nativo).

import { readFileSync } from "node:fs";

const [file, seconds = "20", rate = "4"] = process.argv.slice(2);
if (!file) {
  console.error("uso: node scripts/carga.mjs carga.json [segundos] [movimentos/s por mesa]");
  process.exit(2);
}
const plan = JSON.parse(readFileSync(file, "utf8"));
const wsBase = plan.base.replace(/^http/, "ws");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const sent = new Map(); // item_id:x -> { t0: instante do envio, from: cliente que moveu }
const latencies = [];
let errors = 0;

function connect(tableId, session) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(`${wsBase}/ws/mesas/${tableId}/`, {
      headers: { Cookie: `sessionid=${session}`, Origin: plan.base },
    });
    const client = { ws, items: new Map() };
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.type === "state.snapshot") {
        for (const item of m.payload.items) client.items.set(item.id, item);
        resolve(client);
      } else if (m.type === "item.updated") {
        const item = m.payload.item;
        client.items.set(item.id, item);
        const rec = sent.get(`${item.id}:${item.x}`);
        if (rec && rec.from !== client) latencies.push(performance.now() - rec.t0); // só os OUTROS
      } else if (m.type === "ack" && m.payload?.item) {
        client.items.set(m.payload.item.id, m.payload.item);
      } else if (m.type === "error") {
        errors++;
      }
    };
    ws.onerror = () => reject(new Error(`falha ao conectar na mesa ${tableId}`));
    ws.onclose = (e) => e.code !== 1000 && console.error(`conexão fechada: ${e.code}`);
  });
}

const tables = [];
for (const table of plan.tables) {
  const clients = await Promise.all(table.clients.map((c) => connect(table.id, c.session)));
  tables.push(table.clients.map((c, i) => Object.assign(clients[i], { token: c.token })));
}
const total = tables.flat().length;
console.log(`${total} conexões em ${tables.length} mesas; ${seconds} s a ${rate} movimentos/s por mesa`);

const end = performance.now() + Number(seconds) * 1000;
let turn = 0;
while (performance.now() < end) {
  for (const clients of tables) {
    const movers = clients.filter((c) => c.token);
    const mover = movers[turn % movers.length];
    const item = mover.items.get(mover.token);
    const x = item.x % 2 === 1 ? item.x + 1 : item.x - 1; // vai e volta 1 quadrado
    sent.set(`${item.id}:${x}`, { t0: performance.now(), from: mover });
    mover.ws.send(
      JSON.stringify({
        v: 1,
        type: "item.move",
        id: crypto.randomUUID(),
        payload: { item_id: item.id, x, y: item.y, base_version: item.version },
      }),
    );
  }
  turn++;
  await sleep(1000 / Number(rate));
}
await sleep(1000); // últimos eventos

for (const c of tables.flat()) c.ws.close(1000);
latencies.sort((a, b) => a - b);
const pct = (p) => latencies[Math.min(latencies.length - 1, Math.floor((p / 100) * latencies.length))];
const p95 = pct(95);
console.log(
  `eventos medidos: ${latencies.length} | erros: ${errors} | ` +
    `p50 ${pct(50).toFixed(1)} ms | p95 ${p95.toFixed(1)} ms | máx ${latencies.at(-1).toFixed(1)} ms`,
);
console.log(p95 <= 300 ? "OK: p95 ≤ 300 ms (RNF-P01)" : "FALHOU: p95 acima de 300 ms");
process.exit(p95 <= 300 ? 0 : 1);
