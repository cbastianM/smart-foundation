// Vista 3D del modelo: terreno y estratos, apoyos, zapatas, cargas y nivel freático.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { emit, on, store } from "./store.js";
import { bulbBottom, computeBulbs, stressIncrement } from "./bulb.js";
import { initLabels, placeLabels, setMarkers } from "./labels.js";

// Colores muy distintos entre sí para reconocer cada tipo de suelo de un vistazo.
// Tonos tierra, bien diferenciados entre sí. Sin azules: el azul se confunde con el nivel freático.
export const SOIL_COLORS = { Arena: 0xe3c58a, Arcilla: 0xb5532f, Limo: 0x7f7a3a, Grava: 0xcfcac0, Roca: 0x8a5e3c, otro: 0x7a5c8a };
const FOOTING_DEFAULT = 1.5;
const ACCENT = 0x4fa3e0;
// Asentamiento: factor de exageración visual del desplazamiento vertical (1 mm → 0.1 m con ×100).
// Las etiquetas muestran el valor real en mm; solo el dibujo se exagera.
const SETTLE_EXAGGERATION = 100;
// Límite de asentamiento por norma: el plano se dibuja a este valor (mm).
const SETTLE_LIMIT_MM = 25;

let three = null;
let onPick = () => {};

export function setPickHandler(fn) {
  onPick = fn;
}

export function initScene(host) {
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  host.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x111418);
  scene.add(new THREE.AmbientLight(0xffffff, 0.8));
  const sun = new THREE.DirectionalLight(0xffffff, 0.8);
  sun.position.set(12, 25, 18);
  scene.add(sun);

  const persp = new THREE.PerspectiveCamera(40, 1, 0.1, 500);
  const ortho = new THREE.OrthographicCamera(-10, 10, 10, -10, -300, 300);
  const controls = new OrbitControls(persp, renderer.domElement);
  controls.enableDamping = true;
  const group = name => { const g = new THREE.Group(); g.name = name; scene.add(g); return g; };
  three = {
    renderer, scene, persp, ortho, controls, camera: persp, raycaster: new THREE.Raycaster(), bounds: null,
    supports: group("supports"), footings: group("footings"), soil: group("soil"), loads: group("loads"), water: group("water"), heat: group("heat")
  };

  let downAt = null;
  renderer.domElement.addEventListener("pointerdown", e => { downAt = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener("pointerup", e => {
    if (downAt && Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) < 4) pick(e);
    downAt = null;
  });
  new ResizeObserver(() => {
    renderer.setSize(host.clientWidth, host.clientHeight, false);
    renderer.domElement.style.width = "100%";
    renderer.domElement.style.height = "100%";
    fitCameras();
  }).observe(host);
  initLabels(host);
  const point = new THREE.Vector3();
  // Posición en píxeles de un punto de la escena, para colocar sobre él su etiqueta.
  const project = position => {
    point.fromArray(position).project(three.camera);
    if (point.z > 1) return null;
    return [(point.x + 1) / 2 * host.clientWidth, (1 - point.y) / 2 * host.clientHeight];
  };
  const loop = () => {
    controls.update();
    renderer.render(scene, three.camera);
    placeLabels(project, three.heat.visible);
    requestAnimationFrame(loop);
  };
  loop();

  on("model", rebuild);
  on("geometry", rebuild);
  on("results", rebuild);
  on("selection", rebuild);
}

// Las zapatas calculadas siguen el mismo orden que los apoyos aplicados.
// La profundidad (Df) es la del modelo actual, no la del último cálculo: así se ve al instante.
function footingSize(index) {
  const f = store.results.capacity?.footings?.[index];
  const df = Number(store.soil.Df) > 0 ? Number(store.soil.Df) : 1.5;
  return f ? { B: Number(f.B), L: Number(f.L), Df: df } : { B: FOOTING_DEFAULT, L: FOOTING_DEFAULT, Df: df };
}

// Color de cada zapata según el estado del análisis que se muestra en el panel de resultados.
const STATUS_COLOR = { ok: 0x3e9e6a, warn: 0xe0a030, fail: 0xd64545 };
// Mismos colores en CSS para las etiquetas.
// Fondos con contraste suficiente para el texto: blanco sobre verde y rojo oscuros, oscuro sobre ámbar.
const STATUS_CSS = { ok: "#1f7a4d", warn: "#f2b233", fail: "#b3261e" };
// Color único de las zapatas en todas las vistas: el estado se muestra en la etiqueta, no en la zapata.
const FOOTING_COLOR = ACCENT;
function footingStatuses() {
  const capacity = store.results.capacity?.footings || [];
  let list = null;
  if (store.resultView === "settlement") list = store.results.settlement[store.sub.settlement]?.results;
  else if (store.resultView === "group") list = store.results.group[store.sub.group]?.results;
  return capacity.map(f => list?.find(r => r.node_id === f.node_id)?.status || f.status);
}

// ── Bulbos de presiones (método de la app original, ver bulb.js) ──
// Un color por zapata y la zona de interferencia en amarillo.
// Sin el azul de la zapata y del nivel freático.
const BULB_COLORS = [0xff7f0e, 0x2ecc71, 0xa970e0, 0xe0485a, 0xff8fd0, 0x2ec4c4, 0xbcbd22, 0xc08060, 0xb8c0c8, 0x7d8cff];
const OVERLAP_COLOR = 0xffe600;
let bulbCache = { key: "", data: null };

// Superficie de bulb.js (x, y, profundidad) en coordenadas de la escena (x, -profundidad, -y).
function bulbMesh(surface, color, opacity) {
  const { positions, normals, indices } = surface;
  const pos = new Float32Array(positions.length), nor = new Float32Array(normals.length);
  for (let i = 0; i < positions.length; i += 3) {
    pos[i] = positions[i]; pos[i + 1] = -positions[i + 2]; pos[i + 2] = -positions[i + 1];
    nor[i] = normals[i]; nor[i + 1] = -normals[i + 2]; nor[i + 2] = -normals[i + 1];
  }
  // Triángulos orientados según la normal, para que la iluminación sea uniforme.
  const idx = indices.slice();
  const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3(), n = new THREE.Vector3();
  for (let i = 0; i < idx.length; i += 3) {
    a.fromArray(pos, idx[i] * 3); b.fromArray(pos, idx[i + 1] * 3); c.fromArray(pos, idx[i + 2] * 3);
    n.fromArray(nor, idx[i] * 3);
    if (b.sub(a).cross(c.sub(a)).dot(n) < 0) [idx[i + 1], idx[i + 2]] = [idx[i + 2], idx[i + 1]];
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setAttribute("normal", new THREE.BufferAttribute(nor, 3));
  geo.setIndex(idx);
  const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color, transparent: true, opacity, roughness: 0.6, side: THREE.DoubleSide, depthWrite: false, emissive: color, emissiveIntensity: 0.18 }));
  mesh.renderOrder = 2;
  return mesh;
}

// La zapata se dibuja de Df a Df + 0.6 m: la profundidad real es la de la escena menos esto.
const DRAWN_OFFSET = 0.6;
const cssColor = hex => "#" + hex.toString(16).padStart(6, "0");
const kPa = value => `${value.toFixed(1)} kPa`;

// Etiquetas de esfuerzo: una por bulbo (valor de su superficie) y un punto por cada solape.
// footings lleva q (presión aplicada), name y Df, además de la geometría usada en computeBulbs.
function stressMarkers(footings, points, { threshold, zMax }) {
  // Δσv que cada zapata produce en un punto (x, y, profundidad dibujada).
  const at = (x, y, depth) => footings.map(f => stressIncrement(f.B, f.L, f.q, x - f.x, y - f.y, depth - f.base));
  const sum = values => values.reduce((a, b) => a + b, 0);
  const percent = Math.round(threshold * 1000) / 10;

  const bulbTags = footings.map((f, i) => {
    const z = bulbBottom(f, threshold, zMax);
    const values = at(f.x, f.y, f.base + z);
    return {
      key: `bulb:${f.name}`,
      position: [f.x, -(f.base + z), -f.y],
      color: cssColor(BULB_COLORS[i % BULB_COLORS.length]),
      text: `${f.name} · ${kPa(f.q * threshold)}`,
      title: `Bulb of ${f.name}`,
      rows: [
        ["Applied pressure q", kPa(f.q)],
        [`Bulb surface (${percent}% of q)`, kPa(f.q * threshold)],
        ["Bottom, below ground", `${(f.Df + z).toFixed(2)} m`],
        ["At the bottom, own Δσv", kPa(values[i])],
        ["With the other footings", kPa(sum(values)), true],
      ],
    };
  });

  const overlapTags = points.map(({ pair, x, y, depth }) => {
    const values = at(x, y, depth);
    const total = sum(values);
    const [i, j] = pair;
    const larger = values[i] >= values[j] ? i : j;
    const rest = total - values[i] - values[j];
    const rows = pair.map(k => [`Δσv from ${footings[k].name}`, `${kPa(values[k])} (${(values[k] / footings[k].q * 100).toFixed(1)}% q)`]);
    if (rest >= 0.05) rows.push(["From other footings", kPa(rest)]);
    rows.push(
      ["Combined Δσv", kPa(total), true],
      [`Above ${footings[larger].name} alone`, `+${((total / values[larger] - 1) * 100).toFixed(0)}%`],
      ["Depth below ground", `${(depth - DRAWN_OFFSET).toFixed(2)} m`],
      ["Plan position", `X ${x.toFixed(2)} · Y ${y.toFixed(2)} m`],
    );
    return {
      key: `overlap:${footings[i].name}|${footings[j].name}`,
      position: [x, -depth, -y],
      color: cssColor(OVERLAP_COLOR),
      text: kPa(total),
      title: `Overlap ${footings[i].name} / ${footings[j].name}`,
      rows,
    };
  });
  return [...bulbTags, ...overlapTags];
}

function addBulbs(t) {
  const r = store.results.bulb;
  const results = store.results.capacity?.footings || [];
  if (store.resultView !== "bulb" || !r || !results.length) { setMarkers([]); return; }
  const Df = Number(store.soil.Df) > 0 ? Number(store.soil.Df) : 1.5;
  // La caja de la zapata va de Df a Df + 0.6 m en la escena: el bulbo nace en su base.
  const footings = results.map(f => ({
    x: Number(f.x), y: Number(f.y), B: Number(f.B), L: Number(f.L),
    base: (Number(f.Df) > 0 ? Number(f.Df) : Df) + DRAWN_OFFSET,
  }));
  const options = { threshold: Number(r.threshold) || 0.1, zMax: Number(r.z_max) || 8 };
  const key = JSON.stringify([footings, options]);
  if (bulbCache.key !== key) bulbCache = { key, data: computeBulbs(footings, options) };
  const { bulbs, overlap, points } = bulbCache.data;
  bulbs.forEach((surface, i) => {
    if (surface.indices.length) t.heat.add(bulbMesh(surface, BULB_COLORS[i % BULB_COLORS.length], 0.32));
  });
  if (overlap) t.heat.add(bulbMesh(overlap, OVERLAP_COLOR, 0.55));
  // La misma presión que usa el cálculo del servidor (100 kPa si la zapata no la tiene).
  const loaded = footings.map((f, i) => ({
    ...f,
    q: Number(results[i].q_act) > 0 ? Number(results[i].q_act) : 100,
    name: results[i].name,
    Df: f.base - DRAWN_OFFSET,
  }));
  setMarkers(stressMarkers(loaded, points, options));
}

// Etiqueta en la vista: qué análisis se está mostrando en el modelo 3D.
const ANALYSIS_NAMES = { capacity: "Bearing capacity", settlement: "Settlement", group: "Group settlement", bulb: "Pressure bulb", differential: "Differential settlement" };
// Etiqueta de texto (p. ej. "65%") que siempre mira a la cámara.
// El ancho se ajusta al texto para que nada quede cortado.
function usageLabel(text, status) {
  const font = "bold 26px sans-serif";
  const probe = document.createElement("canvas").getContext("2d");
  probe.font = font;
  const w = Math.ceil(probe.measureText(text).width) + 20;
  const canvas = document.createElement("canvas");
  canvas.width = w; canvas.height = 48;
  const g = canvas.getContext("2d");
  g.fillStyle = STATUS_CSS[status] ?? "rgba(17,20,24,0.85)";
  g.fillRect(0, 0, w, 48);
  // Sobre el ámbar (warn) el texto va oscuro para que se lea; sobre verde y rojo, blanco.
  g.fillStyle = status === "warn" ? "#1a1d22" : "#ffffff";
  g.font = font;
  g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(text, w / 2, 26);
  // sRGB: sin esto el fondo y el texto se ven lavados y los colores de estado no se distinguen.
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false }));
  sprite.scale.set(0.6 * w / 48, 0.6, 1);
  sprite.renderOrder = 5;
  return sprite;
}

// ¿Hay resultados para la vista de resultados activa?
function activeResultExists() {
  const v = store.resultView;
  return !!{
    capacity: store.results.capacity,
    settlement: store.results.settlement[store.sub.settlement],
    group: store.results.group[store.sub.group],
    bulb: store.results.bulb,
    differential: store.results.differential[store.sub.differential],
  }[v];
}
function setBadge() {
  const el = document.getElementById("analysis-badge");
  if (!el) return;
  const v = store.resultView;
  const has = activeResultExists();
  el.hidden = !has || !ANALYSIS_NAMES[v];
  if (el.hidden) return;
  const mode = (v === "settlement" || v === "group") ? (store.sub[v] === "consolidation" ? " · consolidation" : " · elastic") : "";
  let exag = (v === "settlement" || v === "group") ? ` · visual ×${SETTLE_EXAGGERATION}` : "";
  if (v === "bulb") {
    const pct = Math.round((Number(store.results.bulb.threshold) || 0.1) * 1000) / 10;
    exag = ` · surface Δσ = ${pct}% of q${(store.results.capacity?.footings || []).length > 1 ? " · yellow: overlap" : ""}`;
  }
  el.textContent = `${ANALYSIS_NAMES[v]}${mode}${exag}`;
}

// Asentamiento (mm) de cada zapata calculada, para el análisis que se muestra (asentamiento o grupo). NaN si no aplica.
function settlementByFooting() {
  const cap = store.results.capacity?.footings || [];
  let list = null;
  if (store.resultView === "settlement") list = store.results.settlement[store.sub.settlement]?.results;
  else if (store.resultView === "group") list = store.results.group[store.sub.group]?.results;
  if (!list) return cap.map(() => NaN);
  return cap.map(f => {
    const item = list.find(r => r.node_id === f.node_id);
    return Number(item?.settlement_mm ?? item?.total_mm);
  });
}

function clear(group) {
  while (group.children.length) {
    const child = group.children.pop();
    child.geometry?.dispose?.();
    child.material?.dispose?.();
  }
}

// Caja de una zapata y su etiqueta. opts: use (fracción de uso, para el % de la etiqueta),
// solved (con resultados), status (ok | warn | fail: color de fondo de la etiqueta),
// sink (hundimiento visual en m), label (texto fijo en vez del % de uso).
function drawFootingBox(t, x, y, size, opts = {}) {
  const { use = NaN, solved = false, status = null, sink = 0, label = null } = opts;
  const df = Math.max(0.01, size.Df);
  const footingColor = FOOTING_COLOR;
  const yc = -df - 0.3 - sink;
  const footing = new THREE.Mesh(
    new THREE.BoxGeometry(size.B, 0.6, size.L),
    new THREE.MeshStandardMaterial({ color: footingColor, transparent: !solved, opacity: solved ? 1 : 0.6, roughness: 0.7, depthWrite: solved })
  );
  footing.renderOrder = solved ? 0 : 2;
  footing.position.set(x, yc, -y);
  t.footings.add(footing);
  const text = label ?? (Number.isFinite(use) ? `${Math.round(use * 100)}%` : null);
  if (text) {
    const sprite = usageLabel(text, solved ? status : null);
    sprite.position.set(x + size.B / 2 + 0.6, yc, -y);
    t.footings.add(sprite);
  }
}

export function rebuild() {
  if (!three) return;
  const t = three;
  for (const g of [t.supports, t.footings, t.soil, t.loads, t.water, t.heat]) clear(g);
  const pts = store.points;
  // Límites simétricos respecto al centro de los apoyos: el modelo queda centrado en la escena.
  const span = (vals) => {
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const c = (lo + hi) / 2;
    const h = Math.max((hi - lo) / 2, 2) + 3;
    return [c - h, c + h];
  };
  const [minX, maxX] = span(pts.map(p => p.x));
  const [minY, maxY] = span(pts.map(p => p.y));
  // La escena cubre hasta el fondo de los estratos y hasta las zapatas (Df).
  const depth = Math.max(8, Number(store.soil.Df) + 2 || 0, ...store.layers.map(l => Number(l.z_bot) || 0)) + 1;
  t.bounds = { cx: (minX + maxX) / 2, cz: -(minY + maxY) / 2, width: maxX - minX, height: maxY - minY, depth };

  // Profundidad de desplante de cada zapata: la del propio resultado (puede diferir del Df global).
  const Df = Number(store.soil.Df) > 0 ? Number(store.soil.Df) : 1.5;
  const capFts = store.results.capacity?.footings || [];
  const dfOf = f => (Number(f?.Df) > 0 ? Number(f.Df) : Df);
  // Con Df distintos, el suelo se retira hasta la base de la zapata más somera.
  const baseLevel = (capFts.length ? Math.min(...capFts.map(dfOf)) : Df) + 0.6;

  // Estratos: cajas translúcidas bajo la superficie (y = 0).
  // La parte bajo el nivel freático se dibuja más oscura: ahí el peso unitario es el sumergido.
  const water = Number(store.soil.Nf) < 9999 ? Number(store.soil.Nf) : null;
  const addSoilBox = (top, bottom, color) => {
    const geo = new THREE.BoxGeometry(maxX - minX, bottom - top, maxY - minY);
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color, transparent: true, opacity: 0.4, roughness: 0.95, depthWrite: false }));
    mesh.renderOrder = 1;
    mesh.position.set(t.bounds.cx, -(top + bottom) / 2, t.bounds.cz);
    t.soil.add(mesh);
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo), new THREE.LineBasicMaterial({ color: 0x0a0c0f, transparent: true, opacity: 0.45, depthWrite: false }));
    edges.renderOrder = 1;
    edges.position.copy(mesh.position);
    t.soil.add(edges);
  };
  // Con resultados las capas se dibujan igual que en el modelo, pero solo bajo la base de las zapatas
  // (Df + 0.6 m): el suelo que queda sobre ellas se retira.
  const resultsOnly = activeResultExists();
  for (const layer of store.layers) {
    const top = resultsOnly ? Math.max(Number(layer.z_top), baseLevel) : Number(layer.z_top);
    const bottom = Number(layer.z_bot);
    if (!(bottom > top)) continue;
    const base = new THREE.Color(SOIL_COLORS[layer.soil_type] || SOIL_COLORS.otro);
    const submerged = base.clone().multiplyScalar(0.62);
    if (water === null || water >= bottom) {
      addSoilBox(top, bottom, base);
    } else if (water <= top) {
      addSoilBox(top, bottom, submerged);
    } else {
      addSoilBox(top, water, base);
      addSoilBox(water, bottom, submerged);
    }
  }
  if (Number(store.soil.Nf) < 9999) {
    // Nivel freático: se dibuja encima del suelo para verse también en planta y sección.
    const y = -Number(store.soil.Nf);
    const w = maxX - minX, d = maxY - minY;
    const plane = new THREE.Mesh(
      new THREE.PlaneGeometry(w, d),
      new THREE.MeshBasicMaterial({ color: 0x3b9ee8, transparent: true, opacity: 0.35, side: THREE.DoubleSide, depthWrite: false })
    );
    plane.rotation.x = Math.PI / 2;
    plane.position.set(t.bounds.cx, y, t.bounds.cz);
    plane.renderOrder = 3;
    t.water.add(plane);
    const outline = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.PlaneGeometry(w, d)),
      new THREE.LineBasicMaterial({ color: 0x7cc4ff, transparent: true, opacity: 0.9, depthWrite: false })
    );
    outline.rotation.x = Math.PI / 2;
    outline.position.set(t.bounds.cx, y + 0.01, t.bounds.cz);
    outline.renderOrder = 4;
    t.water.add(outline);
  }

  const solved = (store.results.capacity?.footings || []).length > 0;
  const statuses = footingStatuses();
  const capView = solved && store.resultView === "capacity";
  // Asentamiento: cada zapata se hunde verticalmente su valor × factor de exageración.
  const sett = solved ? settlementByFooting() : [];
  const showSett = sett.some(v => Number.isFinite(v));
  const sinkOf = v => (showSett && Number.isFinite(v) ? (v / 1000) * SETTLE_EXAGGERATION : 0);
  // Zapata de un apoyo: la que lo cubre (una combinada puede tener su centro lejos de él)
  // o, si ninguna lo hace, la más cercana. -1 si no hay resultados.
  const nearestIdx = (x, y) => {
    const covering = capFts.findIndex(f => Math.abs(Number(f.x) - x) <= Number(f.B) / 2 && Math.abs(Number(f.y) - y) <= Number(f.L) / 2);
    if (covering >= 0) return covering;
    let best = -1, bestD = Infinity;
    capFts.forEach((f, k) => {
      const d = (Number(f.x) - x) ** 2 + (Number(f.y) - y) ** 2;
      if (d < bestD) { bestD = d; best = k; }
    });
    return best;
  };

  pts.forEach((p, i) => {
    const selected = store.selected?.kind === "support" && store.selected.index === i;
    const color = p.disabled ? 0x6b7280 : selected ? 0xf2c14e : ACCENT;
    const pick = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.5, 16), new THREE.MeshStandardMaterial({ color }));
    pick.position.set(p.x, 0.25, -p.y);
    pick.userData.index = i;
    t.supports.add(pick);

    const size = footingSize(i);
    // Pedestal desde la superficie hasta la base de la zapata: muestra la profundidad de desplante (Df)
    // de esa zapata. Si la zapata se hunde, el pedestal se alarga con ella.
    const k = solved ? nearestIdx(p.x, p.y) : -1;
    const df = Math.max(0.01, k >= 0 ? dfOf(capFts[k]) : size.Df);
    const sinkHere = k >= 0 ? sinkOf(sett[k]) : 0;
    const plen = df + sinkHere;
    const pedestal = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, plen, 12), new THREE.MeshStandardMaterial({ color: 0xd9dde3, roughness: 0.6 }));
    pedestal.position.set(p.x, -plen / 2, -p.y);
    t.footings.add(pedestal);

    // Sin resultados, cada apoyo lleva su zapata por defecto. Con resultados, las zapatas se dibujan abajo.
    if (!solved) drawFootingBox(t, p.x, p.y, size);

    const len = Math.max(0.6, Math.min(3, 0.6 + (Number(p.Pu) || 0) / 600));
    t.loads.add(new THREE.ArrowHelper(new THREE.Vector3(0, -1, 0), new THREE.Vector3(p.x, 0.6 + len, -p.y), len, p.disabled ? 0x6b7280 : 0xf2c14e, 0.25, 0.14));
  });
  // Zapatas calculadas (individuales o combinadas): una caja por zapata en su posición.
  if (solved) {
    store.results.capacity.footings.forEach((f, k) => {
      const v = sett[k];
      drawFootingBox(t, Number(f.x), Number(f.y), { B: Number(f.B), L: Number(f.L), Df: dfOf(f) }, {
        use: capView ? Number(f.ratio) : NaN,
        solved: true,
        // Con asentamientos: verde si cumple el límite, rojo si lo supera.
        status: showSett ? (Number.isFinite(v) && v > SETTLE_LIMIT_MM ? "fail" : "ok") : statuses[k],
        sink: sinkOf(v),
        label: showSett && Number.isFinite(v) ? `${v.toFixed(1)} mm` : null,
      });
    });
  }
  // Plano límite de asentamiento (25 mm), medido desde el nivel original de las zapatas.
  // Cada zapata lleva su losa límite a su propio nivel: 25 mm bajo su desplante original.
  // Losa delgada en lugar de un plano: un plano horizontal se ve de canto en la sección y no se distingue.
  if (showSett) {
    capFts.forEach((f, k) => {
      const yLim = -(dfOf(f) + (SETTLE_LIMIT_MM / 1000) * SETTLE_EXAGGERATION);
      const limit = new THREE.Mesh(
        new THREE.BoxGeometry(Number(f.B), 0.08, Number(f.L)),
        new THREE.MeshBasicMaterial({ color: STATUS_COLOR.fail, transparent: true, opacity: 0.18, depthWrite: false })
      );
      limit.position.set(Number(f.x), yLim, -Number(f.y));
      limit.renderOrder = 3;
      t.heat.add(limit);
      if (k === 0) {
        const tag = usageLabel(`${SETTLE_LIMIT_MM} mm max`, "fail");
        tag.position.set(Number(f.x) + Number(f.B) / 2 + 0.9, yLim - 0.5, -Number(f.y));
        t.heat.add(tag);
      }
    });
  }
  addBulbs(t);
  setBadge();
  // El nivel freático se ve igual que en el modelo; en planta no se muestra.
  t.water.visible = store.view !== "plan";
  // Al reconstruir se mantiene la vista activa: en planta no se muestran suelo ni mapas de calor.
  t.soil.visible = store.view !== "plan";
  t.heat.visible = store.view !== "plan";
  // Al agregar, borrar o abrir apoyos se reencuadra la cámara; al editar valores no se mueve.
  if (t.supportCount !== pts.length) { t.supportCount = pts.length; t.placed = false; }
  fitCameras();
}

// Ajusta el encuadre al tamaño del modelo, sin mover la cámara: solo cambia el tamaño visible.
function fitCameras() {
  const t = three;
  if (!t?.bounds) return;
  const b = t.bounds;
  const half = Math.max(b.width, b.height, 14) / 2 + 2;
  const aspect = t.renderer.domElement.clientWidth / Math.max(1, t.renderer.domElement.clientHeight);
  t.ortho.left = -half * aspect; t.ortho.right = half * aspect; t.ortho.top = half; t.ortho.bottom = -half;
  t.ortho.updateProjectionMatrix();
  t.persp.aspect = aspect;
  t.persp.updateProjectionMatrix();
  if (!t.placed) setView(store.view);
}

// Coloca la cámara de la vista indicada. Solo se llama al cambiar de vista, nunca al editar el modelo.
export function setView(view) {
  const t = three;
  if (!t?.bounds) return;
  store.view = view;
  const b = t.bounds;
  t.placed = true;
  t.controls.enabled = view === "3d";
  // El nivel freático se muestra en 3D y en sección; en planta no hace falta.
  t.water.visible = view !== "plan";
  // En planta se retira el suelo y los mapas de calor para ver las zapatas desde arriba.
  t.soil.visible = view !== "plan";
  t.heat.visible = view !== "plan";
  if (view === "3d") {
    t.camera = t.persp;
    const d = Math.max(b.width, b.height, b.depth) * 1.1 + 4;
    t.persp.position.set(b.cx + d, d * 0.7, b.cz + d);
    t.controls.target.set(b.cx, -b.depth / 3, b.cz);
    t.persp.up.set(0, 1, 0);
    t.controls.update();
  } else if (view === "plan") {
    t.camera = t.ortho;
    t.ortho.up.set(0, 0, -1);
    t.ortho.position.set(b.cx, 60, b.cz);
    t.ortho.lookAt(b.cx, 0, b.cz);
  } else {
    // Sección: el centro vertical queda fijo en la superficie y en la zona de zapatas,
    // así el modelo baja al aumentar Df en lugar de moverse la cámara.
    t.camera = t.ortho;
    t.ortho.up.set(0, 1, 0);
    const y = -2;
    t.ortho.position.set(b.cx, y, b.cz + 60);
    t.ortho.lookAt(b.cx, y, b.cz);
  }
  emit("view");
}

function pick(event) {
  const t = three;
  const rect = t.renderer.domElement.getBoundingClientRect();
  const ndc = new THREE.Vector2(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1);
  t.raycaster.setFromCamera(ndc, t.camera);
  const hit = t.raycaster.intersectObjects(t.supports.children, false)[0];
  if (hit) return onPick({ kind: "support", index: hit.object.userData.index });
}
