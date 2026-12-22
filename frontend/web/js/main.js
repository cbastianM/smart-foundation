// Punto de entrada: crea la escena 3D, conecta la interfaz y carga el proyecto del servidor.
import { loadModel } from "./model.js";
import { store } from "./store.js";
import { initScene } from "./scene.js";
import { reportError, say } from "./store.js";
import { initUi } from "./ui.js";
import { adoptSavedResults } from "./views.js";
import { BROWSER_ENGINE } from "./api.js";
import { closeSplash, finishSplash } from "./splash.js";

initScene(document.getElementById("scene"));
initUi();
loadModel()
  .then(() => {
    adoptSavedResults();
    // Un aviso de error (p. ej. no se pudo recuperar el proyecto) no se tapa.
    if (!store.message.error) say(BROWSER_ENGINE ? "Ready." : "Project loaded from the local engine.");
    finishSplash();
  })
  .catch(error => {
    // Se quita la pantalla para que se lea la explicación del error.
    closeSplash();
    reportError(error);
  });

// Sin botón de actualizar: al volver a la ventana se trae el estado del servidor, salvo que haya cambios pendientes.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && !store.dirty) {
    loadModel().catch(() => {});
  }
});
