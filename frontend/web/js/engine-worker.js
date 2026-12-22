// Motor de cálculo en el navegador: carga Python (Pyodide) y atiende las peticiones de la API.
// Corre en un Web Worker para que la pantalla siga respondiendo mientras calcula.
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
const LIBRARIES = ["numpy", "scipy", "pydantic", "fastapi", "micropip", "pyparsing", "typing-extensions", "fonttools"];
// Librerías de exportación (Excel y DXF) que Pyodide no trae.
const EXTRAS = ["et_xmlfile==2.0.0", "openpyxl==3.1.5", "ezdxf==1.4.5"];

// Paso de la carga, con el tramo de la barra que le corresponde.
const progress = (text, from, to) => self.postMessage({ progress: { text, from, to } });

async function fetchFile(name) {
  const response = await fetch(new URL(`../py/${name}`, self.location.href), { cache: "no-cache" });
  if (!response.ok) throw new Error(`${name}: ${response.status}`);
  return response.arrayBuffer();
}

async function start() {
  progress("Loading Python…", 10, 40);
  const { loadPyodide } = await import(`${PYODIDE}pyodide.mjs`);
  const python = await loadPyodide({ indexURL: PYODIDE });
  progress("Loading calculation libraries…", 40, 75);
  await python.loadPackage(LIBRARIES);
  progress("Loading export tools…", 75, 85);
  await python.pyimport("micropip").install(EXTRAS);
  progress("Preparing the calculations…", 85, 95);
  const [backend, bridge] = await Promise.all([fetchFile("backend.zip"), fetchFile("bridge.py")]);
  python.unpackArchive(backend, "zip", { extractDir: "/home/pyodide/app" });
  python.FS.writeFile("/home/pyodide/app/bridge.py", new Uint8Array(bridge));
  python.runPython("import sys; sys.path.insert(0, '/home/pyodide/app')");
  return python.pyimport("bridge");
}

const engine = start();
engine.then(() => self.postMessage({ ready: true }), error => self.postMessage({ failed: String(error?.message || error) }));

// Las peticiones se atienden de una en una, en el orden en que llegan.
let queue = Promise.resolve();
self.onmessage = event => {
  const { id, method, url, body } = event.data;
  queue = queue.then(async () => {
    try {
      const bridge = await engine;
      const result = await bridge.handle(method, url, new TextEncoder().encode(body || ""));
      const [status, headers, content] = result.toJs({ dict_converter: Object.fromEntries });
      result.destroy();
      const bytes = new Uint8Array(content);
      self.postMessage({ id, status, headers, bytes }, [bytes.buffer]);
    } catch (error) {
      self.postMessage({ id, error: String(error?.message || error) });
    }
  });
};
