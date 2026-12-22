// Archivo: nuevo proyecto, abrir y guardar el proyecto, exportar a Excel y DXF.
import { download, request } from "./api.js";
import { loadModel } from "./model.js";
import { reportError, say } from "./store.js";
import { resetResultTabs } from "./views.js";

export async function newProject() {
  try {
    await request("/project/new", { method: "POST", body: "{}" });
    await loadModel();
    resetResultTabs();
    say("New project ready.");
  } catch (error) { reportError(error); }
}

export async function openProjectFile(file) {
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    await request("/project/load", { method: "PUT", body: JSON.stringify({ data }) });
    await loadModel();
    resetResultTabs();
    say("Project opened: " + file.name);
  } catch (error) {
    if (error instanceof SyntaxError) {
      say(`${file.name} could not be opened`, true, {
        detail: "Its content is not a readable project file (it is not valid JSON).",
        fix: "Choose a .ciment file saved with this app. If it is damaged, use an earlier copy.",
      });
    } else {
      reportError(error);
    }
  }
}

export async function saveProject() {
  try {
    await download("/project/download", "GET", undefined, "FoundationAPP.ciment");
    say("Project saved.");
  } catch (error) { reportError(error); }
}

export async function exportExcel() {
  try {
    await download("/export/xlsx", "POST", {}, "FoundationAPP_Results.xlsx");
    say("Results exported to Excel.");
  } catch (error) { reportError(error); }
}

export async function exportDxf() {
  try {
    await download("/export/dxf", "POST", undefined, "FoundationAPP_Plan.dxf");
    say("Plan exported to DXF.");
  } catch (error) { reportError(error); }
}

export async function exportRevit() {
  try {
    await download("/export/revit", "POST", undefined, "FoundationAPP_Revit.json");
    say("Footings and soil data exported for Revit.");
  } catch (error) { reportError(error); }
}
