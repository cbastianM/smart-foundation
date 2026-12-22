# Exportación para Revit

El botón **Export Revit** de la barra superior descarga `FoundationAPP_Revit.json`. El archivo está organizado como lo lee Revit: **familias** (plantilla de cimentación), **tipos** (dimensiones de esa familia) e **instancias** (cada zapata colocada en planta con sus parámetros). Además incluye la geotecnia de cada zapata y los metadatos de auditoría.

Requiere haber calculado la capacidad de carga (Capacity). Sin ese resultado el servidor responde con un aviso y no genera el archivo.

## Endpoint

- `POST /api/export/revit`: devuelve el JSON como descarga (`application/json`).
- Lógica: `backend/api/services/revit.py` (función `build_revit_payload`).
- Interfaz: `frontend/web/js/file.js` (`exportRevit`) y botón en `frontend/web/index.html`.

## Unidades y coordenadas

| Magnitud | Unidad |
| --- | --- |
| Longitud | m |
| Fuerza | kN |
| Esfuerzo | kPa |
| Peso unitario | kN/m³ |
| Asentamiento | mm |
| Ángulos | ° |

- **Planta:** X hacia la derecha, Y hacia arriba. El origen es el de la grilla (apoyo A1).
- **Cotas:** Z hacia arriba, Z = 0 en la superficie del terreno. Un nivel a profundidad `d` está en la cota `-d`.
- **Dimensiones del tipo:** `width_B_m` va en la dirección X y `length_L_m` en la dirección Y.
- **Colocación:** `placement.x_m` y `placement.y_m` son el centro de la zapata. El nivel es `Ground` (cota 0) y `placement.offset_m` es la cota de la base respecto a ese nivel (`-Df`).

## Estructura del archivo

| Clave | Contenido |
| --- | --- |
| `schema` | Nombre (`foundationapp.revit`) y versión (`2.0`). El plugin debe comprobarla antes de leer. |
| `generated_at` | Fecha y hora UTC de la exportación. |
| `project` | Nombre, proyectista y `input_fingerprint` (ver abajo). |
| `units`, `coordinates` | Unidades y convenciones de planta y cotas. |
| `analysis` | Método, condición drenada o no drenada, FS, espesor de zapata, parámetros de la zona de influencia, límites SE/SD y opciones de cálculo. |
| `levels` | Niveles del modelo. Solo `Ground`, en la cota 0. |
| `soil` | Nivel freático (`water_table_depth_m`), límite rocoso (`bedrock_depth_m`) y todos los estratos (`layers`). |
| `grid` | Ejes: `x_axes` (numerados) y `y_axes` (letras), con su posición en m. |
| `supports` | Todos los apoyos y su estado: `footing`, `no_footing`, `no_load` o `disabled`. |
| `families` | Familias y sus tipos. Ver abajo. |
| `instances` | Una entrada por zapata calculada. Ver abajo. |
| `differential` | Asentamiento diferencial individual y de grupo, si se calcularon. |
| `audit` | Estado global, conteos y lista de avisos. |

### Familias y tipos (`families[]`)

Cada familia tiene `key`, `revit_category` (`Structural Foundations`) y `family_name_hint`, que es una sugerencia de la plantilla de Revit a usar. Cada tipo tiene:

| Clave | Contenido |
| --- | --- |
| `name` | Nombre del tipo: la etiqueta de la zapata (ZT-1, por ejemplo) o las dimensiones en mm. Si una misma etiqueta corresponde a dimensiones distintas, el nombre añade las dimensiones: `ZT-1 (1500x1500x500 mm)`. |
| `type_label` | Etiqueta asignada en CimentApp, o `null`. |
| `parameters` | `width_B_m`, `length_L_m`, `thickness_m` y `shape` (`square` o `rectangular`). |
| `instance_ids` | Identificadores de las instancias que usan este tipo. |

### Instancias (`instances[]`)

| Clave | Contenido |
| --- | --- |
| `id`, `name` | Identificador del apoyo (A1, B2…) y nombre visible. Las combinadas usan `A1+B1`. |
| `family`, `type` | Familia y tipo de la zapata. |
| `is_combined`, `support_ids` | Si es zapata combinada y qué apoyos cubre. |
| `placement` | `x_m`, `y_m`, `rotation_deg` (0), `level` (`Ground`), `offset_m`, `base_elevation_m` y `top_elevation_m`. |
| `instance_parameters` | `Df_m`, `Df_source` (`global` o `manual`), `P_service_kN` (carga de servicio sin mayorar), peso propio, peso del suelo sobre la zapata y carga total. |
| `analysis.bearing` | Método, FS, `qa_kPa`, `q_applied_kPa`, `utilization`, `status` (`ok`, `warn`, `fail`) y los detalles de Terzaghi y Meyerhof. |
| `analysis.settlement` | Asentamiento elástico, de consolidación y total (mm), con su estado, `z_inf_m` y el resultado de grupo si existe. Es `null` si no se calculó. |
| `geotechnical.soil_at_base` | Estrato donde apoya la zapata (`layer_index` apunta a `soil.layers`), con γ y los parámetros usados en el análisis. |
| `geotechnical.stress_at_base` | Esfuerzo vertical total y efectivo a la cota de apoyo. |
| `audit` | Avisos de esta zapata y su estado. |

## Auditoría

`audit.issues[]` contiene cada aviso con `severity` (`error`, `warning` o `info`), `code`, `instance` (nombre de la zapata, o `null` si es global) y un mensaje. El resumen trae además `instances`, `types` y `bearing` (conteo por estado).

| Código | Severidad | Significado |
| --- | --- | --- |
| `unsized_supports` | error | Hay un apoyo con carga y sin zapata. Calcular la capacidad de nuevo. |
| `no_layer_at_base` | error | Ningún estrato cubre la cota de apoyo. |
| `bearing_fail` | error | La utilización supera 1,00. |
| `load_changed` | warning | La carga del apoyo cambió después del cálculo: el resultado está desactualizado. |
| `top_above_ground` | warning | Df es menor que el espesor de la zapata. |
| `bearing_warn` | warning | La utilización supera 0,85. |
| `settlement_above_warn_limit` | warning | El asentamiento total supera SE_WARN. |
| `differential_above_limit` | warning | Un par diferencial supera el límite. |
| `settlement_above_ok_limit` | info | El asentamiento total supera SE_OK (25 mm). |

## Huella de los datos (`input_fingerprint`)

Es un SHA-256 de los datos de entrada: grilla, cargas, estratos y ajustes de cálculo. Un plugin puede guardarla al crear las zapatas y compararla en la siguiente exportación: si cambia, el modelo de CimentApp se modificó y conviene volver a importar.

## Lo que el plugin debe hacer

1. Leer `schema.version`; rechazar versiones distintas de `2.0`.
2. Crear o localizar la familia de `families[].family_name_hint`.
3. Por cada tipo de `families[].types`, crear un tipo con `parameters` (ancho, largo y espesor).
4. Por cada instancia de `instances`, colocar la zapata de su tipo en `placement`, en el nivel `level` con `offset_m`, y girarla `rotation_deg`.
5. Guardar `instance_parameters`, `analysis` y `geotechnical` como parámetros de instancia, y `audit` para revisión.
6. Mostrar los avisos de `audit` antes de importar.

## Notas

- La familia y los nombres de parámetros de Revit dependen de la plantilla que use el plugin. El JSON da nombres neutros (`width_B_m`, `length_L_m`, `thickness_m`); el plugin los asigna a los parámetros de su familia.
- La versión publicada en Netlify toma el código del servidor desde `frontend/web/py/backend.zip`. Para que incluya esta exportación hay que ejecutar `python tools/build_netlify.py` antes de publicar.
- Los cambios de Python requieren reiniciar el servidor con `Iniciar_CimentApp.bat`.
