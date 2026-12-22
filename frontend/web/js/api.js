// Comunicación con la API (JSON y descargas): el servidor local, o el motor del navegador
// en la versión publicada.
import { emit, say, store } from "./store.js";
import { splashStage } from "./splash.js";

export const API = "/api";

// La versión publicada se marca en index.html; ?engine=browser permite probarla en local.
export const BROWSER_ENGINE = document.querySelector('meta[name="engine"]')?.content === "browser"
  || new URLSearchParams(location.search).get("engine") === "browser";

const transport = BROWSER_ENGINE
  ? import("./engine.js").then(module => module.createEngine({
    // Con la pantalla de carga ya cerrada (el motor se reinició), el paso se ve en la barra de estado.
    onProgress: ({ text, from, to }) => { if (!splashStage(text, from, to)) say(text); },
    onAutosaveProblem: text => say(text, true, { fix: "Use Save to keep a copy of the project in a file." }),
  }))
  : null;

// Error con título (message), explicación (detail) y solución (fix), listo para mostrarse.
export class ApiError extends Error {
  constructor(title, detail = "", fix = "") {
    super(title);
    this.detail = detail;
    this.fix = fix;
  }
}

const RESTART = BROWSER_ENGINE
  ? "Reload this page."
  : "Close the CimentApp server window, open Iniciar_CimentApp.bat again and reload this page with Ctrl+F5.";

// Convierte la respuesta de error del servidor en un ApiError comprensible.
export function apiError(status, detail) {
  if (detail && typeof detail === "object" && !Array.isArray(detail) && detail.title) {
    return new ApiError(detail.title, detail.message || "", detail.fix || "");
  }
  if ((status === 404 || status === 405) && (!detail || detail === "Not Found" || detail === "Method Not Allowed")) {
    return new ApiError("The running server does not have this action",
      "This page is newer than the server that is running, so the server does not recognise the request.", RESTART);
  }
  if (Array.isArray(detail)) {
    const lines = detail.map(item => (typeof item === "string" ? item : `${(item.loc || []).slice(1).join(" ")}: ${item.msg}`));
    return new ApiError("Some values are not valid", lines.join(" · "), "Correct those values and calculate again.");
  }
  if (typeof detail === "string" && detail.trim()) return new ApiError(detail);
  if (status >= 500) {
    return new ApiError("The server failed while processing the request",
      `It answered with error ${status} without more details.`, BROWSER_ENGINE ? RESTART : `Check the message in the server window. ${RESTART}`);
  }
  return new ApiError("The request could not be completed", `The server answered with error ${status}.`, `Try again. ${RESTART}`);
}

async function send(url, options) {
  try {
    return await (transport ? (await transport)(url, options) : fetch(url, options));
  } catch (error) {
    if (transport) {
      throw new ApiError("The calculation engine could not run",
        `This browser could not load or run it, so nothing was calculated. (${error.message})`,
        "Check your internet connection and reload this page.");
    }
    throw new ApiError("The calculation engine is not responding",
      "This page could not reach the local server, so nothing was calculated or saved.",
      "Check that the CimentApp server window is open. If it was closed, open Iniciar_CimentApp.bat and reload this page.");
  }
}

export async function request(path, options = {}) {
  // Peticiones en curso: la interfaz muestra el indicador y bloquea los botones de cálculo.
  store.pending += 1;
  emit("busy");
  try {
    const response = await send(API + path, {
      headers: { "Content-Type": "application/json" },
      ...options
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw apiError(response.status, body.detail);
    return body;
  } finally {
    store.pending -= 1;
    emit("busy");
  }
}

// Descarga un archivo que devuelve la API (Excel, DXF, JSON).
export async function download(path, method, payload, filename) {
  const response = await send(API + path, {
    method,
    headers: payload === undefined ? {} : { "Content-Type": "application/json" },
    ...(payload === undefined ? {} : { body: JSON.stringify(payload) })
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw apiError(response.status, body.detail);
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
