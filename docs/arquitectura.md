# Arquitectura

!!! warning "Lee esto antes de tocar el código"
    Este documento explica **qué hace cada parte del sistema, qué puedes cambiar con seguridad y qué no debes tocar** sin entender bien las consecuencias. El motor OMR es sensible a cambios pequeños: un umbral mal ajustado puede hacer que el sistema deje de detectar respuestas correctamente.

---

## Estructura del proyecto

```
lector-omr/
├── app/
│   ├── api.py          # Servidor Flask: endpoints REST y gestión de jobs
│   ├── main.py         # Motor OMR: detección de círculos y lectura de marcas
│   ├── pdf_utils.py    # Conversión de PDFs a imágenes con PyMuPDF
│   └── pdf_lector.py   # CLI: procesar PDFs directamente desde terminal
├── img/
│   └── base.png        # Plantilla OMR (hoja en blanco) — NO incluida en el repo
├── pdf/                # Carpeta de entrada para el CLI
├── docs/               # Esta documentación
└── mkdocs.yml          # Configuración de MkDocs
```

---

## `main.py` — Motor OMR

> **Este es el corazón del sistema.** Contiene toda la lógica de visión por computadora. Es el archivo más delicado: un cambio en un umbral puede afectar la precisión de lectura en todos los exámenes.

### Constantes de configuración

Están al inicio del archivo. Son los únicos valores que **puedes ajustar con seguridad** si cambia el diseño de la hoja:

| Constante | Valor actual | Cuándo cambiarla |
|---|---|---|
| `ANCHO_OBJ` | `1584 px` | Si cambia el tamaño de la hoja escaneada. **Cambiar también la plantilla `base.png`.** |
| `N_FILAS` | `30` | Si el formulario tiene más o menos preguntas. |
| `OPTIONS` | `"12345"` | Si las opciones de respuesta son distintas (ej. `"ABCDE"`). |
| `DIFF_THR` | `0.20` | Fracción mínima de píxeles oscuros para considerar una burbuja marcada. Súbelo si detecta falsos positivos; bájalo si no detecta marcas tenues. |
| `DIFF_DELTA` | `0.10` | Diferencia mínima entre la opción más marcada y la segunda. Evita empates. Súbelo si hay ambigüedades frecuentes. |
| `HEADER_FILL_THR` | `0.43` | Umbral para ignorar filas del encabezado (ya impresas en la hoja). No tocar salvo que la plantilla cambie radicalmente. |

---

### Funciones internas (`_` prefijo)

Las funciones con prefijo `_` son **internas**. No las llames desde fuera de `main.py`. Si necesitas cambiar el comportamiento del motor, ajusta las constantes de arriba antes de modificar estas funciones.

---

#### `_redim(img)`
Redimensiona cualquier imagen para que tenga exactamente `ANCHO_OBJ` píxeles de ancho, manteniendo la proporción. Se aplica a todas las imágenes antes de cualquier procesamiento.

- **Por qué existe:** el motor está calibrado para un ancho fijo. Sin esto, los radios de las burbujas y las distancias entre columnas no coincidirían.
- **No tocar** salvo que cambies `ANCHO_OBJ`.

---

#### `_agrupar_1d(valores, tolerancia)`
Agrupa una lista de coordenadas numéricas en clusters por proximidad. Se usa para encontrar las filas (coordenadas Y) y columnas (coordenadas X) de las burbujas detectadas.

- **Ejemplo:** si se detectan círculos en Y = `[101, 103, 99, 145, 147]`, los agrupa en dos filas: `[101]` y `[146]`.
- **Tolerancia** por defecto es `14 px`. Si la hoja está muy inclinada y los círculos de una misma fila tienen Y muy distintas, puede fallar. En ese caso, primero corrije la alineación.

---

#### `_bloque_principal(centros, max_gap=35)`
De todos los grupos detectados, extrae el bloque más largo de grupos consecutivos (sin saltos mayores a `max_gap` px). Sirve para aislar el área de respuestas y descartar ruido o elementos decorativos de la hoja.

- **Por qué es necesario:** a veces se detectan círculos fuera del área de preguntas (logos, sellos, etc.). Esta función descarta esos círculos tomando solo el bloque continuo más grande.
- Si el formulario tiene **columnas de preguntas separadas** por mucho espacio, puede que haga falta ajustar `max_gap`.

---

#### `_detectar_circulos(img)`
Usa la **Transformada de Hough** (`cv2.HoughCircles`) para encontrar todos los círculos en la imagen. Aplica un desenfoque gaussiano previo para reducir ruido.

- Detecta círculos con radio entre `4` y `14 px` (tamaño de burbuja esperado en la hoja normalizada).
- Si cambias `ANCHO_OBJ`, los radios mínimo y máximo también pueden necesitar ajuste.
- **No modificar** los parámetros de Hough (`dp`, `param1`, `param2`) sin pruebas extensas: son muy sensibles.

---

#### `_calibrar_grid(img_color, thresh)`
Es la función más compleja del motor. Detecta y valida la cuadrícula de respuestas completa:

1. Detecta todos los círculos de la imagen.
2. Agrupa las coordenadas X para encontrar las **5 columnas** de opciones.
3. Descarta columnas con demasiados píxeles oscuros (que corresponden al encabezado impreso, no a respuestas).
4. Calcula el espaciado vertical promedio entre filas y proyecta las `N_FILAS` posiciones esperadas.
5. Devuelve: las secciones (columnas), las coordenadas Y de cada fila, y el radio promedio de burbuja.

- Si esta función devuelve `None`, el sistema reporta `"No se detectó un formulario válido"`.
- Las causas más comunes de fallo: imagen muy oscura, hoja muy inclinada, burbuja mal impresa, o resolución insuficiente.

---

#### `_detectar_codigo_grid(img_color, ...)`
Lee el **código de identificación del alumno** desde la cuadrícula del encabezado de la hoja (8 columnas × 10 filas de dígitos 0–9).

- Las coordenadas esperadas del grid de código están definidas en `CODIGO_XS_PLANTILLA` y `CODIGO_YS_PLANTILLA`. **Estos valores están calibrados para `base.png` a 1584 px de ancho.** Si cambia la plantilla, hay que recalibrarlos.
- Funciona analizando qué burbuja de cada columna tiene más píxeles oscuros, eligiendo el dígito marcado.

---

#### `cargar_plantilla()`
Carga `img/base.png`, la redimensiona a `ANCHO_OBJ` y la convierte a escala de grises. Se ejecuta **una sola vez al arrancar la API** y el resultado se guarda en memoria.

- Si la plantilla no existe o está corrupta, la API no arranca.
- **La plantilla debe ser una foto limpia de la hoja en blanco**, sin marcas ni escritura.

---

#### `process(img, plantilla)`
Función principal que orquesta todo el procesamiento de una imagen:

1. Redimensiona la imagen.
2. Calibra el grid de respuestas.
3. Alinea la plantilla con la imagen del alumno usando una transformación afín.
4. Para cada pregunta y cada opción, calcula cuántos píxeles oscuros hay en esa burbuja en la imagen del alumno vs. la plantilla (que representa la burbuja vacía).
5. Determina si está marcada comparando contra `DIFF_THR` y `DIFF_DELTA`.
6. Lee el código del alumno.
7. Devuelve un diccionario `{pregunta: opción}` y el código.

---

## `api.py` — Servidor Flask

> **Aquí puedes hacer cambios con más libertad**, siempre que no modifiques la forma en que se llama a `omr.process()`.

### Funciones y su propósito

#### `_resultado_imagen(img, nombre_base, pagina=None)`
Recibe una imagen OpenCV ya decodificada, llama al motor OMR protegido por `_omr_lock`, y devuelve el dict de resultado estándar. Maneja todos los errores posibles del motor y los convierte en `{"ok": false, "error": "..."}`.

- **El lock es obligatorio:** el motor OMR no es thread-safe. Si quitas el `with _omr_lock`, el sistema se comportará de forma impredecible bajo carga concurrente.

#### `_procesar_archivo(nombre, datos, cancel_flag, reg_executor)`
Recibe el nombre y los bytes raw de un archivo. Decide si es imagen o PDF, valida extensión y tamaño, y orquesta el procesamiento:

- Si es **PDF**: llama a `pdf_utils.pdf_a_imagenes()` y procesa cada página en paralelo con `ThreadPoolExecutor`. Registra el executor en `reg_executor` para que pueda ser cancelado externamente.
- Si es **imagen**: decodifica con OpenCV y llama a `_resultado_imagen()`.
- Comprueba `cancel_flag` antes de cada operación costosa. Si está activo, lanza `_JobCancelado` inmediatamente.

**Puedes cambiar aquí:**

- `EXTENSIONES_PERMITIDAS`: agregar nuevos formatos de imagen soportados por OpenCV.
- `TAMANO_MAX_BYTES`: límite de tamaño (actualmente 20 MB).
- `MAX_WORKERS`: número de páginas de PDF procesadas en paralelo (actualmente 5).

#### `_leer_archivos_request()`
Lee los archivos del request Flask. Soporta tanto `imagenes[]` (múltiples archivos) como `imagen` (archivo único). Devuelve una lista de tuplas `(nombre, bytes, error)`.

#### `_ejecutar_lote(pares, cancel_flag, reg_executor)`
Itera sobre todos los archivos recibidos, llama a `_procesar_archivo()` por cada uno, y arma el JSON de respuesta final con totales de éxito/error. Crea su propio `ThreadPoolExecutor` y lo registra en `reg_executor` para cancelación inmediata.

#### Jobs asíncronos (`_jobs`, `_correr_job`, `_purgar_jobs`)
Los jobs se guardan en el diccionario `_jobs` en memoria. **Si la API se reinicia, todos los jobs pendientes o completados se pierden.** Si necesitas persistencia de jobs, habría que reemplazar este dict por una base de datos o Redis.

- `JOB_TTL_SEG` (3600 s = 1 hora): tiempo que se conserva un job completado antes de eliminarse. Puedes aumentarlo si los clientes tardan mucho en consultar el resultado.
- Cada job guarda internamente `_cancel_flag` (un `threading.Event`) y `_executores` (lista de todos los `ThreadPoolExecutor` activos). El endpoint `DELETE /resultado/{job_id}` los usa para abortar todo al instante.

---

## `pdf_utils.py` — Conversión PDF

> Archivo auxiliar. **Normalmente no necesitas tocarlo.**

Convierte cada página de un PDF a una imagen BGR compatible con OpenCV usando **PyMuPDF (fitz)**:

1. Calcula la escala necesaria para que la imagen resultante tenga `ANCHO_OBJ` píxeles de ancho.
2. Agrega un padding de 30 px en todos los bordes (para que el motor OMR no pierda burbujas en los bordes).
3. Normaliza el espacio de color (soporta grises, RGB y RGBA → siempre devuelve BGR).

**Cuándo tocarlo:** si cambian los requisitos de resolución o si PyMuPDF cambia su API en una versión futura.

---

## `pdf_lector.py` — CLI

> Herramienta independiente para uso offline. **No afecta a la API.**

```bash
python app/pdf_lector.py [archivo.pdf] [--debug]
```

- Sin argumentos: procesa todos los PDFs en `pdf/` y muestra resultados en consola.
- `--debug`: guarda cada página renderizada como imagen en `pdf/_debug/` para inspección visual. Útil para diagnosticar por qué una hoja no se lee correctamente.

---

## Flujo de procesamiento completo

```
Archivo recibido (imagen o PDF)
      │
      ▼
 ¿Es PDF?
  ├── Sí ──► PyMuPDF renderiza cada página a imagen BGR
  │           └── Páginas procesadas en paralelo (hasta MAX_WORKERS threads)
  └── No ──► OpenCV decodifica la imagen directamente
                        │
                        ▼
              _redim(): normalizar a ANCHO_OBJ px de ancho
                        │
                        ▼
              _calibrar_grid(): detectar burbujas y construir la cuadrícula
                        │
                   ¿Grid válido?
                  ├── No ──► {"ok": false, "error": "No se detectó formulario"}
                  └── Sí ──► Alinear plantilla base.png con la imagen (transformación afín)
                                    │
                                    ▼
                          Para cada fila (pregunta) y columna (opción):
                          comparar píxeles imagen alumno vs. plantilla vacía
                                    │
                                    ▼
                          Aplicar DIFF_THR y DIFF_DELTA para decidir la respuesta
                                    │
                                    ▼
                          _detectar_codigo_grid(): leer código del alumno
                                    │
                                    ▼
                          Devolver {"ok": true, "codigo": ..., "respuestas": {...}}
```

---

## Qué NO hacer

!!! danger "Cambios que pueden romper el sistema"
    - **No mover ni renombrar `img/base.png`** sin actualizar `PLANTILLA` en `main.py`.
    - **No cambiar `ANCHO_OBJ`** sin también reemplazar `base.png` por una versión del mismo ancho y recalibrar `CODIGO_XS_PLANTILLA` / `CODIGO_YS_PLANTILLA`.
    - **No quitar el `_omr_lock`** en `api.py`. El motor no es thread-safe.
    - **No modificar los parámetros de `HoughCircles`** sin pruebas con muestras reales.
    - **No cambiar el formato de respuesta de `process()`** sin actualizar `_resultado_imagen()` en `api.py`.


---

## Módulos

### `main.py` — Motor OMR

Contiene toda la lógica de visión por computadora.

| Función | Descripción |
|---|---|
| `cargar_plantilla()` | Carga y preprocesa `img/base.png` como referencia |
| `process(img, plantilla)` | Función principal: alinea, detecta burbujas y lee respuestas |
| `_redim(img)` | Normaliza el ancho de la imagen a 1584 px |
| `_detectar_circulos(img)` | Detecta burbujas con la transformada de Hough |
| `_agrupar_1d(valores, tol)` | Agrupa centros de círculos en filas/columnas |
| `_bloque_principal(centros)` | Extrae el bloque contiguo de mayor tamaño |

**Constantes clave:**

| Constante | Valor | Descripción |
|---|---|---|
| `ANCHO_OBJ` | 1584 px | Ancho al que se normalizan todas las imágenes |
| `N_FILAS` | 30 | Número de preguntas por formulario |
| `OPTIONS` | `"12345"` | Opciones de respuesta válidas |
| `DIFF_THR` | 0.20 | Fracción mínima de píxeles para considerar una burbuja marcada |
| `DIFF_DELTA` | 0.10 | Diferencia mínima entre la primera y segunda opción más marcada |

---

### `api.py` — Servidor Flask

Expone los endpoints REST y gestiona el ciclo de vida de los jobs asíncronos.

=== "Endpoints"

    | Método | Ruta | Descripción |
    |---|---|---|
    | `POST` | `/procesar` | Procesamiento síncrono, devuelve resultados al instante |
    | `POST` | `/procesar_async` | Encola el trabajo en segundo plano, devuelve `job_id` |
    | `GET` | `/resultado/{job_id}` | Consulta estado y progreso de un job |
    | `DELETE` | `/resultado/{job_id}` | Cancela un job en curso |
    | `GET` | `/ping` | Health-check del servidor |

=== "Flujo interno"

    ```
    Cliente
      │
      ├── POST /procesar              →  _leer_archivos_request()
      │                                    └── _ejecutar_lote()
      │                                          └── _procesar_archivo()  (por archivo)
      │                                                ├── pdf_utils.pdf_a_imagenes()  (si PDF)
      │                                                └── _resultado_imagen()  (por imagen)
      │
      ├── POST /procesar_async        →  Encola job en hilo de fondo
      │     GET /resultado/{job_id}   →  Consulta estado y progreso del job
      │  DELETE /resultado/{job_id}   →  Cancela un job en curso
      │
      └── GET  /ping                  →  Health-check del servidor
    ```

=== "Límites de seguridad"

    | Límite | Valor |
    |---|---|
    | Tamaño máximo por archivo | 20 MB |
    | Workers paralelos (PDF) | 5 |
    | TTL de jobs completados | 1 hora |

---

### `pdf_utils.py` — Conversión PDF

Usa **PyMuPDF (fitz)** para renderizar cada página del PDF como imagen BGR compatible con OpenCV.

- Calcula automáticamente la escala para que el ancho coincida con `ANCHO_OBJ`
- Agrega padding de 30 px para evitar que el contenido llegue a los bordes
- Soporta imágenes en escala de grises, RGB y RGBA

---

### `pdf_lector.py` — CLI

Herramienta de línea de comandos para procesamiento offline.

```bash
python app/pdf_lector.py [archivo.pdf] [--debug]
```

- Sin argumentos: procesa todos los PDFs en la carpeta `pdf/`
- Con `--debug`: guarda cada página renderizada en `pdf/_debug/` para inspección visual

---

## Flujo de procesamiento completo

```
Archivo recibido
      │
      ▼
 ¿Es PDF?
  ├── Sí → PyMuPDF convierte cada página a imagen BGR
  │         └── Procesar páginas en paralelo (ThreadPoolExecutor)
  └── No → Decodificar imagen con OpenCV
                │
                ▼
         Normalizar ancho (1584 px)
                │
                ▼
         Alinear con plantilla (homografía)
                │
                ▼
         Detectar círculos (HoughCircles)
                │
                ▼
         Agrupar en filas y columnas
                │
                ▼
         Evaluar píxeles por burbuja
                │
                ▼
         Leer código del alumno (encabezado)
                │
                ▼
         Devolver JSON con respuestas
```

---

## Concurrencia y thread safety

El motor OMR (`main.py`) **no es thread-safe** por diseño (comparte estado global de OpenCV). Por ello, `api.py` protege cada llamada a `omr.process()` con un `threading.Lock`:

```python
_omr_lock = threading.Lock()

with _omr_lock:
    respuestas, codigo = omr.process(img, _plantilla)
```

Las páginas de un mismo PDF se procesan en paralelo, pero cada una espera su turno para acceder al motor OMR.
