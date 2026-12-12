// Launch Chromium against an isolated, temporary BiomeHunter database. Node 22+.
import {
  spawn
} from "node:child_process";
import {
  mkdtemp,
  readFile,
  rm
} from "node:fs/promises";
import {
  tmpdir
} from "node:os";
import {
  join
} from "node:path";
import {
  once
} from "node:events";
import assert from "node:assert/strict";
const dir = await mkdtemp(join(tmpdir(), "biomehunter-ui-"));
const sleep = n => new Promise(r => setTimeout(r, n));
async function until(fn) {
  let last;
  for (let i = 0; i < 180; i++) {
    try {
      const x = await fn();
      if (x) return x;
    } catch (e) {
      last = e;
    }
    await sleep(250);
  }
  throw Error("Browser timeout: " + (last || "condition"));
}
const children = [];

function launch(exe, args) {
  const p = spawn(exe, args, {
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true
  });
  children.push(p);
  return p;
}
async function stop(p) {
  if (p.exitCode !== null || p.signalCode) return;
  const done = once(p, "exit");
  p.kill();
  await done;
}
try {
  const app = launch(process.env.PYTHON || "python", ["hunt.py", "--db", join(dir, "test.sqlite"), "serve", "--port",
    "0"
  ]);
  let log = "";
  app.stdout.on("data", b => log += b);
  app.stderr.on("data", b => process.stderr.write(b));
  const url = await until(() => log.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0]);
  const browser = launch(process.env.CHROME || "chrome", ["--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
    "--disable-gpu", "--disable-background-networking", "--disable-breakpad", "--no-first-run", "--user-data-dir=" +
    join(dir, "chrome"), "--remote-debugging-port=0", url
  ]);
  browser.stderr.on("data", () => {});
  const port = await until(async () => (await readFile(join(dir, "chrome", "DevToolsActivePort"), "utf8")).split("\n")[
    0]);
  const page = await until(async () => (await (await fetch("http://127.0.0.1:" + port + "/json/list")).json()).find(p =>
    p.url.startsWith(url)));
  const sock = new WebSocket(page.webSocketDebuggerUrl);
  await once(sock, "open");
  let seq = 0;
  const waiting = new Map(),
    errors = [];
  sock.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id && waiting.has(m.id)) {
      waiting.get(m.id)(m);
      waiting.delete(m.id);
    }
    if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails.text);
  };

  function cmd(method, params = {}) {
    return new Promise(resolve => {
      const id = ++seq;
      waiting.set(id, resolve);
      sock.send(JSON.stringify({
        id,
        method,
        params
      }));
    });
  }
  async function js(expression) {
    const m = await cmd("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true
    });
    if (m.result?.exceptionDetails) throw Error(m.result.exceptionDetails.text);
    return m.result?.result?.value;
  }
  await cmd("Runtime.enable");
  await until(() => js("document.querySelector('#link')?.textContent==='Moteur connecté'"));
  await js(
    "document.querySelector('#start').click();document.querySelector('#demo').click();document.querySelector('#form').requestSubmit()"
    );
  await until(() => js(
    "document.querySelector('#rows').children.length>0 && document.querySelector('#state').textContent==='Terminée'"
    ));
  await until(() => js(
    "document.querySelector('#mapbadge').textContent==='Seed 42' && inFlight===0 && map?.cache.size>0"));
  assert.equal(await js("document.querySelector('#detail').hidden"), false);
  assert.equal(await js("map.biome"), "minecraft:desert");
  await js("document.querySelector('#start').click()");
  assert.equal(await js("document.querySelector('#biome').options.length"), 63);
  async function filterBiome(text) {
    await js(`document.querySelector('#biomeSearch').value = ${JSON.stringify(text)};
      document.querySelector('#biomeSearch').dispatchEvent(new Event('input'))`);
  }
  await filterBiome("deep_dark");
  assert.equal(await js("document.querySelector('#altitude').value"), "-40");
  await filterBiome("foret carmin");
  assert.equal(await js("document.querySelector('#biome').value"), "minecraft:crimson_forest");
  assert.equal(await js("document.querySelector('#altitude').value"), "64");
  await js("document.querySelector('#demo').click();document.querySelector('#form').requestSubmit()");
  await until(() => js("map?.biome==='minecraft:crimson_forest' && state.run.state==='finished'"));
  assert.equal(await js("map.dimension"), "minecraft:the_nether");
  assert.equal(await js("document.querySelector('#legendBiome').textContent"), "Forêt carmin");
  assert.equal(await js("document.querySelector('#rankingTarget').options.length"), 2);
  await js("document.querySelector('#rankingTarget').selectedIndex=1;document.querySelector('#rankingTarget').dispatchEvent(new Event('change'))");
  await until(() => js("map?.biome==='minecraft:desert' && selected.config.y===null"));
  assert.equal(await js("document.querySelector('#legendBiome').textContent"), "Désert");
  await js("document.querySelector('#exact').click()");
  assert.equal(await js("document.querySelector('#empty').hidden"), false);
  assert.equal(await js("map===null && document.querySelector('#detail').hidden"), true);
  await js("document.querySelector('#est').click()");
  await until(() => js("map?.biome==='minecraft:desert'"));
  await cmd("Emulation.setDeviceMetricsOverride", {
    width: 375,
    height: 760,
    deviceScaleFactor: 1,
    mobile: true
  });
  await until(() => js("document.documentElement.clientWidth===375"));
  assert.equal(await js("document.documentElement.scrollWidth<=376"), true);
  assert.deepEqual(errors, []);
  sock.close();
  console.log("Passed: biome filter, altitude, two searches, rankings, tile map, exact tab, mobile layout.");
} finally {
  for (const p of children.reverse()) {
    await stop(p);
  }
  await rm(dir, {
    recursive: true,
    force: true,
    maxRetries: 5,
    retryDelay: 200
  });
}
