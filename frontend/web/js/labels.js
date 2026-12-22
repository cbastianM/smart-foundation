// Etiquetas HTML sobre la vista 3D: un punto con un valor corto que se despliega al hacer clic.
// Cada marcador: { key, position: [x, y, z], color, text, title, rows: [[etiqueta, valor, destacada]] }.

let layer = null;
let markers = [];
let openKey = null;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function initLabels(host) {
  layer = element("div", "stress-layer");
  host.appendChild(layer);
}

function toggle(key) {
  openKey = openKey === key ? null : key;
  markers.forEach(marker => {
    const open = marker.key === openKey;
    marker.node.classList.toggle("open", open);
    marker.button.setAttribute("aria-expanded", String(open));
    marker.card.hidden = !open;
  });
}

// Reemplaza los marcadores. El que estaba desplegado sigue abierto si todavía existe.
export function setMarkers(list) {
  if (!layer) return;
  layer.replaceChildren();
  markers = list.map(data => {
    const node = element("div", "stress-pin");
    const button = element("button", "stress-tag");
    button.type = "button";
    const dot = element("span", "stress-dot");
    dot.style.background = data.color;
    button.append(dot, element("span", "", data.text));
    button.setAttribute("aria-label", `${data.title}: ${data.text}`);
    button.addEventListener("click", () => toggle(data.key));
    const card = element("div", "stress-card");
    const table = element("table");
    data.rows.forEach(([label, value, strong]) => {
      const row = element("tr", strong ? "strong" : "");
      row.append(element("th", "", label), element("td", "", value));
      table.append(row);
    });
    card.append(element("h6", "", data.title), table);
    node.append(button, card);
    layer.append(node);
    return { ...data, node, button, card };
  });
  if (!markers.some(marker => marker.key === openKey)) openKey = null;
  const keep = openKey;
  openKey = null;
  toggle(keep);
}

// Coloca cada marcador sobre su punto. project convierte [x, y, z] en píxeles, o null si no se ve.
export function placeLabels(project, visible) {
  if (!layer) return;
  layer.hidden = !visible;
  if (!visible) return;
  const width = layer.clientWidth, height = layer.clientHeight;
  markers.forEach(marker => {
    const at = project(marker.position);
    marker.node.hidden = !at;
    if (!at) return;
    marker.node.style.left = `${at[0]}px`;
    marker.node.style.top = `${at[1]}px`;
    if (marker.card.hidden) return;
    // La ficha se abre hacia el lado donde cabe.
    const w = marker.card.offsetWidth, h = marker.card.offsetHeight;
    marker.card.style.left = at[0] + w > width - 4 ? `${Math.max(-at[0] + 4, -w)}px` : "-6px";
    marker.card.style.top = at[1] + 14 + h > height - 4 ? `${-14 - h}px` : "14px";
  });
}
