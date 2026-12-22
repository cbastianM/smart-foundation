# Arquitectura de CimentApp

## Alcance

La interfaz nueva corre en el navegador y se comunica por HTTP/JSON con una API Python. FastAPI sirve los archivos estáticos de la interfaz y expone las rutas bajo `/api`; la documentación OpenAPI queda disponible en `/docs`.

## Paquetes

~~~text
backend/
├── domain/          Modelos geotécnicos y estado del proyecto
├── calculations/    Funciones de cálculo geotécnico
├── persistence/     Lectura y escritura de archivos .ciment
├── reports/         Generación de memorias PDF
├── api/
│   ├── app.py       Aplicación FastAPI y archivos estáticos
│   ├── schemas.py   Esquemas de entrada validados con Pydantic
│   ├── routers/     Rutas HTTP agrupadas por módulo funcional
│   └── services/    Lógica de cada módulo y estado de la sesión
└── theme.py         Colores compartidos por los informes

frontend/
└── web/             HTML, CSS y JavaScript servidos al navegador
    └── js/          Módulos ES de la interfaz, uno por función

assets/                          Recursos visuales
docs/                            Documentación del proyecto
main.py                          Lanzador web
~~~

## Responsabilidades

- `backend.domain` contiene los modelos y el estado compartido.
- `backend.calculations` implementa rutinas geotécnicas y no crea ventanas.
- `backend.persistence` lee y escribe proyectos `.ciment`.
- `backend.reports` genera informes y prepara datos para sus encabezados.
- `backend.api.routers` declara las rutas HTTP de cada módulo (`grid`, `capacity`, `bulbs`, `settlement`, `group`, `differential`, `export`, `project`, `workspace`, `system`).
- `backend.api.services` contiene la lógica de cada módulo. `common` comparte serialización y limpieza de resultados; las dependencias entre servicios no forman ciclos.
- `frontend.web` presenta y edita datos con HTML, CSS y JavaScript; sus llamadas usan JSON.

## Flujo web

1. `main.py` inicia Uvicorn con `backend.api.app:app`.
2. FastAPI entrega `frontend/web/index.html`, CSS, JavaScript y recursos estáticos.
3. `index.html` carga `js/main.js` como módulo ES. Ese punto de entrada activa cada módulo de la interfaz y después carga el proyecto.
4. JavaScript consulta y modifica el espacio de trabajo mediante `/api/workspace`, `/api/grid`, `/api/soil/profile`, `/api/capacity`, `/api/bulbs/calculate`, `/api/settlement/*`, `/api/group/*` y `/api/differential/calculate`.
5. Los servicios validan las entradas, llaman los cálculos geotécnicos existentes y actualizan los modelos del backend.

## Módulos de la interfaz web

| Carpeta | Módulo | Contenido |
| --- | --- | --- |
| `js/core/` | Núcleo | Estado compartido, cliente de la API, utilidades de interfaz, caché del proyecto, navegación y registro de módulos (`modules.js`: qué entradas y resultados usa cada análisis y el estado de la pantalla de inicio). |
| `js/model/` | Datos | Apoyos y cargas en una tabla (`supports.js`), planta de apoyos (`plan.js`) y perfil de suelo (`soil.js`). |
| `js/design/` | Cálculo | Dimensionamiento y capacidad de carga (`capacity.js`) y bulbos de presión (`bulbs.js`). |
| `js/analysis/` | Cálculo | Asentamientos individuales (`settlement.js`), interacción de grupo (`group.js`) y asentamiento diferencial (`differential.js`). |
| `js/features/` | Proyecto y exportación | Importación y exportación del proyecto `.json`, nuevo proyecto y exportación a Excel y DXF (`files.js`); botón «Calcular todo» (`run.js`). |

Cada archivo de módulo exporta una función `init…` que registra sus eventos; `main.js` las llama en orden. Las dependencias entre módulos se declaran con `import`.

## Archivos y exportación

- `/api/project/download` y `/api/project/load` guardan y abren archivos `.ciment`. Se conservan las entradas y los resultados web de capacidad, asentamientos individuales y de grupo, y asentamiento diferencial.
- `/api/export/xlsx` genera hojas seleccionables para los resultados disponibles.
- `/api/export/dxf` genera ejes de grilla y contornos de las zapatas dimensionadas, en metros.
- `/api/export/revit` genera un JSON con zapatas, geotecnia, parámetros de cálculo y auditoría para el plugin de Revit (lógica en `backend/api/services/revit.py`; esquema en `docs/revit-export.md`).

## Alcance actual y límites

La etapa web actual cubre grilla/cargas, perfil de suelo, capacidad de carga básica (dimensionamiento, edición B/L/Df y comparación Terzaghi/Meyerhof), bulbo individual con perfil vertical, asentamiento elástico inmediato y consolidación primaria individual y en grupo, suma de asentamientos de grupo, verificación diferencial NSR-10 y carga/descarga `.ciment` con exportación XLSX y DXF. En asentamientos aún faltan las curvas y tiempos de consolidación, animaciones, optimización y la planta de resultados combinados. En grupo siguen pendientes la distribución del asentamiento en planta, visualización 3D y capacidad de bloque; también faltan la interferencia y vista 3D de bulbos. La API actual comparte el estado de proceso de CimentApp y está diseñada para uso local de una persona; aún no tiene aislamiento de sesiones ni almacenamiento persistente.

## Interfaz web (estilo ETABS)

La interfaz es una sola pantalla: cinta con pestañas (Model, Analysis, Results, File), árbol del modelo a la izquierda, vista 3D grande en el centro y resultados a la derecha.

- `index.html` y `styles.css`: estructura y estilo oscuro.
- `js/main.js`: arranque (escena, interfaz y carga del proyecto desde `/api/workspace`).
- `js/store.js`: estado de la sesión (modelo, opciones y resultados) y eventos.
- `js/model.js`: apoyos, cargas y estratos; `applyModel` los envía a `/api/grid/coordinates` y `/api/soil/profile`.
- `js/analysis.js`: cálculos (capacidad, asentamiento, grupo, bulbo, diferencial) que llaman a la API.
- `js/scene.js`: escena three.js (estratos, zapatas, cargas, nivel freático) con vistas 3D, planta y sección.
- `js/ui.js`: cinta, árbol, propiedades, resultados y barra de estado.
- `js/file.js`: nuevo proyecto, abrir y guardar `.ciment`, exportar Excel y DXF.
- `js/api.js`: cliente HTTP.

three.js se carga desde unpkg mediante el importmap de `index.html`.
