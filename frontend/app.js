"use strict";
const $ = id => document.getElementById(id);
let language = "fr";
try {
  if (localStorage.getItem("biomehunter.language") === "en") language = "en";
} catch { /* Private browsing may disable storage. */ }
const tr = (fr, en) => language === "en" ? en : fr;
const groupName = group => group === "Grottes" ? tr("Grottes", "Caves") : group;
let numbers;
const translations = [];
for (const attr of ["", "aria-label", "placeholder"]) {
  const key = attr ? "data-en-" + attr : "data-en";
  for (const node of document.querySelectorAll("[" + key + "]")) {
    const fr = attr ? node.getAttribute(attr) : node.textContent;
    const en = node.getAttribute(key);
    translations.push(() => {
      if (attr) node.setAttribute(attr, tr(fr, en));
      else node.textContent = tr(fr, en);
    });
  }
}
function translatePage() {
  document.documentElement.lang = language;
  numbers = new Intl.NumberFormat(tr("fr-FR", "en-US"));
  for (const apply of translations) apply();
  for (const button of document.querySelectorAll(".languages button")) {
    button.setAttribute("aria-pressed", String(button.lang === language));
  }
  document.querySelector(".check a").href = "https://www.minecraft.net/" + tr("fr-fr", "en-us") + "/eula";
}
translatePage();
const fmt = n => n == null ? "—" : numbers.format(n);
const names = () => ({
  running: tr("En recherche", "Searching"),
  paused: tr("En pause", "Paused"),
  stopped: tr("Arrêtée", "Stopped"),
  finished: tr("Terminée", "Finished"),
  idle: tr("Inactif", "Idle")
});
const statusNames = () => ({
  estimated: tr("Estimé", "Estimated"),
  vanilla_sample_verified: tr("Échantillon confirmé", "Sample verified"),
  vanilla_exact_verified: tr("Surface exacte", "Exact area"),
  vanilla_sample_rejected: tr("Point rejeté", "Point rejected")
});
let state, rows = [],
  selected, exact = false,
  revision = "",
  toastTimer;
let catalog, displayedRun, requestNumber = 0;

function description(c) {
  const info = catalog[c.biome];
  return info.label + " · " + groupName(info.group) + " · " + (c.y == null ? "surface" : "Y=" + c.y);
}

function targetKey(c) {
  return new URLSearchParams({biome: c.biome, y: c.y ?? "surface"}).toString();
}

function normalizeText(text) {
  return text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replaceAll("_", " ");
}

function setAltitude(level) {
  const info = catalog[$("biome").value];
  const y = $("altitude");
  y.disabled = !info;
  if (!info) {
    $("targetHint").textContent = tr("Aucun biome trouvé", "No biome found");
    return;
  }
  y.min = info.min_y;
  y.max = info.max_y;
  y.required = info.y != null;
  y.value = level ?? info.y ?? "";
  $("targetHint").textContent = groupName(info.group) + " · " + (y.required ?
    tr("Coupe horizontale de ", "Horizontal slice from ") + y.min + tr(" à ", " to ") + y.max : tr("Laisse Y vide pour suivre la surface.", "Leave Y blank to follow the surface."));
}

function populateBiomes(preferred, level) {
  const filter = normalizeText($("biomeSearch").value.trim());
  const picker = $("biome");
  const groups = new Map();
  picker.replaceChildren();
  const entries = Object.entries(catalog).sort((a,b) => a[1].label.localeCompare(b[1].label, language));
  for (const [id, info] of entries) {
    if (!normalizeText(info.label + " " + info.fr + " " + id + " " + info.group).includes(filter)) continue;
    if (!groups.has(info.group)) {
      const group = document.createElement("optgroup");
      group.label = groupName(info.group);
      groups.set(info.group, group);
    }
    const option = new Option(info.label + " · " + id.slice(10), id);
    groups.get(info.group).append(option);
  }
  for (const name of ["Overworld", "Grottes", "Nether", "End"]) {
    if (groups.has(name)) picker.append(groups.get(name));
  }
  if (Array.from(picker.options).some(o => o.value === preferred)) picker.value = preferred;
  setAltitude(picker.value === preferred ? level : null);
}

$("biomeSearch").oninput = () => populateBiomes($("biome").value, $("altitude").value);
$("biome").onchange = () => setAltitude(null);

function rankingOptions(s, current) {
  const picker = $("rankingTarget");
  const before = picker.value;
  const choices = new Map([[targetKey(current), current]]);
  for (const t of s.targets) choices.set(targetKey(t), t);
  picker.replaceChildren();
  for (const [key, c] of choices) picker.add(new Option(description(c), key));
  if (displayedRun === s.run?.id && choices.has(before)) picker.value = before;
  displayedRun = s.run?.id;
}

$("rankingTarget").onchange = () => loadRows().catch(e => message(e.message));

function localError(text) {
  const messages = {
    "Stop the current search first": "Arrête d’abord la recherche en cours.",
    "Invalid run state": "Impossible de modifier la recherche dans cet état.",
    "No current run": "Aucune recherche en cours.",
    "Strides must be decreasing integers in [1, 1024]": "Les pas doivent être des entiers décroissants de 1 à 1 024.",
    "Sampling grid exceeds RAM budget. Increase stride or budget.": "Mémoire insuffisante. Augmente le pas initial ou le budget mémoire.",
    "Integer out of range": "Valeur hors limites.",
    "Seeds and sequence indices must be decimal strings": "Utilise des nombres entiers pour la seed et l’index."
  };
  if (language === "en" && text.startsWith("Altitude Y attendue")) return "Y level out of range.";
  if (language === "en" && text.startsWith("Biome absent")) return "Select a natural Java 1.21.1 biome.";
  if (language === "fr") {
    const range = text.match(/^(\w+) must be an integer in \[(\d+), (\d+)\]$/);
    if (range) return (fields().find(f => f[0] === range[1])?.[1] || range[1]) + " — entier de " + range[2] + " à " + range[3];
    return messages[text] || text;
  }
  return text;
}

function message(s) {
  $("message").textContent = s;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("message").textContent = "", 5500);
}
async function get(path) {
  const r = await fetch(path);
  if (!r.ok) throw Error(localError((await r.json()).error));
  return r.json();
}
async function post(path, data = {}) {
  const r = await fetch("/api/" + path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json"
    },
    body: JSON.stringify(data)
  });
  if (!r.ok) throw Error(localError((await r.json()).error));
  return r.json();
}

function guard(f) {
  return async (...args) => {
    try {
      return await f(...args);
    } catch (e) {
      message(e.message);
    }
  };
}
const fields = () => [
  ["mode", tr("Séquence", "Search mode"), ["random", "range", "manual"]],
  ["seed", tr("Seed / graine maîtresse", "Seed / master seed"), "text"],
  ["index", tr("Index de départ", "Start index"), "text"],
  ["limit", tr("Nombre de seeds", "Number of seeds"), "number"],
  ["radius", tr("Rayon (blocs)", "Radius (blocks)"), "number"],
  ["threads", tr("Threads CPU", "CPU threads"), "number"],
  ["parallel", tr("Seeds en parallèle", "Seeds in parallel"), "number"],
  ["strides", tr("Pas successifs (blocs)", "Scan steps (blocks)"), "text"],
  ["tile", tr("Côté de tuile (points)", "Tile width (points)"), "number"],
  ["fine_tiles", tr("Tuiles par passe fine", "Tiles per fine pass"), "number"],
  ["candidates", tr("Candidats par seed", "Candidates per seed"), "number"],
  ["ram_mb", tr("Budget moteur (Mio)", "Engine memory (MiB)"), "number"],
  ["vram_mb", tr("Budget CUDA (Mio)", "CUDA memory (MiB)"), "number"],
  ["verify_side", tr("Côté du test vanilla", "Vanilla test width"), "number"],
  ["disk_mb", tr("Disque du serveur (Mio)", "Server disk space (MiB)"), "number"],
  ["retain", tr("Scans à conserver", "Scans to keep"), "number"],
  ["gpu", tr("Calcul sur GPU", "GPU compute"), "checkbox"]
];

function form(c) {
  $("formError").textContent = "";
  $("biomeSearch").value = "";
  populateBiomes(c.biome, c.y);
  $("fields").replaceChildren();
  $("advanced").replaceChildren();
  for (const [key, title, type] of fields()) {
    const l = document.createElement("label");
    l.textContent = title + " ";
    let i;
    if (Array.isArray(type)) {
      i = document.createElement("select");
      for (const [j, v] of type.entries()) {
        const o = document.createElement("option");
        o.value = v;
        o.textContent = [tr("Aléatoire reproductible", "Repeatable random"), tr("Plage consécutive", "Consecutive range"), tr("Seed manuelle", "Manual seed")][j];
        i.append(o);
      }
    } else {
      i = document.createElement("input");
      i.type = type;
      if (type !== "checkbox") i.required = true;
    }
    i.name = key;
    if (type === "checkbox") i.checked = c[key];
    else i.value = Array.isArray(c[key]) ? c[key].join(", ") : c[key];
    l.append(i);
    $(["mode", "seed", "radius", "limit"].includes(key) ? "fields" : "advanced").append(l);
  }
}

function settings() {
  $("more").open = false;
  $("dialog").scrollTop = 0;
  if (!state) return;
  form(state.run?.config || state.defaults);
  $("dialog").showModal();
}
$("settings").onclick = $("start").onclick = settings;
$("close").onclick = () => $("dialog").close();
$("demo").onclick = () => form({
  ...state.defaults,
  biome: $("biome").value || state.defaults.biome,
  y: $("altitude").value === "" ? null : $("altitude").valueAsNumber,
  mode: "manual",
  seed: "42",
  radius: 6000,
  strides: [128, 32, 8],
  tile: 32,
  threads: Math.min(4, state.defaults.threads),
  fine_tiles: 64
});
$("form").onsubmit = guard(async e => {
  e.preventDefault();
  const c = {biome: $("biome").value, y: $("altitude").value === "" ? null : $("altitude").valueAsNumber};
  for (const [k, , type] of fields()) {
    const i = $("form").elements[k];
    c[k] = type === "number" ? Number(i.value) : type === "checkbox" ? i.checked : k === "strides" ? i.value
      .split(",").map(Number) : i.value;
  }
  try {
    await post("start", c);
  } catch (error) {
    $("formError").textContent = error.message;
    return;
  }
  $("dialog").close();
  await refresh();
});
for (const k of ["pause", "resume", "stop"]) $(k).onclick = guard(async () => {
  await post(k);
  await refresh();
});

function update(s) {
  state = s;
  const r = s.run,
    key = r?.state || "idle";
  $("state").textContent = names()[key] || key;
  const current = r?.config || s.defaults;
  document.body.dataset.running = key;
  $("mapHint").textContent = key === "running" ? tr("Recherche en cours… La carte apparaîtra au premier résultat.", "Searching… The map will appear with the first result.") :
    exact ? tr("Aucune surface vérifiée pour cette sélection.", "No verified areas for this selection.") : tr("Lance une recherche pour révéler la carte.", "Start a search to reveal the map.");
  $("current").textContent = r ? description(current) : tr("Trouve les plus grandes étendues parmi 63 biomes.", "Find the largest connected areas across 63 biomes.");
  $("bestLabel").textContent = tr("blocs² · ", "blocks² · ") + catalog[current.biome].label;
  $("best").textContent = fmt(s.stats.best);
  $("completed").textContent = fmt(r?.completed || 0);
  $("count").textContent = fmt(s.stats.count);
  $("speed").textContent = r?.wall ? fmt(Math.round(r.queries / r.wall)) : "—";
  const partial = r?.partial || 0;
  // French uses the singular for 0 and 1; English only for exactly 1.
  $("partial").textContent = partial + tr(partial > 1 ? " scans partiels" : " scan partiel", partial === 1 ? " partial scan" : " partial scans");
  $("compute").textContent = [s.gpu, s.telemetry.cpu_percent == null ? "" : tr("CPU processus ", "Process CPU ") + fmt(s.telemetry
    .cpu_percent) + " %", s.telemetry.device_gpu_percent == null ? "" : tr("GPU système ", "System GPU ") + fmt(s.telemetry
    .device_gpu_percent) + " %"].filter(Boolean).join(" · ");
  $("memory").textContent = s.memory ? tr("RAM processus ", "Process RAM ") + fmt(Math.round(s.memory / 1048576)) + tr(" Mio", " MiB") : "";
  $("time").textContent = r ? "Session " + fmt(r.elapsed) + tr(" s · tuiles ", " s · tiles ") + fmt(Number(r.wall.toFixed(2))) +
    " s · CPU " + fmt(Number(r.cpu.toFixed(2))) + " s" : "";
  $("progress").textContent = s.live.seed ? 'Seed ' + s.live.seed + tr(" · pas ", " · step ") + s.live.stride + " · " + s.live.tiles +
    "/" + s.live.total + tr(" tuiles", " tiles") + (s.live.seeds > 1 ? " · " + s.live.seeds + tr(" seeds en parallèle", " seeds in parallel") : "") : "";
  $("queue").textContent = s.job.state === "running" ? tr("1 vérification en cours", "1 verification in progress") : tr("0 vérification en attente", "No pending checks");
  $("start").hidden = ["paused", "running"].includes(key);
  $("pause").hidden = key !== "running";
  $("resume").hidden = key !== "paused";
  $("stop").hidden = !["running", "paused"].includes(key);
  $("cancel").hidden = s.job.state !== "running";
  $("verify").disabled = s.job.state === "running";
  const rev = [r?.id, r?.completed, s.stats.count, s.job.state, s.job.record].join("/");
  if (rev !== revision) {
    revision = rev;
    rankingOptions(s, current);
    loadRows().catch(e => message(e.message));
    if (s.job.error) message(s.job.error);
  }
  if (r?.error) $("progress").textContent = r.error;
}
async function refresh() {
  update(await get("/api/state"));
}
async function loadRows() {
  const serial = ++requestNumber;
  const key = $("rankingTarget").value;
  $("csv").href = "/api/records.csv?" + key;
  const list = await get("/api/records?" + key);
  if (serial !== requestNumber) return;
  rows = list;
  await syncSelection();
}

async function syncSelection() {
  const visible = renderRows();
  const choice = visible.find(r => r.id === selected?.id) || visible[0];
  if (choice) {
    if (choice.id !== selected?.id || choice.status !== selected?.status) await select(choice);
  } else {
    selected = null;
    map = null;
    $("detail").hidden = true;
    $("mapbadge").textContent = tr("Aucune carte sélectionnée", "No map selected");
    $("legendBiome").textContent = tr("Biome ciblé", "Target biome");
    $("stride").textContent = "—";
    draw();
  }
}

function renderRows() {
  const list = rows.filter(r => !exact || r.exact_area != null).sort((a, b) => $("sort").value === "recent" ? b.id - a
    .id : (exact ? b.exact_area - a.exact_area : b.area - a.area));
  const body = $("rows");
  body.replaceChildren();
  for (const r of list) {
    const row = document.createElement("tr");
    if (r.id === selected?.id) row.className = "selected";
    const g = r.geometry;
    for (const [i, t] of [r.seed, fmt(exact ? r.exact_area : r.area), g.point.join(" / "), statusNames()[r.status], (
          exact ? r.evidence.geometry.clipped : g.clipped) ? tr("Cercle atteint", "Radius reached") : g.partial && !exact ? tr("Tuile ouverte", "Open tile") :
        tr("Intérieur", "Interior")
      ].entries()) {
      const td = document.createElement("td");
      if (i === 0) {
        const b = document.createElement("button");
        b.textContent = t;
        b.onclick = guard(() => select(r));
        td.append(b);
      } else td.textContent = t;
      row.append(td);
    }
    body.append(row);
  }
  $("empty").hidden = !!list.length;
  $("empty").textContent = exact ? tr("Aucune surface entièrement vérifiée.", "No fully verified areas.") : tr("Aucune zone enregistrée pour ce biome.", "No areas saved for this biome.");
  return list;
}
for (const [key, value] of [
    ["est", false],
    ["exact", true]
  ]) $(key).onclick = () => {
  exact = value;
  $("est").setAttribute("aria-pressed", !exact);
  $("exact").setAttribute("aria-pressed", exact);
  $("mapHint").textContent = exact ? tr("Aucune surface vérifiée pour cette sélection.", "No verified areas for this selection.") : tr("Lance une recherche pour révéler la carte.", "Start a search to reveal the map.");
  syncSelection().catch(e => message(e.message));
};
$("sort").onchange = renderRows;
async function select(r, keepView = false) {
  selected = r;
  renderRows();
  $("detail").hidden = false;
  const g = r.geometry,
    e = r.evidence;
  $("recordtitle").textContent = catalog[r.config.biome].label + " · Seed " + r.seed;
  $("legendBiome").textContent = catalog[r.config.biome].label;
  $("tp").disabled = true;
  const data = [
    ["Biome", r.config.biome],
    [tr("Mesure", "Measurement"), description(r.config)],
    [tr("Estimation", "Estimate"), fmt(r.area) + tr(" blocs² · ", " blocks² · ") + fmt(r.area / 1e6) + " km²"],
    [tr("Statut", "Status"), statusNames()[r.status]],
    [tr("Point représentatif", "Representative point"), g.point.join(" / ")],
    [tr("Emprise des points", "Sample bounds"), g.bbox.join(" / ")],
    [tr("Centre du balayage X / Z", "Scan center X / Z"), [r.sx, r.sz].join(" / ")],
    [tr("Spawn Overworld X / Y / Z", "Overworld spawn X / Y / Z"), e?.spawn?.join(" / ") || tr("À vérifier", "Not yet verified")],
    [tr("Résolution", "Resolution"), g.stride + tr(" blocs · ", " blocks · ") + fmt(g.cells) + tr(" points du biome", " biome samples")],
    [tr("Surface exacte", "Exact area"), r.exact_area == null ? tr("Indéterminée", "Unknown") : fmt(r.exact_area) + tr(" blocs²", " blocks²")],
    [tr("Limite de zone", "Area boundary"), g.clipped ? tr("Cercle atteint", "Radius reached") : g.partial ? tr("Raffinement ouvert", "Open refinement boundary") :
    tr("Contour observé à ce pas", "Closed at this resolution")],
    [tr("Vérification", "Verification"), e ? e.queries + tr(" colonnes · ", " columns · ") + e.heightmap : tr("En attente", "Pending")],
    [tr("Enregistrement", "Recorded"), r.created + " UTC"],
    [tr("Générateur", "Generator"), "Cubiomes " + state.engine.slice(0, 8)]
  ];
  $("facts").replaceChildren();
  for (const [k, v] of data) {
    const box = document.createElement("div"),
      dt = document.createElement("dt"),
      dd = document.createElement("dd");
    dt.textContent = k;
    dd.textContent = v;
    box.append(dt, dd);
    $("facts").append(box);
  }
  for (const key of ["json", "world", "log"]) {
    $(key).href = "/api/record/" + r.id + "/" + key;
    $(key).hidden = key !== "json" && !e;
  }
  const m = keepView ? map : await get("/api/record/" + r.id + "/map");
  if (selected?.id !== r.id) return;
  for (const p of m.passes) {
    const box = document.createElement("div"),
      dt = document.createElement("dt"),
      dd = document.createElement("dd");
    dt.textContent = tr("Couverture · pas ", "Coverage · step ") + p.stride;
    dd.textContent = fmt(p.sampled) + " / " + fmt(p.eligible) + " points · " + fmt(p.skipped) + tr(" omis", " skipped");
    box.append(dt, dd);
    $("facts").append(box);
  }
  $("tp").disabled = false;
  $("mapbadge").textContent = "Seed " + r.seed;
  $("stride").textContent = "1 point / " + m.stride + tr(" blocs", " blocks");
  if (keepView) return redraw();
  map = {
    ...m,
    id: r.id,
    keyset: new Set(m.keys.map(p => p.join(","))),
    cache: new Map(),
    samples: []
  };
  canvas.parentElement.classList.remove("blank");
  fit(false);
  if (e) {
    const proof = await get("/api/record/" + r.id + "/evidence");
    if (map?.id === r.id) {
      map.samples = proof.samples;
      map.realSpawn = proof.center || [proof.spawn[0], proof.spawn[2]];
      draw();
    }
  }
}
$("verify").onclick = () => {
  $("verifyTarget").textContent = description(selected.config) + " · Seed " + selected.seed;
  $("consentform").reset();
  $("consent").showModal();
};
$("noconsent").onclick = () => $("consent").close();
$("consentform").onsubmit = guard(async e => {
  e.preventDefault();
  await post("verify", {
    id: selected.id,
    accept_eula: true
  });
  $("consent").close();
  await refresh();
});
$("cancel").onclick = guard(() => post("cancel-verification"));
$("copy").onclick = guard(async () => {
  await navigator.clipboard.writeText(selected.seed);
  message(tr("Seed copiée", "Seed copied"));
});
$("tp").onclick = guard(async () => {
  await navigator.clipboard.writeText(selected.evidence?.tp || map.tp);
  if (selected.config.y != null) message(tr("Commande copiée · passe en mode spectateur pour visiter cette coupe.", "Command copied. Use spectator mode to visit this slice."));
  else message(selected.evidence ? tr("Commande copiée", "Command copied") : tr("Commande copiée · altitude à confirmer en jeu", "Command copied. Check the height in game."));
});
$("delete").onclick = guard(async () => {
  if (confirm(tr("Supprimer cette mesure et son export local ?", "Delete this record and its local export?"))) {
    await post("delete", {
      id: selected.id
    });
    await loadRows();
    await refresh();
  }
});
const canvas = $("canvas"),
  ctx = canvas.getContext("2d");
let map = null,
  cam = {
    x: 0,
    z: 0,
    scale: .1
  },
  drag = null,
  scheduled = false;

function redraw() {
  if (!scheduled) {
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      draw();
    });
  }
}

function fit(circle) {
  if (!map) return;
  const [x0, z0, x1, z1] = map.geometry.bbox;
  const [sx, sz] = map.realSpawn || map.spawn;
  cam.x = circle ? sx : (x0 + x1) / 2;
  cam.z = circle ? sz : (z0 + z1) / 2;
  cam.scale = Math.min(canvas.clientWidth / Math.max(32, circle ? 2 * map.radius : (x1 - x0 + map.stride)), canvas
    .clientHeight / Math.max(32, circle ? 2 * map.radius : (z1 - z0 + map.stride))) * .78;
  redraw();
}

function zoom(f, px = canvas.clientWidth / 2, py = canvas.clientHeight / 2) {
  const x = (px - canvas.clientWidth / 2) / cam.scale,
    z = (py - canvas.clientHeight / 2) / cam.scale;
  cam.scale = Math.max(.0007, Math.min(45, cam.scale * f));
  cam.x += x - (px - canvas.clientWidth / 2) / cam.scale;
  cam.z += z - (py - canvas.clientHeight / 2) / cam.scale;
  redraw();
}
$("plus").onclick = () => zoom(1.6);
$("minus").onclick = () => zoom(1 / 1.6);
$("fit").onclick = () => fit(false);
$("circle").onclick = () => fit(true);
let inFlight = 0;

function tileImage(m, tx, tz) {
  const key = tx + "," + tz;
  if (m.cache.has(key)) return m.cache.get(key);
  if (inFlight >= 8) return null;
  m.cache.set(key, null);
  inFlight++;
  fetch("/api/record/" + m.id + "/map/" + tx + "/" + tz).then(async r => {
    if (!r.ok) throw Error(tr("Tuile indisponible", "Tile unavailable"));
    const buf = new Uint8Array(await r.arrayBuffer());
    const t = document.createElement("canvas");
    t.width = t.height = m.tile;
    const c = t.getContext("2d"),
      im = c.createImageData(m.tile, m.tile);
    for (let i = 0; i < buf.length; i++) {
      if (!buf[i]) continue;
      im.data.set(buf[i] === 2 ? [255, 201, 88, 255] : [54, 104, 120, 255], i * 4);
    }
    c.putImageData(im, 0, 0);
    const outline = new Path2D();
    for (let i = 0; i < buf.length; i++) {
      if (buf[i] !== 2) continue;
      const col = i % m.tile, row = Math.floor(i / m.tile);
      for (const [dx, dz] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) {
        const nx = col + dx, nz = row + dz;
        if (nx < 0 || nz < 0 || nx >= m.tile || nz >= m.tile || buf[nz * m.tile + nx] !== 1) continue;
        const edgeX = col + dx / 2, edgeZ = row + dz / 2;
        outline.moveTo(edgeX - dz / 2, edgeZ - dx / 2);
        outline.lineTo(edgeX + dz / 2, edgeZ + dx / 2);
      }
    }
    m.cache.set(key, {
      t, outline,
      buf
    });
  }).catch(e => {
    m.cache.set(key, false);
    message(e.message);
  }).finally(() => {
    inFlight--;
    redraw();
  });
  return null;
}

function draw() {
  const w = canvas.clientWidth,
    h = canvas.clientHeight,
    dpr = Math.min(2, devicePixelRatio || 1);
  if (!w || !h) return;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#10202b";
  ctx.fillRect(0, 0, w, h);
  ctx.strokeStyle = "#192f3c";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = 0; x < w; x += 32) {
    ctx.moveTo(x, 0);
    ctx.lineTo(x, h);
  }
  for (let z = 0; z < h; z += 32) {
    ctx.moveTo(0, z);
    ctx.lineTo(w, z);
  }
  ctx.stroke();
  canvas.parentElement.classList.toggle("blank", !map);
  if (!map) {
    // Decorative contours only appear on an empty canvas.
    ctx.strokeStyle = "#244550";
    for (const [cx, cy] of [[0, h * .83], [w, h * .1]]) {
      for (let k = 1; k < 15; k++) {
        ctx.beginPath();
        for (let j = 0; j <= 160; j++) {
          const t = j * Math.PI / 80;
          const radius = (14 + k * 15) * (1 + .14 * Math.sin(4*t + k*.12) + .07 * Math.cos(7*t));
          ctx.lineTo(cx + Math.cos(t)*radius*1.6, cy + Math.sin(t)*radius);
        }
        ctx.stroke();
      }
    }
    return;
  }
  const x = v => (v - cam.x) * cam.scale + w / 2,
    z = v => (v - cam.z) * cam.scale + h / 2;
  const step = map.stride,
    span = step * map.tile,
    cell = step * cam.scale;
  ctx.imageSmoothingEnabled = false;
  for (const [tx, tz] of map.keys) {
    const px = x(tx * span),
      pz = z(tz * span),
      side = span * cam.scale;
    if (px > w || pz > h || px + side < 0 || pz + side < 0) continue;
    const entry = tileImage(map, tx, tz);
    if (!entry) continue;
    if (cell > 4 && step > 1) {
      const sz = Math.max(2, Math.min(6, cell * .55));
      for (let i = 0; i < entry.buf.length; i++) {
        const v = entry.buf[i];
        if (!v) continue;
        ctx.fillStyle = v === 2 ? "#ffc958" : "#366878";
        ctx.fillRect(px + (i % map.tile) * cell - sz / 2, pz + Math.floor(i / map.tile) * cell - sz / 2, sz, sz);
      }
    } else ctx.drawImage(entry.t, px - cell / 2, pz - cell / 2, side, side);
    if (cell >= 1.5) {
      ctx.save();
      ctx.translate(px, pz);
      ctx.scale(cell, cell);
      ctx.strokeStyle = "#ffda88";
      ctx.lineWidth = 1 / cell;
      ctx.stroke(entry.outline);
      ctx.restore();
    }
  }
  const [sx, sz] = map.realSpawn || map.spawn;
  ctx.strokeStyle = "#9cbb9a";
  ctx.setLineDash([5, 6]);
  ctx.beginPath();
  ctx.arc(x(sx), z(sz), map.radius * cam.scale, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = "#d9e8d0";
  ctx.fillRect(x(sx) - 3, z(sz) - 3, 6, 6);
  ctx.font = "11px Consolas";
  const centerLabel = map.dimension === "minecraft:overworld" ? (map.realSpawn ? tr("Spawn vanilla", "Vanilla spawn") : tr("Spawn estimé", "Estimated spawn")) : tr("Centre de recherche", "Search center");
  ctx.fillText(centerLabel, x(sx) + 7, z(sz));
  for (const [px, , pz, biome] of map.samples) {
    ctx.fillStyle = biome === map.biome ? "#9bdbdc" : "#487f85";
    const dot = Math.max(1, cam.scale * .7);
    ctx.fillRect(x(px) - dot / 2, z(pz) - dot / 2, dot, dot);
  }
  const [ax, az] = map.geometry.point;
  // The tip of the flag points to the exact sampled position.
  const fx = Math.round(x(ax)), fy = Math.round(z(az));
  ctx.fillStyle = "#111826";
  ctx.fillRect(fx - 2, fy - 26, 5, 26);
  ctx.fillRect(fx - 2, fy - 26, 21, 14);
  ctx.fillStyle = "#fffbe5";
  ctx.fillRect(fx, fy - 24, 1, 23);
  ctx.fillStyle = "#ed4e4b";
  ctx.fillRect(fx + 2, fy - 24, 15, 10);
  ctx.fillStyle = "#ff9780";
  ctx.fillRect(fx + 2, fy - 24, 15, 2);
  const unit = 2 ** Math.floor(Math.log2(85 / cam.scale));
  ctx.fillStyle = "#e5e9d8";
  ctx.fillRect(17, h - 19, unit * cam.scale, 2);
  ctx.fillText(fmt(unit) + tr(" blocs", " blocks"), 17, h - 25);
}
canvas.onwheel = e => {
  e.preventDefault();
  const r = canvas.getBoundingClientRect();
  zoom(e.deltaY < 0 ? 1.3 : 1 / 1.3, e.clientX - r.left, e.clientY - r.top);
};
canvas.onpointerdown = e => {
  drag = [e.clientX, e.clientY];
  canvas.setPointerCapture(e.pointerId);
};
canvas.onpointerup = canvas.onpointercancel = () => drag = null;
canvas.onpointermove = e => {
  if (drag) {
    cam.x -= (e.clientX - drag[0]) / cam.scale;
    cam.z -= (e.clientY - drag[1]) / cam.scale;
    drag = [e.clientX, e.clientY];
    redraw();
  }
  const r = canvas.getBoundingClientRect();
  $("readout").textContent = "X " + Math.round(cam.x + (e.clientX - r.left - r.width / 2) / cam.scale) + "   Z " +
    Math.round(cam.z + (e.clientY - r.top - r.height / 2) / cam.scale);
};
canvas.onkeydown = e => {
  const delta = 40 / cam.scale;
  if (e.key === "ArrowLeft") cam.x -= delta;
  else if (e.key === "ArrowRight") cam.x += delta;
  else if (e.key === "ArrowUp") cam.z -= delta;
  else if (e.key === "ArrowDown") cam.z += delta;
  else if (e.key === "+") zoom(1.5);
  else if (e.key === "-") zoom(1 / 1.5);
  else return;
  e.preventDefault();
  redraw();
};
$("png").onclick = () => {
  if (!map) return message(tr("Sélectionne un résultat.", "Select a result."));
  const a = document.createElement("a");
  a.download = "biomehunter-" + map.biome.slice(10) + "-" + map.id + ".png";
  a.href = canvas.toDataURL();
  a.click();
};
new ResizeObserver(redraw).observe(canvas);

function nav() {
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("active", a.hash === (location.hash ||
    "#overview")));
}
onhashchange = nav;
nav();
async function connect() {
  catalog = await get("/api/biomes");
  for (const [id, info] of Object.entries(catalog)) {
    info.fr = info.label;
    info.en = id.slice(10).split("_").map(word => word[0].toUpperCase()+word.slice(1)).join(" ");
    info.label = info[language];
  }
  await refresh();
  const events = new EventSource("/api/events");
  events.onmessage = e => {
    connected = true;
    const s = JSON.parse(e.data);
    $("link").textContent = tr("Moteur connecté", "Engine connected");
    update(s);
  };
  events.onerror = () => {
    connected = false;
    $("link").textContent = tr("Reconnexion…", "Reconnecting…");
  };
}
let connected = false;
for (const button of document.querySelectorAll(".languages button")) {
  button.onclick = guard(async () => {
    if (language === button.lang) return;
    language = button.lang;
    try { localStorage.setItem("biomehunter.language", language); } catch { /* Session only. */ }
    translatePage();
    if (catalog) for (const info of Object.values(catalog)) info.label = info[language];
    if (!state) return;
    $("link").textContent = connected ? tr("Moteur connecté", "Engine connected") : tr("Reconnexion…", "Reconnecting…");
    rankingOptions(state, state.run?.config || state.defaults);
    update(state);
    if (selected) await select(selected, map?.id === selected.id);
    else await syncSelection();
  });
}
connect().catch(e => message(e.message));

$("advanced").addEventListener("invalid", () => { $("more").open = true; }, true);

// Original pixel artwork, drawn once at its native resolution.
function painter(canvas) {
  const c = canvas.getContext("2d");
  return (x,y,w,h,color) => {
    c.fillStyle = color;
    c.fillRect(Math.floor(x),Math.floor(y),w,h);
  };
}

function panorama() {
  const rect = painter($("vista"));
  let seed = 9842;
  const rand = n => ((seed = (Math.imul(seed,1664525)+1013904223) >>> 0) / 4294967296 * n) | 0;
  const pick = colors => colors[rand(colors.length)];
  for (let y=0;y<72;y++) {
    const t = y/72;
    rect(0,y,540,1,"rgb("+[72+181*t,159+72*t,235-73*t].join(",")+")");
  }
  for (let s=74;s>=16;s-=6) rect(335-s/2,30-s/2,s,s,"#ffdf810d");

  for (let i=0;i<18;i++) {
    const x=rand(530), y=rand(32)+3;
    for(let j=0;j<4;j++) {
      const w=rand(27)+8, h=2+rand(4), left=x+rand(31);
      rect(left,y-h+1,w,h,"#f7d8ba");
      rect(left,y-h,w,h-1,"#fff5db");
    }
  }
  rect(327,22,16,16,"#fffdd2");
  // Snow caps, lit faces and terraced ridges.
  for (let layer=0;layer<2;layer++) {
    for(let x=0;x<540;x+=2) {
      const peak = layer ? 42-29*Math.exp(-(((x-404)/32)**2))-21*Math.exp(-(((x-227)/23)**2)) :
        33+9*Math.sin(x*.066)+5*Math.sin(x*.17);
      const y=Math.floor((peak+13+Math.sin(x*.29)*3+Math.sin(x*.085)*5+rand(3))/2)*2;
      const shade=Math.sin(x*.15)+Math.sin(x*.33)>.25;
      rect(x,y,2,68-y,layer ? (shade?"#607698":"#7f9bbb") : "#a8bad2");
      if(layer && y<40) rect(x,y,2,Math.max(1,36-y+rand(6)),shade?"#bcd8e9":"#f5f8ee");
    }
  }
  function pine(x,y,h,palette) {
    rect(x-1,y-h,2,h,"#493740");
    for(let j=0;j<4;j++){
      const w=1+Math.floor(h*(.044+j*.032)), top=y-h+Math.floor(j*h*.17);
      rect(x-w,top,2*w+1,Math.ceil(h*.23),palette[1]);
      rect(x-w,top,w+1,Math.ceil(h*.17),palette[0]);
      rect(x-w,top,w*2,1,palette[2]);
    }
  }
  rect(0,63,540,41,"#398fb6");
  for(let y=63;y<104;y++){
    rect(0,y,540,1,"rgba(174,235,229,"+((104-y)/63)+")");
    for(let i=0;i<8;i++)rect(250+rand(186),y,rand(14)+1,1,pick(["#bde5dd88","#2c79b799"]));
    rect(316+rand(21),y,rand(18)+1,1,"#ffe7aaab");
  }
  for(let x=0;x<540;x+=2){
    const y=52+Math.floor(6*Math.cos(x*.057)+3*Math.sin(x*.15));
    rect(x,y,2,65-y,"#417780");
    if(rand(3))pine(x,y,rand(8)+3,["#56858b","#42747b","#679894"]);
  }
  function land(x,y,w,bottom) {
    for(let i=x;i<x+w;i+=3){
      rect(i,y,3,bottom-y,pick(["#694837","#885439","#754632","#9d6642"]));
      rect(i,y,3,rand(4)+3,pick(["#478332","#508834","#356732"]));
      rect(i,y,3,2,pick(["#aed451","#7eba3e","#8fcb4a"]));
      for(let j=y+6;j<bottom;j+=3)rect(i+rand(2),j,2,2,pick(["#603f3444","#cfa07c44"]));
    }
  }
  for(let i=0;i<6;i++) {
    const y=62+4*i;
    land(0,y,302-i*9,y+8);
    land(373+13*i,y,185,y+8);
    for(let j=0;j<6;j++) {
      const colors=["#22736a","#195260","#468e66"];
      pine(284-i*10-rand(35),y,12+rand(19),colors);
      pine(385+i*13+rand(35),y,11+rand(23),colors);
    }
  }
  function oak(x,y,h) {
    rect(x-5,y-h,11,h,"#503120");
    for(let i=0;i<30;i++)rect(x-5+rand(10),y-h+rand(h-6),1,6,pick(["#915536","#261f23","#6e412b"]));
    for (const [dx,dy,w,b] of [[-33,-10,66,21],[-25,-24,50,18],[-18,-33,34,14],[-39,-3,19,10]]) {
      const a=x+dx,t=y-h+dy;
      rect(a,t,w,b,"#17432d");
      for(let j=0;j<b;j+=2)for(let i=0;i<w;i+=2){
        const bright = j+rand(8)+i*.09;
        rect(a+i,t+j,2,2,bright<6?"#97c83e":bright<11?"#5d9c2a":bright<16?"#397728":pick(["#255529","#124431"]));
      }
    }
  }
  land(422,77,123,105);
  land(456,65,90,104);
  oak(478,66,31);
  oak(539,66,46);
  land(0,79,261,105);
  oak(208,79,38);
  oak(155,79,48);
  for (const [a,y,w] of [[0,85,290],[0,92,319],[0,99,357],[403,89,145],[374,97,170]]) {
    land(a,y,w,106);
    for(let j=0;j<w/4;j++){
      const x=a+rand(w-4),h=rand(5)+2;
      rect(x,y-h,1,h,"#4f972d");
      rect(x+1,y-h+2,1,2,"#7ab032");
      if(!rand(5)){
        rect(x-1,y-h-2,3,3,pick(["#ff5362","#ffca27","#fff5cb"]));
        rect(x,y-h-2,1,1,"#fff9a4");
      }
    }
  }
}
panorama();

const glyphs = {
  B:[30,17,17,30,17,17,30], I:[31,4,4,4,4,4,31], O:[14,17,17,17,17,17,14],
  M:[17,27,31,21,17,17,17], E:[31,16,16,30,16,16,31], H:[17,17,17,31,17,17,17],
  U:[17,17,17,17,17,17,14], N:[17,25,29,21,23,19,17], T:[31,4,4,4,4,4,4],
  R:[30,17,17,30,20,18,17]
};
const letter = painter($("titleArt"));
for(const depth of [2,1,0]) Array.from("BIOMEHUNTER").forEach((ch,i)=>{
  glyphs[ch].forEach((line,y)=>{
    for(let k=0;k<5;k++) if(line & 16>>k) {
      const colors=i<5?["#fffef0","#e4e6d9","#879299"]:["#c1ff70","#83da45","#367337"];
      letter(i*6+k,y+depth,1,1,depth===2?"#0e1925":colors[depth?2:y<4?0:1]);
    }
  });
});

for (const el of document.querySelectorAll("canvas[data-art]")) {
  el.width=el.height=16;
  const box=painter(el), ink="#101721";
  const border=(x,y,w,h,c)=>{
    box(x-1,y-1,w+2,h+2,ink);
    box(x,y,w,h,c);
  };
  switch (el.dataset.art) {
    case "block":
      for(let x=0;x<14;x++){
        const d=Math.floor(Math.abs(6.5-x)*.5);
        box(x+1,d+1,1,12-2*d,"#9f693f");
        box(x+1,d+1,1,7-2*d,"#9ce04b");
        box(x+1,8-d,1,2+x%2,"#589031");
        if(x>6)box(x+1,8-d,1,7,"#1b152550");
        box(x+1,10-d+x%3,1,1,"#683d30");
      }
      break;
    case "gold":
      border(1,2,14,6,"#ffab1b");box(2,3,12,3,ink);
      border(4,1,8,8,"#ffc326");box(5,2,6,1,"#fff6a1");box(5,3,1,4,"#fff6a1");
      box(10,3,2,6,"#e08216");box(5,8,6,2,"#ffa812");box(7,10,2,3,"#ffcf47");
      border(4,13,8,2,"#b26422");box(5,13,6,1,"#ffde57");break;
    case "sprout":
      box(7,7,2,8,"#8ac644");box(2,13,12,2,"#925335");box(4,12,8,2,"#c28a4f");
      for(let j=0;j<5;j++){
        box(1+j,4+j,6-j,2,"#50af40");box(1+j,4,1,j+1,"#b0e956");
        box(8+j,6-j,7-j,2,"#469331");box(9+j,4-j*0.5,2,2,"#90da42");
      }break;
    case "bolt":
      for(let j=0;j<15;j++){
        const x=j<9?8-j*.7:7-(j-9)*.54;
        box(x,j,j<7?5: j<9?10:Math.ceil((15-j)*.9),1,"#ffa22d");
        box(x,j,j<7?3:j<9?8:1,1,"#ffed68");
      }break;
    case "chest":
      border(1,3,14,11,"#bc6828");box(1,3,14,4,"#f4af45");box(1,7,14,2,ink);
      box(2,4,12,1,"#ffe67a");box(2,9,2,4,"#ef9833");box(12,9,2,5,"#844025");
      border(7,7,2,4,"#d4eeee");box(7,7,1,3,"white");break;
    case "compass":
      border(3,2,10,12,"#afb9bc");box(1,4,14,8,"#d8e4de");box(3,4,10,8,"#303748");
      for(let i=0;i<10;i++)box(3+i,12-i,2,2,i<5?"#fff0c9":"#ff5055");break;
    case "map":
      for(let x=0;x<16;x++){
        const y=4+Math.floor(Math.abs(x%10-5)/2);
        box(x,y,1,10,"#98643f");box(x,y,1,9,x>4&&x<10?"#dbae6c":"#ffe1a0");
        box(x,y+2,1,5,x>4&&x<10?"#669448":"#91bc58");
        box(x,10+Math.round(Math.cos(x*.6)),1,2,"#54b0cd");
      }
      border(7,1,6,5,"#f44e40");box(8,6,4,2,"#cf392c");box(9,8,2,2,"#aa241d");
      box(9,2,2,2,"#fff5de");break;
  }
}
