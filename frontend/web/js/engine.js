// Cliente del motor en el navegador: se usa como fetch() y guarda solo el proyecto en este equipo.
const AUTOSAVE = "smartfoundation.autosave";
const REJECTED = "smartfoundation.autosave.rejected";
// Peticiones que no cambian el proyecto (las demás se guardan al terminar).
const READ_ONLY = ["/api/export/", "/api/project/download", "/api/health"];

// El almacenamiento puede no estar disponible (ventana privada, datos bloqueados).
const storage = {
  get: key => { try { return localStorage.getItem(key); } catch { return null; } },
  set: (key, value) => { try { localStorage.setItem(key, value); return true; } catch { return false; } },
  remove: key => { try { localStorage.removeItem(key); } catch { /* sin almacenamiento */ } },
};

export function createEngine({ onProgress, onAutosaveProblem }) {
  let worker = null, restored = null, sequence = 0;
  const pending = new Map();

  function stop(error) {
    worker?.terminate();
    worker = null;
    restored = null;
    pending.forEach(({ reject }) => reject(error));
    pending.clear();
  }

  function start() {
    worker = new Worker(new URL("./engine-worker.js", import.meta.url), { type: "module" });
    worker.onerror = () => stop(new Error("The calculation engine stopped"));
    worker.onmessage = ({ data }) => {
      if (data.progress) return onProgress(data.progress);
      if (data.ready) return onProgress({ text: "Opening your project…", from: 95, to: 99 });
      // Si no pudo arrancar, la siguiente petición lo intenta de nuevo.
      if (data.failed) return stop(new Error(data.failed));
      const waiting = pending.get(data.id);
      if (!waiting) return;
      pending.delete(data.id);
      if (data.error) waiting.reject(new Error(data.error));
      else waiting.resolve(new Response(data.bytes, { status: data.status, headers: data.headers }));
    };
  }

  function send(method, url, body) {
    if (!worker) start();
    return new Promise((resolve, reject) => {
      const id = ++sequence;
      pending.set(id, { resolve, reject });
      worker.postMessage({ id, method, url, body });
    });
  }

  // Al arrancar se recupera el proyecto que quedó guardado en este navegador.
  async function restore() {
    const saved = storage.get(AUTOSAVE);
    if (!saved) return;
    let ok = false;
    try {
      ok = (await send("PUT", "/api/project/load", JSON.stringify({ data: JSON.parse(saved) }))).ok;
    } catch (error) {
      if (!worker) throw error; // el motor no arrancó: se conserva la copia
    }
    if (!ok) {
      storage.set(REJECTED, saved);
      storage.remove(AUTOSAVE);
      onAutosaveProblem("The project saved in this browser could not be restored.");
    }
  }

  async function autosave() {
    const response = await send("GET", "/api/project/download");
    if (response.ok && !storage.set(AUTOSAVE, await response.text())) {
      onAutosaveProblem("This browser does not allow saving the project automatically.");
    }
  }

  return async function engineFetch(url, options = {}) {
    if (!worker) start();
    restored ??= restore();
    await restored;
    const method = options.method || "GET";
    const response = await send(method, url, options.body);
    if (response.ok && method !== "GET" && !READ_ONLY.some(path => url.startsWith(path))) await autosave();
    return response;
  };
}
