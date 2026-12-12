"use strict";
const $ = id => document.getElementById(id);
const fmt = n => n == null ? "—" : new Intl.NumberFormat("fr-FR").format(n);
const names = {
  running: "En recherche",
  paused: "En pause",
  stopped: "Arrêtée",
  finished: "Terminée",
  idle: "Inactif"
};
const statusNames = {
  estimated: "Estimé",
  vanilla_sample_verified: "Échantillon confirmé",
  vanilla_exact_verified: "Surface exacte",
  vanilla_sample_rejected: "Point rejeté"
};
let state, rows = [],
  selected, exact = false,
  revision = "",
  toastTimer;
let catalog, displayedRun, requestNumber = 0;

function description(c) {
  const info = catalog[c.biome];
  return info.label + " · " + info.group + " · " + (c.y == null ? "surface" : "Y=" + c.y);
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
    $("targetHint").textContent = "Aucun biome trouvé";
    return;
  }
  y.min = info.min_y;
  y.max = info.max_y;
  y.required = info.y != null;
  y.value = level ?? info.y ?? "";
  $("targetHint").textContent = info.group + " · " + (y.required ?
    "Coupe horizontale de " + y.min + " à " + y.max : "Laisse Y vide pour suivre la surface.");
}

function populateBiomes(preferred, level) {
  const filter = normalizeText($("biomeSearch").value.trim());
  const picker = $("biome");
  const groups = new Map();
  picker.replaceChildren();
  const entries = Object.entries(catalog).sort((a,b) => a[1].label.localeCompare(b[1].label, "fr"));
  for (const [id, info] of entries) {
    if (!normalizeText(info.label + " " + id + " " + info.group).includes(filter)) continue;
    if (!groups.has(info.group)) {
      const group = document.createElement("optgroup");
      group.label = info.group;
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

function message(s) {
  $("message").textContent = s;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("message").textContent = "", 5500);
}
async function get(path) {
  const r = await fetch(path);
  if (!r.ok) throw Error((await r.json()).error);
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
  if (!r.ok) throw Error((await r.json()).error);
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
const fields = [
  ["mode", "Séquence", ["random", "range", "manual"]],
  ["seed", "Seed / graine maîtresse", "text"],
  ["index", "Index de départ", "text"],
  ["limit", "Nombre de seeds", "number"],
  ["radius", "Rayon (blocs)", "number"],
  ["threads", "Threads CPU", "number"],
  ["strides", "Pas successifs (blocs)", "text"],
  ["tile", "Côté de tuile (points)", "number"],
  ["fine_tiles", "Tuiles par passe fine", "number"],
  ["candidates", "Candidats par seed", "number"],
  ["ram_mb", "Budget moteur (Mio)", "number"],
  ["vram_mb", "Budget CUDA (Mio)", "number"],
  ["verify_side", "Côté du test vanilla", "number"],
  ["disk_mb", "Disque du serveur (Mio)", "number"],
  ["retain", "Scans à conserver", "number"],
  ["gpu", "Tester CUDA", "checkbox"]
];

function form(c) {
  $("formError").textContent = "";
  $("biomeSearch").value = "";
  populateBiomes(c.biome, c.y);
  $("fields").replaceChildren();
  for (const [key, title, type] of fields) {
    const l = document.createElement("label");
    l.textContent = title + " ";
    let i;
    if (Array.isArray(type)) {
      i = document.createElement("select");
      for (const [j, v] of type.entries()) {
        const o = document.createElement("option");
        o.value = v;
        o.textContent = ["Aléatoire reproductible", "Plage consécutive", "Seed manuelle"][j];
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
    $("fields").append(l);
  }
}

function settings() {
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
  for (const [k, , type] of fields) {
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
  $("state").textContent = names[key] || key;
  const current = r?.config || s.defaults;
  $("current").textContent = (r ? "Recherche · " : "Biome par défaut · ") + description(current);
  $("bestLabel").textContent = "blocs² · " + catalog[current.biome].label;
  $("best").textContent = fmt(s.stats.best);
  $("completed").textContent = fmt(r?.completed || 0);
  $("count").textContent = fmt(s.stats.count);
  $("speed").textContent = r?.wall ? fmt(Math.round(r.queries / r.wall)) : "—";
  $("partial").textContent = (r?.partial || 0) + " scan partiel";
  $("compute").textContent = [s.gpu, s.telemetry.cpu_percent == null ? "" : "CPU processus " + fmt(s.telemetry
    .cpu_percent) + " %", s.telemetry.device_gpu_percent == null ? "" : "GPU système " + fmt(s.telemetry
    .device_gpu_percent) + " %"].filter(Boolean).join(" · ");
  $("memory").textContent = s.memory ? "RAM processus " + fmt(Math.round(s.memory / 1048576)) + " Mio" : "";
  $("time").textContent = r ? "Session " + fmt(r.elapsed) + " s · tuiles " + fmt(Number(r.wall.toFixed(2))) +
    " s · CPU " + fmt(Number(r.cpu.toFixed(2))) + " s" : "";
  $("progress").textContent = s.live.seed ? 'Seed ' + s.live.seed + " · pas " + s.live.stride + " · " + s.live.tiles +
    "/" + s.live.total + " tuiles" : "";
  $("queue").textContent = s.job.state === "running" ? "1 vérification en cours" : "0 vérification en attente";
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
    $("mapbadge").textContent = "Aucune carte sélectionnée";
    $("legendBiome").textContent = "Biome ciblé";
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
    const tr = document.createElement("tr");
    if (r.id === selected?.id) tr.className = "selected";
    const g = r.geometry;
    for (const [i, t] of [r.seed, fmt(exact ? r.exact_area : r.area), g.point.join(" / "), statusNames[r.status], (
          exact ? r.evidence.geometry.clipped : g.clipped) ? "Cercle atteint" : g.partial && !exact ? "Tuile ouverte" :
        "Intérieur"
      ].entries()) {
      const td = document.createElement("td");
      if (i === 0) {
        const b = document.createElement("button");
        b.textContent = t;
        b.onclick = guard(() => select(r));
        td.append(b);
      } else td.textContent = t;
      tr.append(td);
    }
    body.append(tr);
  }
  $("empty").hidden = !!list.length;
  $("empty").textContent = exact ? "Aucune surface entièrement vérifiée." : "Aucune zone enregistrée pour ce biome.";
  return list;
}
for (const [key, value] of [
    ["est", false],
    ["exact", true]
  ]) $(key).onclick = () => {
  exact = value;
  $("est").setAttribute("aria-pressed", !exact);
  $("exact").setAttribute("aria-pressed", exact);
  syncSelection().catch(e => message(e.message));
};
$("sort").onchange = renderRows;
async function select(r) {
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
    ["Mesure", description(r.config)],
    ["Estimation", fmt(r.area) + " blocs² · " + fmt(r.area / 1e6) + " km²"],
    ["Statut", statusNames[r.status]],
    ["Point représentatif", g.point.join(" / ")],
    ["Emprise des points", g.bbox.join(" / ")],
    ["Centre du balayage X / Z", [r.sx, r.sz].join(" / ")],
    ["Spawn Overworld X / Y / Z", e?.spawn?.join(" / ") || "À vérifier"],
    ["Résolution", g.stride + " blocs · " + fmt(g.cells) + " points du biome"],
    ["Surface exacte", r.exact_area == null ? "Indéterminée" : fmt(r.exact_area) + " blocs²"],
    ["Limite de zone", g.clipped ? "Cercle atteint" : g.partial ? "Raffinement ouvert" :
    "Contour observé à ce pas"],
    ["Vérification", e ? e.queries + " colonnes · " + e.heightmap : "En attente"],
    ["Enregistrement", r.created + " UTC"],
    ["Générateur", "Cubiomes " + state.engine.slice(0, 8)]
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
  const m = await get("/api/record/" + r.id + "/map");
  if (selected?.id !== r.id) return;
  for (const p of m.passes) {
    const box = document.createElement("div"),
      dt = document.createElement("dt"),
      dd = document.createElement("dd");
    dt.textContent = "Couverture · pas " + p.stride;
    dd.textContent = fmt(p.sampled) + " / " + fmt(p.eligible) + " points · " + fmt(p.skipped) + " omis";
    box.append(dt, dd);
    $("facts").append(box);
  }
  map = {
    ...m,
    id: r.id,
    keyset: new Set(m.keys.map(p => p.join(","))),
    cache: new Map(),
    samples: []
  };
  fit(false);
  $("tp").disabled = false;
  $("mapbadge").textContent = "Seed " + r.seed;
  $("stride").textContent = "1 point / " + m.stride + " blocs";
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
  message("Seed copiée");
});
$("tp").onclick = guard(async () => {
  await navigator.clipboard.writeText(selected.evidence?.tp || map.tp);
  if (selected.config.y != null) message("Commande copiée · passe en mode spectateur pour visiter cette coupe.");
  else message(selected.evidence ? "Commande copiée" : "Commande copiée · altitude à confirmer en jeu");
});
$("delete").onclick = guard(async () => {
  if (confirm("Supprimer cette mesure et son export local ?")) {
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
    if (!r.ok) throw Error("Tuile indisponible");
    const buf = new Uint8Array(await r.arrayBuffer());
    const t = document.createElement("canvas");
    t.width = t.height = m.tile;
    const c = t.getContext("2d"),
      im = c.createImageData(m.tile, m.tile);
    for (let i = 0; i < buf.length; i++) {
      if (!buf[i]) continue;
      im.data.set(buf[i] === 2 ? [227, 172, 87, 255] : [70, 91, 67, 255], i * 4);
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
  ctx.fillStyle = "#151c17";
  ctx.fillRect(0, 0, w, h);
  ctx.strokeStyle = "#263026";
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
  if (!map) {
    ctx.fillStyle = "#a5b0a2";
    ctx.textAlign = "center";
    ctx.font = "14px Segoe UI";
    ctx.fillText("En attente du premier résultat.", w / 2, h / 2);
    ctx.textAlign = "left";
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
        ctx.fillStyle = v === 2 ? "#e2af62" : "#526e52";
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
  const centerLabel = map.dimension === "minecraft:overworld" ? (map.realSpawn ? "Spawn vanilla" : "Spawn estimé") : "Centre de recherche";
  ctx.fillText(centerLabel, x(sx) + 7, z(sz));
  for (const [px, , pz, biome] of map.samples) {
    ctx.fillStyle = biome === map.biome ? "#9bdbdc" : "#487f85";
    const dot = Math.max(1, cam.scale * .7);
    ctx.fillRect(x(px) - dot / 2, z(pz) - dot / 2, dot, dot);
  }
  const [ax, az] = map.geometry.point;
  ctx.strokeStyle = "#fff4d7";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.arc(x(ax), z(az), 6, 0, Math.PI * 2);
  ctx.stroke();
  const unit = 2 ** Math.floor(Math.log2(85 / cam.scale));
  ctx.fillStyle = "#e5e9d8";
  ctx.fillRect(17, h - 19, unit * cam.scale, 2);
  ctx.fillText(fmt(unit) + " blocs", 17, h - 25);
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
  if (!map) return message("Sélectionne un résultat.");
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
  await refresh();
  const events = new EventSource("/api/events");
  events.onmessage = e => {
    const s = JSON.parse(e.data);
    $("link").textContent = "Moteur connecté";
    update(s);
  };
  events.onerror = () => {
    $("link").textContent = "Reconnexion…";
  };
}
connect().catch(e => message(e.message));
