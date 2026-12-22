// Pantalla de carga (marcada en index.html): barra de progreso y cierre cuando la app está lista.
const MIN_VISIBLE_MS = 1500; // para que no parpadee cuando la carga es inmediata

const screen = document.getElementById("splash");
const app = document.querySelector(".app");
const started = performance.now();
let value = 5, limit = 15, timer = null;

function paint() {
  const percent = Math.round(value);
  document.getElementById("splash-fill").style.width = `${percent}%`;
  document.getElementById("splash-percent").textContent = `${percent}%`;
  document.getElementById("splash-bar").setAttribute("aria-valuenow", percent);
}

if (screen) {
  if (app) app.inert = true; // nada de la app se usa mientras carga
  // Entre un paso y el siguiente la barra avanza cada vez más despacio, sin llegar al tope.
  timer = setInterval(() => { value += (limit - value) * 0.04; paint(); }, 200);
  paint();
}

// Nuevo paso de la carga: de "from" hacia "to". Devuelve false si la pantalla ya se cerró.
export function splashStage(text, from, to) {
  if (!screen?.isConnected) return false;
  document.getElementById("splash-text").textContent = text;
  value = Math.max(value, from);
  limit = Math.max(limit, to);
  paint();
  return true;
}

export function closeSplash() {
  clearInterval(timer);
  if (app) app.inert = false;
  screen?.remove();
}

// Completa la barra y quita la pantalla.
export function finishSplash() {
  if (!screen?.isConnected) return;
  const wait = Math.max(0, MIN_VISIBLE_MS - (performance.now() - started));
  setTimeout(() => {
    clearInterval(timer);
    value = 100;
    paint();
    document.getElementById("splash-text").textContent = "Ready";
    setTimeout(() => { screen.classList.add("done"); setTimeout(closeSplash, 350); }, 300);
  }, wait);
}
