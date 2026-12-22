// Interfaz: barra superior, panel del modelo (hojas editables), resultados, pestañas de vista y barra de estado.
import { SOIL_COLORS, setPickHandler, setView } from "./scene.js";
import { addLayer, addSupport, addSupportNext, deleteLayer, deleteSelected, footingName, renameSupport, supportName } from "./model.js";
import { combineFootings, runAll, runBulb, runCapacity, runDifferential, runGroup, runSettlement, separateFootings, setNodeDf } from "./analysis.js";
import { emit, on, say, store } from "./store.js";
import { exportDxf, exportExcel, exportRevit, newProject, openProjectFile, saveProject } from "./file.js";
import { activateTab, closeTab, initViewTabs } from "./views.js";

const $ = id => document.getElementById(id);
const esc = v => String(v ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (v, d = 2) => (Number.isFinite(Number(v)) ? Number(v).toFixed(d) : "–");

// El valor que usa el servidor está en español; en pantalla se muestra en inglés.
const SOIL_TYPES = [["Arena", "Sand"], ["Arcilla", "Clay"], ["Limo", "Silt"], ["Grava", "Gravel"], ["Roca", "Rock"], ["otro", "Other"]];
const TEXT_KEYS = ["name", "soil_type"];
const swatchColor = type => "#" + (SOIL_COLORS[type] ?? SOIL_COLORS.otro).toString(16).padStart(6, "0");
const itemsOf = kind => (kind === "support" ? store.points : store.layers);
const tabKind = () => (store.treeList === "layers" ? "layer" : "support");

// ---------- Selección ----------

export function select(selection) {
  store.selected = selection;
  emit("selection");
}

// Índice seleccionado de la pestaña activa, o -1.
function selectedIndex() {
  const sel = store.selected;
  return sel?.kind === tabKind() && itemsOf(sel.kind)[sel.index] ? sel.index : -1;
}

function selectRow(kind, index) {
  if (store.selected?.kind === kind && store.selected.index === index) return;
  select({ kind, index });
}

// ---------- Acciones ----------

const ACTIONS = {
  "delete-selected": () => (tabKind() === "layer" ? deleteLayer() : deleteSelected()),
  "add-item": () => (tabKind() === "layer" ? addLayer() : addSupportNext()),
  "fit-view": () => setView(store.view),
  "run-all": () => { if (!store.pending) runAll(); },
  "new-project": newProject,
  "save-project": saveProject,
  "export-excel": exportExcel,
  "export-dxf": exportDxf,
  "export-revit": exportRevit
};

function bindToolbar() {
  document.querySelectorAll("[data-action]").forEach(button => button.addEventListener("click", () => ACTIONS[button.dataset.action]?.()));
  document.querySelectorAll("[data-view]").forEach(button => button.addEventListener("click", () => setView(button.dataset.view)));
  document.querySelectorAll("[data-result]").forEach(button => button.addEventListener("click", () => {
    store.resultView = button.dataset.result;
    renderResults();
    renderRibbon();
    emit("results"); // la 3D muestra el estado del análisis elegido
  }));
  document.querySelectorAll("[data-list]").forEach(button => button.addEventListener("click", () => showList(button.dataset.list)));
  $("file-open").addEventListener("change", async event => {
    await openProjectFile(event.target.files?.[0]);
    event.target.value = "";
  });
}

export function renderRibbon() {
  document.querySelectorAll("[data-view]").forEach(b => b.classList.toggle("active", b.dataset.view === store.view));
  document.querySelectorAll("[data-result]").forEach(b => b.classList.toggle("active", b.dataset.result === store.resultView));
  $("dirty").hidden = !store.dirty;
}

// ---------- Panel del modelo ----------

function renderCounts() {
  $("count-supports").textContent = store.points.length;
  $("count-layers").textContent = store.layers.length;
}

function renderToolbar() {
  const layers = tabKind() === "layer";
  document.querySelectorAll("[data-list]").forEach(b => b.classList.toggle("active", b.dataset.list === store.treeList));
  $("add-item").textContent = layers ? "+ Soil layer" : "+ Support";
  $("delete-item").textContent = layers ? "Delete layer" : "Delete support";
  $("delete-item").disabled = selectedIndex() < 0 || itemsOf(tabKind()).length < 2;
}

function showList(list) {
  store.treeList = list;
  // La selección pertenece a una sola pestaña; en capas siempre hay una activa para ver sus parámetros.
  if (store.selected && store.selected.kind !== tabKind()) store.selected = null;
  if (tabKind() === "layer" && !store.selected && store.layers.length) store.selected = { kind: "layer", index: 0 };
  renderProps();
  emit("selection");
}

// Celda editable de una hoja.
function cell(kind, index, key, value, label) {
  const type = TEXT_KEYS.includes(key) ? "text" : "number";
  return `<input class="cell" type="${type}"${type === "number" ? ' step="any"' : ""} data-kind="${kind}" data-idx="${index}" data-key="${key}" value="${esc(value)}" aria-label="${esc(label)}">`;
}

function supportSheet() {
  const rows = store.points.map((p, i) => `
    <tr data-row="support:${i}">
      <th scope="row" class="rowname"><input class="cell" type="text" maxlength="20" placeholder="auto" data-kind="support" data-idx="${i}" data-key="name" value="${esc(p.name ?? p.label ?? "")}" aria-label="Name of support ${i + 1}"></th>
      <td>${cell("support", i, "x", p.x, `${supportName(i)} X`)}</td>
      <td>${cell("support", i, "y", p.y, `${supportName(i)} Y`)}</td>
      <td>${cell("support", i, "Pu", p.Pu, `${supportName(i)} load`)}</td>
    </tr>`).join("");
  return `<table class="sheet">
    <colgroup><col style="width:28%"><col style="width:22%"><col style="width:22%"><col style="width:28%"></colgroup>
    <thead><tr><th title="Name of the support and its footing">Name</th><th class="num">X (m)</th><th class="num">Y (m)</th><th class="num">P (kN)</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function layerSheet() {
  const rows = store.layers.map((l, i) => {
    const options = SOIL_TYPES.map(([v, label]) => `<option value="${v}" ${v === l.soil_type ? "selected" : ""}>${label}</option>`).join("");
    return `
    <tr data-row="layer:${i}">
      <td><div class="named"><span class="swatch" style="background:${swatchColor(l.soil_type)}"></span>${cell("layer", i, "name", l.name, "Layer name")}</div></td>
      <td>${cell("layer", i, "z_top", l.z_top, "Top depth")}</td>
      <td>${cell("layer", i, "z_bot", l.z_bot, "Bottom depth")}</td>
      <td><select class="cell" data-kind="layer" data-idx="${i}" data-key="soil_type" aria-label="Soil type">${options}</select></td>
    </tr>`;
  }).join("");
  return `<table class="sheet">
    <colgroup><col style="width:24%"><col style="width:22%"><col style="width:22%"><col style="width:32%"></colgroup>
    <thead><tr><th>Layer</th><th class="num">Top (m)</th><th class="num">Bot (m)</th><th>Type</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

// Parámetros de la capa seleccionada: una fila por parámetro, con etiqueta y valor.
function layerDetail() {
  const i = selectedIndex();
  const l = store.layers[i];
  if (!l) return "";
  const group = (title, fields) => {
    const rows = fields.map(([key, label]) =>
      `<tr><th class="label">${label}</th><td>${cell("layer", i, key, l[key], label)}</td></tr>`);
    return `<h5>${title}</h5><table class="sheet"><colgroup><col style="width:56%"><col style="width:44%"></colgroup><tbody>${rows.join("")}</tbody></table>`;
  };
  return `<div class="card">
    <h4><span class="swatch" id="detail-swatch" style="background:${swatchColor(l.soil_type)}"></span><span id="detail-title">Layer ${esc(l.name)}</span></h4>
    ${group("Strength", [["gamma", "γ (kN/m³)"], ["gamma_sat", "γsat (kN/m³)"], ["phi", "φ′ (°)"], ["c", "c′ (kPa)"]])}
    ${group("Deformation", [["E", "E (kPa)"], ["nu", "ν"], ["Cc", "Cc"], ["Cs", "Cs"], ["e0", "e₀"], ["OCR_val", "OCR"]])}
  </div>`;
}

// Con Global Df desmarcada: el Df de la zapata del apoyo seleccionado.
function footingDetail() {
  const i = selectedIndex();
  const p = store.points[i];
  if (store.dfGlobal || !p?.id) return "";
  const value = p.own_Df ?? store.soil.Df;
  return `<div class="card">
    <h4>Footing ${esc(supportName(i))}</h4>
    <label>Footing ${esc(supportName(i))} Df (m)<input data-indiv-df="${esc(p.id)}" type="number" step="0.05" min="0.05" value="${fmt(value)}"></label>
  </div>`;
}

const itemDetail = () => (tabKind() === "layer" ? layerDetail() : footingDetail());

// Df y nivel freático. La casilla del nivel freático desmarcada oculta su campo y no lo dibuja.
function soilBlock() {
  const hasWater = Number(store.soil.Nf) < 9999;
  return `<div class="card soil">
    <h4>Soil and water</h4>
    <div class="grid2">${store.dfGlobal ? `<label>Df (m)<input data-soil="Df" type="number" step="0.01" value="${store.soil.Df}"></label>` : ""}${hasWater ? `<label>Water table (m)<input data-soil="Nf" type="number" step="0.01" value="${store.soil.Nf}"></label>` : ""}</div>
    <label class="check"><input id="df-global" type="checkbox" ${store.dfGlobal ? "checked" : ""}> Global Df</label>
    <label class="check"><input id="wt-on" type="checkbox" ${hasWater ? "checked" : ""}> Groundwater table present</label>
  </div>`;
}

// Redibuja el panel completo (cambió el modelo o la pestaña). La posición del desplazamiento se conserva.
export function renderProps() {
  const box = $("props");
  const scroll = box.scrollTop;
  box.innerHTML = `${tabKind() === "layer" ? layerSheet() : supportSheet()}<div id="item-detail">${itemDetail()}</div>${soilBlock()}`;
  box.scrollTop = scroll;
  markRows();
  markInvalid();
  renderToolbar();
}

// Solo cambió la selección o los resultados: no se reconstruye la hoja, para no perder el cursor.
function refreshSelection() {
  const detail = $("item-detail");
  if (detail && !detail.contains(document.activeElement)) detail.innerHTML = itemDetail();
  markRows();
  markInvalid();
  renderToolbar();
}

function markRows() {
  const current = `${tabKind()}:${selectedIndex()}`;
  $("props").querySelectorAll("tr[data-row]").forEach(row => row.classList.toggle("sel", row.dataset.row === current));
}

// Marca en rojo los valores que el cálculo rechazaría.
function markInvalid() {
  const positions = store.points.map(p => `${Number(p.x).toFixed(6)},${Number(p.y).toFixed(6)}`);
  $("props").querySelectorAll(".cell[data-kind]").forEach(input => {
    const { kind, key } = input.dataset;
    const index = Number(input.dataset.idx);
    const item = itemsOf(kind)[index];
    if (!item) return;
    let bad = false;
    if (kind === "support") {
      if (key === "name") return;
      bad = key === "Pu" ? item.Pu < 0 : positions.indexOf(positions[index]) !== positions.lastIndexOf(positions[index]);
    } else if (key === "z_bot") {
      bad = !(Number(item.z_bot) > Number(item.z_top));
    } else if (["gamma", "gamma_sat", "E"].includes(key)) {
      bad = !(Number(item[key]) > 0);
    } else if (key === "nu") {
      bad = !(item.nu >= 0 && item.nu < 0.5);
    }
    input.classList.toggle("invalid", bad);
  });
}

// Global Df marcada: todas las zapatas vuelven al Df global. Desmarcada: se editan una a una.
function setDfGlobal(global) {
  store.dfGlobal = global;
  if (global) {
    const ids = store.points.filter(p => p.id && p.own_Df != null).map(p => p.id);
    ids.reduce((chain, id) => chain.then(() => setNodeDf(id, Number(store.soil.Df), false)), Promise.resolve());
  }
  renderProps();
}

// Marca o desmarca el nivel freático. Sin nivel freático se guarda 9999 (el valor que usa el servidor).
function setWaterTable(on) {
  if (on) {
    store.soil.Nf = store.waterLast || 2;
  } else {
    if (Number(store.soil.Nf) < 9999) store.waterLast = Number(store.soil.Nf);
    store.soil.Nf = 9999;
  }
  store.dirty = true;
  emit("geometry");
  renderProps();
}

function bindModelPanel() {
  const box = $("props");
  // Los cambios se guardan al escribir. Un campo vacío no se guarda como 0.
  box.addEventListener("input", event => {
    const input = event.target;
    const { kind, key, soil } = input.dataset;
    if (kind) {
      // El nombre se guarda al salir de la celda (ver "change").
      if (kind === "support" && key === "name") return;
      const index = Number(input.dataset.idx);
      const item = itemsOf(kind)[index];
      if (!item || input.value === "") return;
      item[key] = TEXT_KEYS.includes(key) ? input.value : Number(input.value);
      store.dirty = true;
      if (key === "soil_type") input.closest("tr").querySelector(".swatch").style.background = swatchColor(item.soil_type);
      if (kind === "layer" && selectedIndex() === index && $("detail-title")) {
        $("detail-title").textContent = `Layer ${item.name}`;
        $("detail-swatch").style.background = swatchColor(item.soil_type);
      }
      markInvalid();
      emit("geometry");
      return;
    }
    if (!soil || input.value === "") return;
    store.soil[soil] = Number(input.value);
    if (soil === "Nf" && store.soil.Nf < 9999) store.waterLast = store.soil.Nf;
    store.dirty = true;
    emit("geometry");
  });
  box.addEventListener("change", event => {
    const input = event.target;
    const { kind, key } = input.dataset;
    if (kind === "support" && key === "name") {
      const index = Number(input.dataset.idx);
      // La celda no se reconstruye, para no perder el cursor: solo se muestra el nombre que quedó.
      renameSupport(index, input.value).then(() => {
        const point = store.points[index];
        input.value = point?.name ?? point?.label ?? "";
      });
      return;
    }
    if (kind) {
      // Si se dejó vacío, se recupera el último valor válido.
      if (input.value === "") input.value = itemsOf(kind)[Number(input.dataset.idx)]?.[key] ?? "";
      return;
    }
    if (input.id === "wt-on") setWaterTable(input.checked);
    if (input.id === "df-global") setDfGlobal(input.checked);
    if (input.dataset.indivDf !== undefined) setNodeDf(input.dataset.indivDf, Number(input.value), true);
  });
  // Entrar en cualquier celda o hacer clic en la fila la selecciona.
  box.addEventListener("focusin", event => {
    const row = event.target.closest("tr[data-row]");
    if (!row) return;
    const [kind, index] = row.dataset.row.split(":");
    selectRow(kind, Number(index));
    if (event.target.matches("input")) event.target.select();
  });
  box.addEventListener("click", event => {
    const row = event.target.closest("tr[data-row]");
    if (!row || event.target.matches("input, select")) return;
    const [kind, index] = row.dataset.row.split(":");
    selectRow(kind, Number(index));
  });
  // Como en una hoja de cálculo: Enter baja una fila y Shift+Enter sube.
  box.addEventListener("keydown", event => {
    const { kind, key, idx } = event.target.dataset;
    if (event.key !== "Enter" || !kind) return;
    event.preventDefault();
    const next = Number(idx) + (event.shiftKey ? -1 : 1);
    box.querySelector(`tr[data-row="${kind}:${next}"] [data-key="${key}"]`)?.focus();
  });
}

// ---------- Análisis y resultados (panel derecho) ----------

const table = (headers, rows) => `<table class="data"><thead><tr>${headers.map(h => `<th>${h.split("\n").map(esc).join("<br>")}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => (c && c.html !== undefined ? `<td>${c.html}</td>` : c && c.cls ? `<td class="${c.cls}">${esc(c.text)}</td>` : `<td>${esc(c)}</td>`)).join("")}</tr>`).join("")}</tbody></table>`;
const STATUS_TEXT = { ok: "Pass", warn: "Warn", fail: "Fail" };
// Nombre de zapata: las combinadas ("A1+A2") pueden partirse después de cada "+".
const nameCell = name => ({ html: `<span class="wrap">${esc(name).replaceAll("+", "+<wbr>")}</span>` });
const statusKey = s => (STATUS_TEXT[s] ? s : "fail");
const statusCell = s => ({ html: `<span class="pill ${statusKey(s)}">${STATUS_TEXT[statusKey(s)]}</span>` });

// Resumen por estado encima de cada tabla.
function summary(items, noun) {
  const counts = { ok: 0, warn: 0, fail: 0 };
  items.forEach(item => { counts[statusKey(item.status)] += 1; });
  const pills = Object.entries(counts).filter(([, n]) => n).map(([s, n]) => `<span class="pill ${s}">${n} ${STATUS_TEXT[s]}</span>`).join("");
  return `<div class="summary"><span class="total">${items.length} ${noun}${items.length === 1 ? "" : "s"}</span>${pills}</div>`;
}

// Opciones: cada análisis muestra solo las que usa.
const CONTROLS = {
  method: { type: "select", label: "Method", options: [["Meyerhof", "Meyerhof"], ["Terzaghi", "Terzaghi"]] },
  fs: { type: "number", label: "FS", step: 0.1, min: 0.1, max: 20 },
  condition: { type: "select", label: "Condition", options: [["drained", "Drained"], ["total", "Undrained"]] },
  redimension: { type: "check", label: "Resize all" },
  criterion: { type: "select", label: "Depth criterion", options: [["clasico", "Classical"], ["geoestatico", "Geostatic"], ["nB", "n × B"]] },
  threshold: { type: "number", label: "Threshold", step: 0.01, min: 0.01, max: 0.5 },
  location: { type: "select", label: "Point", options: [["centro", "Center"], ["esquina", "Corner"]] },
  zMax: { type: "number", label: "Max depth (m)", step: 0.1, min: 0.2, max: 40 },
  preset: { type: "select", label: "NSR-10 limit", options: [["marcos", "Frames 1/500"], ["muros", "Walls 1/300"], ["sensibles", "Sensitive 1/750"], ["custom", "Custom"]] }
};

const PANELS = {
  capacity: { opts: ["method", "fs", "condition", "redimension"], run: "Calculate capacity" },
  settlement: { modes: [["elastic", "Elastic"], ["consolidation", "Consolidation"]], opts: ["criterion", "threshold", "location"], run: "Calculate settlement" },
  group: { modes: [["elastic", "Elastic"], ["consolidation", "Consolidation"]], opts: ["criterion", "threshold", "location"], run: "Calculate group" },
  bulb: { opts: ["zMax", "threshold"], run: "Calculate bulb" },
  differential: { modes: [["simple", "Individual"], ["grupo", "Group"]], opts: ["preset"], run: "Calculate differential" }
};

function control(key) {
  const c = CONTROLS[key];
  const value = store.options[key];
  if (c.type === "select") {
    return `<label>${c.label}<select data-opt="${key}">${c.options.map(([v, l]) => `<option value="${v}" ${String(value) === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>`;
  }
  if (c.type === "check") {
    return `<label class="check"><input data-opt="${key}" type="checkbox" ${value ? "checked" : ""}> ${c.label}</label>`;
  }
  return `<label>${c.label}<input data-opt="${key}" type="number" step="${c.step}" min="${c.min}" max="${c.max}" value="${value}"></label>`;
}

function renderHead() {
  const p = PANELS[store.resultView];
  const modes = p.modes ? `<div class="seg">${p.modes.map(([v, l]) => `<button class="seg-btn ${store.sub[store.resultView] === v ? "active" : ""}" type="button" data-mode="${v}">${l}</button>`).join("")}</div>` : "";
  // Combinar / separar zapatas: solo en capacidad con resultados; activos según lo marcado en la tabla.
  const showTools = store.resultView === "capacity" && store.results.capacity;
  const footingTools = showTools
    ? `<button class="mtool" type="button" data-combine ${store.footingSel.length < 2 ? "disabled" : ""}>Combine selected</button><button class="mtool" type="button" data-separate ${store.footingSel.some(id => id.includes("+")) ? "" : "disabled"}>Separate</button>`
    : "";
  $("results-head").innerHTML = `${modes}<div class="rhead-opts">${p.opts.map(control).join("")}</div>${footingTools}<button class="btn-run" type="button" data-run>${p.run}</button>`;
}

// Zapata del apoyo seleccionado (también si está dentro de una combinada).
function selectedNodeId() {
  if (store.selected?.kind !== "support") return null;
  const id = store.points[store.selected.index]?.id;
  return (store.results.capacity?.footings || []).find(f => f.node_id.split("+").includes(id))?.node_id || null;
}

function runCurrent() {
  if (store.pending) return;
  const v = store.resultView;
  const mode = store.sub[v];
  if (v === "capacity") runCapacity();
  else if (v === "settlement") runSettlement(mode);
  else if (v === "group") runGroup(mode);
  else if (v === "differential") runDifferential(mode);
  else if (v === "bulb") runBulb(selectedNodeId());
}

export function renderResults() {
  renderHead();
  const box = $("results");
  const r = store.results;
  const v = store.resultView;
  const mode = store.sub[v];
  const empty = '<p class="muted">No results yet.</p>';
  if (v === "capacity") {
    const f = r.capacity?.footings || [];
    // Solo quedan marcadas las zapatas que siguen existiendo.
    if (f.length) store.footingSel = store.footingSel.filter(id => f.some(x => x.node_id === id));
    renderHead();
    box.innerHTML = f.length
      ? summary(f, "footing") + table(["", "Footing", "B×L\n(m)", "q act\n(kPa)", "q adm\n(kPa)", "Use", "Status"], f.map(x => [
          { html: `<input type="checkbox" data-fsel="${esc(x.node_id)}" aria-label="Select ${esc(x.name)}" ${store.footingSel.includes(x.node_id) ? "checked" : ""}>` },
          nameCell(x.name), `${fmt(x.B)}×${fmt(x.L)}`,
          fmt(x.q_act, 1), fmt(x.q_adm, 1),
          { text: fmt(Number(x.ratio) * 100, 1) + "%", cls: statusKey(x.status) },
          statusCell(x.status)]))
      : empty;
  } else if (v === "settlement") {
    const items = r.settlement[mode]?.results || [];
    box.innerHTML = items.length
      ? summary(items, "footing") + table(["Footing", "Settlement\n(mm)", "zᵢₙf\n(m)", "Status"], items.map(x => [nameCell(x.name), fmt(x.settlement_mm, 2), fmt(x.z_inf, 2), statusCell(x.status)]))
      : empty;
  } else if (v === "group") {
    const items = r.group[mode]?.results || [];
    box.innerHTML = items.length
      ? summary(items, "footing") + table(["Footing", "Own\n(mm)", "Neighbors\n(mm)", "Total\n(mm)", "Status"], items.map(x => [nameCell(x.name), fmt(x.own_mm, 2), fmt(x.neighbor_mm, 2), fmt(x.total_mm, 2), statusCell(x.status)]))
      : '<p class="muted">Needs at least two footings.</p>';
  } else if (v === "differential") {
    const d = r.differential[mode === "grupo" ? "grupo" : "simple"];
    box.innerHTML = d
      ? `<p class="muted">Limit 1/${Math.round(1 / Math.max(d.beta_adm, 1e-9))} · max β ${fmt(d.beta_max, 6)} · max δ ${fmt(d.delta_max_mm, 3)} mm</p>` +
        summary(d.pares || [], "pair") +
        table(["Pair", "δ (mm)", "β", "Status"], (d.pares || []).map(p => [nameCell(`${footingName(p.id_i)} – ${footingName(p.id_j)}`), fmt(p.delta_mm, 3), fmt(p.beta, 6), statusCell(p.status)]))
      : empty;
  } else if (v === "bulb") {
    const b = r.bulb;
    box.innerHTML = b
      ? table(["Quantity", "Value"], [["Footing", footingName(b.node_id)], ["Max Δσv", `${fmt(b.max_sigma, 2)} kPa`], ["Influence depth", `${fmt(b.z_influence, 2)} m`], ["Threshold", `${fmt(Number(b.threshold) * 100, 1)} % of q`]])
      : '<p class="muted">Select a support, then calculate.</p>';
  }
}

function bindAnalysisPanel() {
  $("results-head").addEventListener("click", event => {
    const mode = event.target.closest("[data-mode]");
    if (mode) { store.sub[store.resultView] = mode.dataset.mode; renderResults(); emit("results"); return; }
    if (event.target.closest("[data-combine]")) { combineFootings(store.footingSel); return; }
    if (event.target.closest("[data-separate]")) { separateFootings(store.footingSel); return; }
    if (event.target.closest("[data-run]")) runCurrent();
  });
  // Casillas de la tabla de capacidad: elegir las zapatas a combinar o separar.
  $("results").addEventListener("change", event => {
    const box = event.target.closest("[data-fsel]");
    if (!box) return;
    const id = box.dataset.fsel;
    store.footingSel = box.checked
      ? [...new Set([...store.footingSel, id])]
      : store.footingSel.filter(x => x !== id);
    renderHead();
  });
  $("results-head").addEventListener("change", event => {
    const input = event.target.closest("[data-opt]");
    if (!input) return;
    const key = input.dataset.opt;
    store.options[key] = input.type === "checkbox" ? input.checked : input.type === "number" ? Number(input.value) : input.value;
  });
}

// ---------- Barra de estado ----------

function renderStatus() {
  const { text, error, detail, fix } = store.message;
  $("statusbar").classList.toggle("error", error);
  $("status").textContent = text;
  $("status-detail").textContent = detail || "";
  $("status-detail").hidden = !error || !detail;
  $("status-fix-text").textContent = fix || "";
  $("status-fix").hidden = !error || !fix;
  $("status-close").hidden = !error;
}

// ---------- Pestañas de vista ----------

// Pestañas sobre la vista 3D: "Model" y una pestaña por cada tipo de resultado (cerrables con ×).
function renderViewTabs() {
  $("vtabs").innerHTML = store.viewTabs.map(t => `
    <div class="vtab ${t.id === store.activeTab ? "active" : ""}" data-tab="${esc(t.id)}" role="tab" tabindex="0" aria-selected="${t.id === store.activeTab}">
      <span>${esc(t.label)}</span>${t.closable ? `<button type="button" class="vtab-x" data-close="${esc(t.id)}" aria-label="Close ${esc(t.label)}">×</button>` : ""}
    </div>`).join("");
}

function bindViewTabs() {
  $("vtabs").addEventListener("click", event => {
    const close = event.target.closest("[data-close]");
    if (close) { closeTab(close.dataset.close); return; }
    const tab = event.target.closest("[data-tab]");
    if (tab) activateTab(tab.dataset.tab);
  });
  $("vtabs").addEventListener("keydown", event => {
    if (event.key === "Enter" && event.target.matches("[data-tab]")) activateTab(event.target.dataset.tab);
  });
}

// ---------- Arranque ----------

export function initUi() {
  bindToolbar();
  bindModelPanel();
  bindAnalysisPanel();
  initViewTabs();
  bindViewTabs();
  // Clic en un apoyo de la vista 3D: se muestra su fila en la hoja de apoyos.
  setPickHandler(hit => {
    if (hit.kind === "add") { addSupport(hit.x, hit.y); return; }
    if (hit.kind !== "support") return;
    store.selected = { kind: "support", index: hit.index };
    if (store.treeList !== "supports") { store.treeList = "supports"; renderProps(); }
    emit("selection");
    $("props").querySelector(`tr[data-row="support:${hit.index}"]`)?.scrollIntoView({ block: "nearest" });
  });
  on("tabs", renderViewTabs);
  on("model", () => { renderCounts(); renderProps(); renderRibbon(); });
  on("geometry", () => { renderCounts(); renderRibbon(); });
  on("results", () => { renderResults(); renderRibbon(); refreshSelection(); });
  on("selection", refreshSelection);
  on("view", renderRibbon);
  on("message", renderStatus);
  $("status-close").addEventListener("click", () => say("Ready."));
  on("dirty", renderRibbon);
  on("busy", () => document.body.classList.toggle("busy", store.pending > 0));
  renderViewTabs();
  renderRibbon();
  renderCounts();
  renderProps();
  renderResults();
  renderStatus();
}
